import pytest

from app.seed import DEMO_SUPPLIER_TOKENS
from app.tools import (
    audit_trail, authenticate_supplier, handle_task, mask_sensitive, rank_quotes, supplier_inbox,
)

TASK = {"task_id": "R1:SUP-A", "skill": "request_quote",
        "input": {"request_id": "R1", "item_code": "BOLT-M6", "quantity": 100}}


def test_supplier_token_identifies_exactly_one_supplier(store):
    assert authenticate_supplier(store, DEMO_SUPPLIER_TOKENS["SUP-B"]) == "SUP-B"
    assert authenticate_supplier(store, "not-a-token") is None


def test_supplier_agent_returns_a_quote_from_its_own_price_data(store):
    result = handle_task(store, "SUP-A", DEMO_SUPPLIER_TOKENS["SUP-A"], TASK, now=1.0)
    assert result["state"] == "completed"
    assert result["artifact"] == {"supplier_id": "SUP-A", "unit_price": 6.4, "total": 640.0, "lead_days": 5, "terms": "net 30"}


def test_each_supplier_agent_can_read_only_its_own_requests(store):
    handle_task(store, "SUP-A", DEMO_SUPPLIER_TOKENS["SUP-A"], TASK, now=1.0)
    handle_task(store, "SUP-B", DEMO_SUPPLIER_TOKENS["SUP-B"],
                {**TASK, "task_id": "R1:SUP-B"}, now=1.0)
    inbox_a = supplier_inbox(store, "SUP-A", DEMO_SUPPLIER_TOKENS["SUP-A"])
    assert [t["task_id"] for t in inbox_a] == ["R1:SUP-A"]
    with pytest.raises(PermissionError):
        supplier_inbox(store, "SUP-B", DEMO_SUPPLIER_TOKENS["SUP-A"])


def test_a_supplier_cannot_act_as_another_supplier(store):
    with pytest.raises(PermissionError):
        handle_task(store, "SUP-B", DEMO_SUPPLIER_TOKENS["SUP-A"], TASK, now=1.0)


def test_unknown_token_is_refused(store):
    with pytest.raises(PermissionError):
        handle_task(store, "SUP-A", "wrong-token", TASK, now=1.0)


def test_task_is_idempotent_for_the_same_task_id(store):
    first = handle_task(store, "SUP-A", DEMO_SUPPLIER_TOKENS["SUP-A"], TASK, now=1.0)
    second = handle_task(store, "SUP-A", DEMO_SUPPLIER_TOKENS["SUP-A"], TASK, now=9.0)
    assert first == second and len(store.list("task")) == 1


def test_supplier_without_a_price_rejects_the_task(store):
    result = handle_task(store, "SUP-A", DEMO_SUPPLIER_TOKENS["SUP-A"],
                         {**TASK, "task_id": "R2:SUP-A", "input": {"request_id": "R2", "item_code": "NOPE", "quantity": 1}}, now=1.0)
    assert result["state"] == "rejected" and result["artifact"] is None


def test_task_stored_by_the_supplier_carries_no_buyer_identity(store):
    handle_task(store, "SUP-C", DEMO_SUPPLIER_TOKENS["SUP-C"], {**TASK, "task_id": "R3:SUP-C"}, now=1.0)
    stored = str(store.list("task"))
    assert "BUYER-01" not in stored and "buyer" not in stored.lower()


def test_ranking_is_by_total_then_lead_time_and_respects_the_lead_limit():
    quotes = [{"supplier_id": "X", "total": 100.0, "lead_days": 9},
              {"supplier_id": "Y", "total": 100.0, "lead_days": 3},
              {"supplier_id": "Z", "total": 90.0, "lead_days": 20}]
    assert [q["supplier_id"] for q in rank_quotes(quotes, None)] == ["Z", "Y", "X"]
    assert [q["supplier_id"] for q in rank_quotes(quotes, 10)] == ["Y", "X"]


def test_contact_details_are_masked_in_the_audit_trail(agent, store):
    req = agent.create_request("BUYER-01", "BRKT-S1", 10, None)
    from app.tools import log_message
    log_message(store, req["id"], "buyer", "BUYER-01", "note", "call buyer@example.test", now=1.0)
    assert "buyer@example.test" not in str(audit_trail(store, req["id"]))
    assert mask_sensitive("x@example.test") == "[contact masked]"
