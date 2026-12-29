"""Tools for the procurement buyer agent. Plain Python; the buyer graph, REST API, A2A routes and MCP server use them.

The A2A supplier side is `handle_task`: a supplier agent authenticates with its own token, sees only the task it
was sent (never the buyer's identity), prices it from its own price data, and returns only the quote.
Order placement is out of scope: `approve_for_order` records the buyer's choice and places nothing.
"""

from __future__ import annotations

import hmac
import hashlib
import re
from typing import Any

from app.store import Store

EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")


def mask_sensitive(text: str) -> str:
    return EMAIL_RE.sub("[contact masked]", text)


# --- buyer side ---

def get_buyer(store: Store, buyer_id: str) -> dict[str, Any] | None:
    return store.get("buyer", buyer_id)


def get_item(store: Store, item_code: str) -> dict[str, Any] | None:
    return store.get("item", item_code)


def list_suppliers(store: Store) -> list[dict[str, Any]]:
    return [{"id": s["id"], "name": s["name"]} for s in store.list("supplier")]


def create_request(store: Store, buyer_id: str, item_code: str, quantity: int, max_lead_days: int | None) -> dict[str, Any]:
    return store.put("request", {"buyer_id": buyer_id, "item_code": item_code, "quantity": quantity,
                                 "max_lead_days": max_lead_days, "status": "open", "quotes": [],
                                 "excluded": [], "ranked": [], "recommendation": None, "approved_supplier": None})


def get_request(store: Store, request_id: str) -> dict[str, Any] | None:
    return store.get("request", request_id)


def save_request(store: Store, request: dict[str, Any]) -> dict[str, Any]:
    return store.put("request", request)


def log_message(store: Store, request_id: str, direction: str, party: str, kind: str, payload: str, now: float) -> dict[str, Any]:
    """Audit trail entry. The payload is masked before it is stored."""
    return store.put("message", {"request_id": request_id, "direction": direction, "party": party,
                                 "kind": kind, "payload": mask_sensitive(payload), "at": now})


def audit_trail(store: Store, request_id: str) -> list[dict[str, Any]]:
    return sorted([m for m in store.list("message") if m["request_id"] == request_id], key=lambda m: m["at"])


def rank_quotes(quotes: list[dict[str, Any]], max_lead_days: int | None) -> list[dict[str, Any]]:
    """Price first, then lead time. Quotes over the lead-time limit are not compared."""
    eligible = [q for q in quotes if max_lead_days is None or q["lead_days"] <= max_lead_days]
    return sorted(eligible, key=lambda q: (q["total"], q["lead_days"]))


def approve_for_order(store: Store, request_id: str, buyer_id: str, supplier_id: str, now: float) -> dict[str, Any]:
    """Record the buyer's approval of one compared supplier. No purchase order is placed."""
    request = get_request(store, request_id)
    if request is None or request["buyer_id"] != buyer_id:
        raise KeyError("request not found")
    if request["status"] != "recommended":
        raise ValueError(f"request is {request['status']}; only a recommended request can be approved")
    if supplier_id not in {q["supplier_id"] for q in request["ranked"]}:
        raise ValueError("the chosen supplier was not among the compared quotes")
    request.update({"status": "approved_for_order", "approved_supplier": supplier_id})
    log_message(store, request_id, "buyer", buyer_id, "approval", f"buyer approved {supplier_id}; no order placed", now)
    return store.put("request", request)


# --- supplier side (A2A) ---

def authenticate_supplier(store: Store, token: str) -> str | None:
    """Return the supplier id that owns this token, or None. Only hashes are stored."""
    digest = hashlib.sha256(token.encode()).hexdigest()
    for supplier in store.list("supplier"):
        if hmac.compare_digest(supplier["token_sha256"], digest):
            return supplier["id"]
    return None


def handle_task(store: Store, supplier_id: str, token: str, task: dict[str, Any], now: float) -> dict[str, Any]:
    """A supplier agent answers a request_quote task. The task carries no buyer identity."""
    owner = authenticate_supplier(store, token)
    if owner is None:
        raise PermissionError("unknown supplier token")
    if owner != supplier_id:
        raise PermissionError("token belongs to another supplier agent")
    if task["skill"] != "request_quote":
        raise ValueError("unsupported skill")
    inp = task["input"]
    existing = store.get("task", task["task_id"])
    if existing is not None:  # idempotent: the same task returns the same answer
        return existing["result"]
    store.put("task", {"id": task["task_id"], "supplier_id": supplier_id, "request_id": inp["request_id"],
                       "item_code": inp["item_code"], "quantity": inp["quantity"], "received_at": now, "result": None})
    price = next((p for p in store.list("supplier_price")
                  if p["supplier_id"] == supplier_id and p["item_code"] == inp["item_code"]), None)
    if price is None:
        result = {"task_id": task["task_id"], "state": "rejected", "artifact": None}
    else:
        quote = {"supplier_id": supplier_id, "unit_price": price["unit_price"],
                 "total": round(price["unit_price"] * inp["quantity"], 2), "lead_days": price["lead_days"],
                 "terms": price["terms"]}
        result = {"task_id": task["task_id"], "state": "completed", "artifact": quote}
    task_rec = store.get("task", task["task_id"]) or {}
    task_rec["result"] = result
    store.put("task", task_rec)
    return result


def supplier_inbox(store: Store, supplier_id: str, token: str) -> list[dict[str, Any]]:
    """Only the caller's own tasks. Another supplier's inbox is refused by the caller, not filtered here."""
    owner = authenticate_supplier(store, token)
    if owner is None or owner != supplier_id:
        raise PermissionError("supplier identity does not match")
    return [{"task_id": t["id"], "request_id": t["request_id"], "item_code": t["item_code"],
             "quantity": t["quantity"], "state": (t["result"] or {}).get("state", "pending")}
            for t in store.list("task") if t["supplier_id"] == supplier_id]
