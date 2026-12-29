"""Buyer agent: delegates request_quote tasks to supplier agents over A2A, compares quotes and recommends one.

LangGraph workflow:  delegate -> compare -> recommend -> END
- delegate: one A2A task per supplier. A supplier whose simulated answer time is over the timeout is excluded and
  the exclusion is logged. Every message is written to the audit trail.
- compare: quotes are ranked on total price, then lead time, after the buyer's lead-time limit.
- recommend: the top quote is recommended with every compared quote listed. The buyer must approve it (API);
  this agent never places an order.
"""

from __future__ import annotations

import time
from typing import Any, Callable, Protocol, TypedDict

from langgraph.graph import END, StateGraph

from app.config import Settings
from app.llm import BuyerModel
from app.seed import DEMO_SUPPLIER_TOKENS
from app.store import Store
from app.tools import (
    create_request, get_buyer, get_item, get_request, handle_task, log_message, rank_quotes, save_request,
)


class A2ATransport(Protocol):
    def send(self, supplier: dict[str, Any], task: dict[str, Any], timeout: float) -> dict[str, Any]: ...


class InProcessA2A:
    """Calls the supplier agent's A2A handler in this process. Latency is simulated: no real waiting.
    A supplier whose simulated latency exceeds the timeout raises TimeoutError, as a late answer would."""

    def __init__(self, store: Store, clock: Callable[[], float] = time.time) -> None:
        self._store = store
        self._clock = clock

    def send(self, supplier: dict[str, Any], task: dict[str, Any], timeout: float) -> dict[str, Any]:
        if supplier["simulated_latency_s"] > timeout:
            raise TimeoutError(f"no answer within {timeout:.0f} seconds")
        return handle_task(self._store, supplier["id"], DEMO_SUPPLIER_TOKENS[supplier["id"]], task, self._clock())


class BuyerState(TypedDict):
    request_id: str
    route: str


class BuyerAgent:
    def __init__(self, store: Store, model: BuyerModel, settings: Settings, transport: A2ATransport | None = None,
                 clock: Callable[[], float] = time.time) -> None:
        self._store = store
        self._model = model
        self._settings = settings
        self._clock = clock
        self._transport = transport or InProcessA2A(store, clock)
        self._graph = self._build()

    def create_request(self, buyer_id: str, item_code: str, quantity: int, max_lead_days: int | None) -> dict[str, Any]:
        if get_buyer(self._store, buyer_id) is None:
            raise PermissionError("unknown buyer")
        if get_item(self._store, item_code) is None:
            raise ValueError("unknown item")
        return create_request(self._store, buyer_id, item_code, quantity, max_lead_days)

    def collect(self, request_id: str, buyer_id: str) -> dict[str, Any]:
        request = get_request(self._store, request_id)
        if request is None or request["buyer_id"] != buyer_id:
            raise KeyError("request not found")
        if request["status"] != "open":
            raise ValueError(f"request is already {request['status']}")
        self._graph.invoke({"request_id": request_id, "route": ""})
        return get_request(self._store, request_id)  # type: ignore[return-value]

    # --- graph ---

    def _build(self):
        builder = StateGraph(BuyerState)
        builder.add_node("delegate", self._delegate)
        builder.add_node("compare", self._compare)
        builder.add_node("recommend", self._recommend)
        builder.set_entry_point("delegate")
        builder.add_edge("delegate", "compare")
        builder.add_edge("compare", "recommend")
        builder.add_edge("recommend", END)
        return builder.compile()

    def _delegate(self, state: BuyerState) -> dict[str, Any]:
        request = get_request(self._store, state["request_id"])
        now = self._clock()
        timeout = self._settings.quote_timeout_seconds
        for supplier in sorted(self._store.list("supplier"), key=lambda s: s["id"]):
            task = {"task_id": f"{request['id']}:{supplier['id']}", "skill": "request_quote",
                    "input": {"request_id": request["id"], "item_code": request["item_code"], "quantity": request["quantity"]}}
            log_message(self._store, request["id"], "buyer->supplier", supplier["id"], "task",
                        f"request_quote {request['item_code']} x{request['quantity']}", now)
            try:
                result = self._transport.send(supplier, task, timeout)
            except TimeoutError as exc:
                request["excluded"].append({"supplier_id": supplier["id"], "reason": f"timeout: {exc}"})
                log_message(self._store, request["id"], "buyer", supplier["id"], "excluded", f"timeout: {exc}", now)
                continue
            except Exception as exc:  # a failed delegation is reported, never counted as a quote
                request["excluded"].append({"supplier_id": supplier["id"], "reason": f"failed: {exc}"})
                log_message(self._store, request["id"], "buyer", supplier["id"], "excluded", f"failed: {exc}", now)
                continue
            if result["state"] == "completed":
                request["quotes"].append(result["artifact"])
                log_message(self._store, request["id"], "supplier->buyer", supplier["id"], "quote",
                            f"total {result['artifact']['total']}", now)
            else:
                request["excluded"].append({"supplier_id": supplier["id"], "reason": "no price for this item"})
                log_message(self._store, request["id"], "buyer", supplier["id"], "excluded", "no price for this item", now)
        save_request(self._store, request)
        return {}

    def _compare(self, state: BuyerState) -> dict[str, Any]:
        request = get_request(self._store, state["request_id"])
        request["ranked"] = rank_quotes(request["quotes"], request["max_lead_days"])
        save_request(self._store, request)
        return {}

    def _recommend(self, state: BuyerState) -> dict[str, Any]:
        request = get_request(self._store, state["request_id"])
        now = self._clock()
        if not request["ranked"]:
            request["status"] = "no_quotes"
            save_request(self._store, request)
            log_message(self._store, request["id"], "buyer", request["buyer_id"], "recommendation", "no eligible quotes", now)
            return {}
        chosen = request["ranked"][0]
        item = get_item(self._store, request["item_code"])
        explanation = self._model.explain(item["name"], chosen, len(request["ranked"]) - 1)
        request["recommendation"] = {"supplier_id": chosen["supplier_id"], "total": chosen["total"],
                                     "lead_days": chosen["lead_days"], "terms": chosen["terms"],
                                     "explanation": explanation, "compared": len(request["ranked"])}
        request["status"] = "recommended"
        save_request(self._store, request)
        log_message(self._store, request["id"], "buyer", request["buyer_id"], "recommendation", explanation, now)
        return {}
