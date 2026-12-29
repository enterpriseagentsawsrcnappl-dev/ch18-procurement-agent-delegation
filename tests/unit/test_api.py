import pytest
from fastapi.testclient import TestClient

from app import main
from app.agent import BuyerAgent
from app.config import Settings
from app.llm import OfflineModel
from app.seed import DEMO_SUPPLIER_TOKENS, seed
from app.store import MemoryStore

BUYER = {"X-Buyer-Id": "BUYER-01"}


def bearer(supplier):
    return {"Authorization": f"Bearer {DEMO_SUPPLIER_TOKENS[supplier]}"}


@pytest.fixture
def client():
    store = MemoryStore()
    seed(store)
    settings = Settings()
    main._state.update(store=store, agent=BuyerAgent(store, OfflineModel(), settings))
    return TestClient(main.app)


def open_request(client, item="BOLT-M6", quantity=100):
    return client.post("/v1/requests", json={"item_code": item, "quantity": quantity}, headers=BUYER)


def test_health_and_suppliers(client):
    assert client.get("/health/live").json() == {"status": "ok"}
    assert {s["id"] for s in client.get("/v1/suppliers").json()} == {"SUP-A", "SUP-B", "SUP-C"}


def test_request_collect_and_approve_flow(client):
    rid = open_request(client).json()["id"]
    done = client.post(f"/v1/requests/{rid}/collect", headers=BUYER).json()
    assert done["status"] == "recommended" and done["recommendation"]["compared"] == 2
    assert any(e["supplier_id"] == "SUP-B" for e in done["excluded"])
    approved = client.post(f"/v1/requests/{rid}/approve", json={"supplier_id": done["ranked"][0]["supplier_id"]}, headers=BUYER)
    assert approved.json()["status"] == "approved_for_order"


def test_approving_an_excluded_supplier_is_refused(client):
    rid = open_request(client).json()["id"]
    client.post(f"/v1/requests/{rid}/collect", headers=BUYER)
    r = client.post(f"/v1/requests/{rid}/approve", json={"supplier_id": "SUP-B"}, headers=BUYER)
    assert r.status_code == 422


def test_approve_before_collecting_is_a_conflict(client):
    rid = open_request(client).json()["id"]
    assert client.post(f"/v1/requests/{rid}/approve", json={"supplier_id": "SUP-A"}, headers=BUYER).status_code == 409


def test_missing_or_unknown_buyer_is_unauthenticated(client):
    assert client.post("/v1/requests", json={"item_code": "BOLT-M6", "quantity": 1}).status_code == 401
    assert client.post("/v1/requests", json={"item_code": "BOLT-M6", "quantity": 1},
                       headers={"X-Buyer-Id": "BUYER-99"}).status_code == 401


def test_quantity_and_item_are_validated(client):
    assert client.post("/v1/requests", json={"item_code": "BOLT-M6", "quantity": 0}, headers=BUYER).status_code == 422
    assert client.post("/v1/requests", json={"item_code": "NOPE-0", "quantity": 1}, headers=BUYER).status_code == 422


def test_audit_trail_endpoint(client):
    rid = open_request(client).json()["id"]
    client.post(f"/v1/requests/{rid}/collect", headers=BUYER)
    kinds = [m["kind"] for m in client.get(f"/v1/requests/{rid}/audit", headers=BUYER).json()]
    assert kinds.count("task") == 3 and "excluded" in kinds


def test_request_is_hidden_from_another_buyer(client):
    rid = open_request(client).json()["id"]
    other = {"X-Buyer-Id": "BUYER-02"}
    assert client.get(f"/v1/requests/{rid}", headers=other).status_code == 404
    assert client.post(f"/v1/requests/{rid}/collect", headers=other).status_code == 404
    assert client.get(f"/v1/requests/{rid}", headers=BUYER).status_code == 200


def test_agent_card_is_public(client):
    card = client.get("/a2a/suppliers/SUP-A/.well-known/agent.json").json()
    assert card["skills"][0]["id"] == "request_quote" and card["auth"] == "bearer"
    assert client.get("/a2a/suppliers/SUP-Z/.well-known/agent.json").status_code == 404


def test_supplier_task_endpoint_returns_only_the_quote(client):
    body = {"task_id": "API-1:SUP-A", "skill": "request_quote",
            "input": {"request_id": "API-1", "item_code": "BOLT-M6", "quantity": 10}}
    r = client.post("/a2a/suppliers/SUP-A/tasks", json=body, headers=bearer("SUP-A"))
    assert r.status_code == 200 and r.json()["artifact"]["total"] == 64.0


def test_supplier_task_without_a_token_is_unauthenticated(client):
    body = {"task_id": "API-2:SUP-A", "skill": "request_quote", "input": {"request_id": "API-2", "item_code": "BOLT-M6", "quantity": 1}}
    assert client.post("/a2a/suppliers/SUP-A/tasks", json=body).status_code == 401


def test_a_supplier_token_cannot_act_for_another_supplier(client):
    body = {"task_id": "API-3:SUP-B", "skill": "request_quote", "input": {"request_id": "API-3", "item_code": "BOLT-M6", "quantity": 1}}
    assert client.post("/a2a/suppliers/SUP-B/tasks", json=body, headers=bearer("SUP-A")).status_code == 403


def test_supplier_inbox_is_only_its_own(client):
    body = {"task_id": "API-4:SUP-C", "skill": "request_quote", "input": {"request_id": "API-4", "item_code": "BRKT-S1", "quantity": 2}}
    client.post("/a2a/suppliers/SUP-C/tasks", json=body, headers=bearer("SUP-C"))
    own = client.get("/a2a/suppliers/SUP-C/requests", headers=bearer("SUP-C")).json()
    assert [i["task_id"] for i in own] == ["API-4:SUP-C"]
    assert client.get("/a2a/suppliers/SUP-B/requests", headers=bearer("SUP-C")).status_code == 403


def test_openapi_documents_every_route(client):
    spec = client.get("/openapi.json").json()
    for path in ("/v1/requests", "/v1/requests/{request_id}/collect", "/v1/requests/{request_id}/approve",
                 "/a2a/suppliers/{supplier_id}/tasks", "/a2a/suppliers/{supplier_id}/requests",
                 "/a2a/suppliers/{supplier_id}/.well-known/agent.json"):
        assert path in spec["paths"]
        assert "summary" in next(iter(spec["paths"][path].values()))
