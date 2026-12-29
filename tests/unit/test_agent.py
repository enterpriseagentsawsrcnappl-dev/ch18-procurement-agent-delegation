import pytest

from app.agent import BuyerAgent
from app.config import Settings
from app.llm import OfflineModel
from app.tools import approve_for_order, audit_trail, get_request


def test_slow_supplier_is_excluded_after_sixty_seconds_and_logged(collected, store):
    excluded = {e["supplier_id"]: e["reason"] for e in collected["excluded"]}
    assert "SUP-B" in excluded and "60" in excluded["SUP-B"]
    assert any(m["kind"] == "excluded" and m["party"] == "SUP-B" for m in audit_trail(store, collected["id"]))


def test_recommendation_includes_every_compared_quote(collected):
    assert [q["supplier_id"] for q in collected["ranked"]] == ["SUP-A", "SUP-C"] or \
        [q["supplier_id"] for q in collected["ranked"]] == ["SUP-C", "SUP-A"]
    assert collected["recommendation"]["compared"] == len(collected["ranked"]) == 2


def test_recommended_quote_is_the_cheapest_compared(collected):
    assert collected["ranked"][0]["supplier_id"] == collected["recommendation"]["supplier_id"]
    assert collected["ranked"][0]["total"] <= collected["ranked"][1]["total"]


def test_buyer_must_approve_before_an_order_is_placed(agent, collected, store):
    assert collected["status"] == "recommended" and collected["approved_supplier"] is None
    approved = approve_for_order(store, collected["id"], "BUYER-01", "SUP-C", now=2.0)
    assert approved["status"] == "approved_for_order" and approved["approved_supplier"] == "SUP-C"
    assert store.list("order") == []  # order placement is out of scope: nothing is ordered


def test_the_agent_never_approves_on_its_own(collected):
    assert collected["status"] == "recommended" and collected["approved_supplier"] is None


def test_an_excluded_supplier_cannot_be_approved(collected, store):
    with pytest.raises(ValueError):
        approve_for_order(store, collected["id"], "BUYER-01", "SUP-B", now=2.0)


def test_approval_by_another_buyer_is_not_found(collected, store):
    with pytest.raises(KeyError):
        approve_for_order(store, collected["id"], "BUYER-99", "SUP-A", now=2.0)


def test_collecting_twice_is_refused(agent, collected):
    with pytest.raises(ValueError):
        agent.collect(collected["id"], "BUYER-01")


def test_another_buyer_cannot_collect_or_see_the_request(agent, collected):
    with pytest.raises(KeyError):
        agent.collect(collected["id"], "BUYER-99")


def test_lead_time_limit_drops_slow_quotes_from_the_comparison(agent):
    req = agent.create_request("BUYER-01", "BOLT-M6", 100, max_lead_days=6)
    done = agent.collect(req["id"], "BUYER-01")
    assert [q["supplier_id"] for q in done["ranked"]] == ["SUP-A"]


def test_no_eligible_quote_means_no_recommendation(agent):
    req = agent.create_request("BUYER-01", "BOLT-M6", 100, max_lead_days=1)
    done = agent.collect(req["id"], "BUYER-01")
    assert done["status"] == "no_quotes" and done["recommendation"] is None


def test_failed_delegation_is_reported_and_never_counted_as_a_quote(store, settings):
    class BrokenC:
        def send(self, supplier, task, timeout):
            if supplier["id"] == "SUP-C":
                raise RuntimeError("supplier endpoint returned 500")
            from app.tools import handle_task
            from app.seed import DEMO_SUPPLIER_TOKENS
            return handle_task(store, supplier["id"], DEMO_SUPPLIER_TOKENS[supplier["id"]], task, now=1.0)

    agent = BuyerAgent(store, OfflineModel(), settings, transport=BrokenC())
    done = agent.collect(agent.create_request("BUYER-01", "BOLT-M6", 10, None)["id"], "BUYER-01")
    assert "SUP-C" not in {q["supplier_id"] for q in done["ranked"]}
    assert any(e["supplier_id"] == "SUP-C" and e["reason"].startswith("failed") for e in done["excluded"])


def test_every_delegated_task_and_answer_is_in_the_audit_trail(collected, store):
    trail = audit_trail(store, collected["id"])
    tasks = [m for m in trail if m["kind"] == "task"]
    assert len(tasks) == 3  # one per registered supplier agent
    assert sum(1 for m in trail if m["kind"] == "quote") == 2


def test_unknown_buyer_and_item_are_refused(store, settings):
    agent = BuyerAgent(store, OfflineModel(), settings)
    with pytest.raises(PermissionError):
        agent.create_request("BUYER-99", "BOLT-M6", 1, None)
    with pytest.raises(ValueError):
        agent.create_request("BUYER-01", "NOPE-0", 1, None)
