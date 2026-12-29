"""HTTP API for the procurement buyer agent, and the A2A endpoints of the supplier agents.

Buyer routes use the X-Buyer-Id header. Supplier A2A routes use a Bearer token that belongs to one supplier:
a supplier can read only its own tasks, and cannot act as another supplier.
Swagger UI at /docs, OpenAPI at /openapi.json.
"""

from __future__ import annotations

import time
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app import mcp_server
from app import tools as procurement_tools
from app.agent import BuyerAgent
from app.config import Settings, get_settings
from app.llm import build_model
from app.seed import seed
from app.store import Store, build_store

app = FastAPI(
    title="Buyer Agent Delegating to Supplier Agents over A2A (ch18)",
    version="0.1.0",
    description="A buyer agent sends request_quote tasks to supplier agents over A2A-style endpoints, ranks the "
                "quotes, and recommends one for the buyer to approve. No order is placed. "
                "PRD: PRD-CH18-PROCUREMENT-AGENT-DELEGATION.",
)


class RequestIn(BaseModel):
    item_code: str = Field(min_length=3, max_length=20, examples=["BOLT-M6"])
    quantity: int = Field(ge=1, le=10000)
    max_lead_days: int | None = Field(default=None, ge=0, le=365)


class ApproveIn(BaseModel):
    supplier_id: str = Field(min_length=3, max_length=20, examples=["SUP-A"])


class QuoteOut(BaseModel):
    supplier_id: str
    unit_price: float
    total: float
    lead_days: int
    terms: str


class RecommendationOut(BaseModel):
    supplier_id: str
    total: float
    lead_days: int
    terms: str
    explanation: str
    compared: int


class RequestOut(BaseModel):
    id: str
    buyer_id: str
    item_code: str
    quantity: int
    max_lead_days: int | None
    status: str = Field(description="open, recommended, no_quotes or approved_for_order")
    ranked: list[QuoteOut] = Field(description="Every quote that was compared, best first.")
    excluded: list[dict[str, str]] = Field(description="Suppliers left out, with the reason.")
    recommendation: RecommendationOut | None
    approved_supplier: str | None


class MessageOut(BaseModel):
    request_id: str
    direction: str
    party: str
    kind: str
    payload: str
    at: float


class SupplierOut(BaseModel):
    id: str
    name: str


class TaskIn(BaseModel):
    task_id: str = Field(min_length=3, max_length=80)
    skill: str = Field(examples=["request_quote"])
    input: dict[str, Any] = Field(description="request_id, item_code and quantity. No buyer identity.")


class TaskOut(BaseModel):
    task_id: str
    state: str
    artifact: QuoteOut | None


class InboxItemOut(BaseModel):
    task_id: str
    request_id: str
    item_code: str
    quantity: int
    state: str


class ErrorOut(BaseModel):
    code: str
    message: str


_state: dict[str, Any] = {}


def get_store() -> Store:
    return _state["store"]


def get_agent() -> BuyerAgent:
    return _state["agent"]


def get_buyer_id(request: Request) -> str:
    buyer_id = request.headers.get("X-Buyer-Id")
    if not buyer_id:
        raise HTTPException(status_code=401, detail={"code": "unauthenticated", "message": "X-Buyer-Id header is required"})
    if procurement_tools.get_buyer(get_store(), buyer_id) is None:
        raise HTTPException(status_code=401, detail={"code": "unauthenticated", "message": "unknown buyer"})
    return buyer_id


def _bearer(request: Request) -> str:
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer ") or len(header) < 15:
        raise HTTPException(status_code=401, detail={"code": "unauthenticated", "message": "Bearer token required"})
    return header[len("Bearer "):]


def _owned_request(request_id: str, buyer_id: str) -> dict[str, Any]:
    found = procurement_tools.get_request(get_store(), request_id)
    if found is None or found["buyer_id"] != buyer_id:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "request not found"})
    return found


def _request_out(r: dict[str, Any]) -> RequestOut:
    rec = r["recommendation"]
    return RequestOut(id=r["id"], buyer_id=r["buyer_id"], item_code=r["item_code"], quantity=r["quantity"],
                      max_lead_days=r["max_lead_days"], status=r["status"],
                      ranked=[QuoteOut(**q) for q in r["ranked"]], excluded=r["excluded"],
                      recommendation=RecommendationOut(**rec) if rec else None,
                      approved_supplier=r["approved_supplier"])


@app.on_event("startup")
def startup() -> None:
    settings: Settings = get_settings()
    store = build_store(settings.database_url)
    seed(store)
    _state["store"] = store
    _state["agent"] = BuyerAgent(store, build_model(settings), settings)
    mcp_server.bind_store(store)


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
    detail = exc.detail if isinstance(exc.detail, dict) else {"code": "error", "message": str(exc.detail)}
    return JSONResponse(status_code=exc.status_code, content=detail)


@app.get("/health/live", tags=["health"], summary="Liveness probe")
def live() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready", tags=["health"], summary="Readiness probe")
def ready() -> dict[str, Any]:
    settings = get_settings()
    return {"status": "ok", "model": settings.model_provider, "store": "postgres" if settings.database_url else "memory"}


@app.get("/v1/suppliers", response_model=list[SupplierOut], tags=["buyer"], summary="Registered supplier agents")
def suppliers(store: Store = Depends(get_store)) -> list[SupplierOut]:
    return [SupplierOut(**s) for s in procurement_tools.list_suppliers(store)]


@app.post("/v1/requests", response_model=RequestOut, status_code=201, tags=["buyer"],
          summary="Open a quote request for an item", responses={401: {"model": ErrorOut}, 422: {"model": ErrorOut}})
def create_request(body: RequestIn, buyer_id: str = Depends(get_buyer_id)) -> RequestOut:
    try:
        return _request_out(get_agent().create_request(buyer_id, body.item_code, body.quantity, body.max_lead_days))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "invalid_request", "message": str(exc)})


@app.post("/v1/requests/{request_id}/collect", response_model=RequestOut, tags=["buyer"],
          summary="Delegate the quote task to every supplier agent and recommend one",
          responses={401: {"model": ErrorOut}, 404: {"model": ErrorOut}, 409: {"model": ErrorOut}})
def collect(request_id: str, buyer_id: str = Depends(get_buyer_id)) -> RequestOut:
    _owned_request(request_id, buyer_id)
    try:
        return _request_out(get_agent().collect(request_id, buyer_id))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail={"code": "already_collected", "message": str(exc)})


@app.get("/v1/requests/{request_id}", response_model=RequestOut, tags=["buyer"], summary="A quote request and its quotes",
         responses={401: {"model": ErrorOut}, 404: {"model": ErrorOut}})
def get_request_route(request_id: str, buyer_id: str = Depends(get_buyer_id)) -> RequestOut:
    return _request_out(_owned_request(request_id, buyer_id))


@app.get("/v1/requests/{request_id}/audit", response_model=list[MessageOut], tags=["buyer"],
         summary="Audit trail: every message exchanged for the request",
         responses={401: {"model": ErrorOut}, 404: {"model": ErrorOut}})
def audit(request_id: str, buyer_id: str = Depends(get_buyer_id)) -> list[MessageOut]:
    _owned_request(request_id, buyer_id)
    return [MessageOut(**m) for m in procurement_tools.audit_trail(get_store(), request_id)]


@app.post("/v1/requests/{request_id}/approve", response_model=RequestOut, tags=["buyer"],
          summary="The buyer approves one compared supplier (no order is placed)",
          responses={401: {"model": ErrorOut}, 404: {"model": ErrorOut}, 409: {"model": ErrorOut}, 422: {"model": ErrorOut}})
def approve(request_id: str, body: ApproveIn, buyer_id: str = Depends(get_buyer_id)) -> RequestOut:
    _owned_request(request_id, buyer_id)
    try:
        return _request_out(procurement_tools.approve_for_order(get_store(), request_id, buyer_id, body.supplier_id, time.time()))
    except KeyError:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "request not found"})
    except ValueError as exc:
        status = 409 if "only a recommended" in str(exc) else 422
        raise HTTPException(status_code=status, detail={"code": "not_approvable", "message": str(exc)})


@app.get("/a2a/suppliers/{supplier_id}/.well-known/agent.json", tags=["a2a"], summary="Agent card of a supplier agent")
def agent_card(supplier_id: str, store: Store = Depends(get_store)) -> dict[str, Any]:
    supplier = store.get("supplier", supplier_id)
    if supplier is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "supplier agent not found"})
    return {"name": supplier["name"], "id": supplier_id, "url": f"/a2a/suppliers/{supplier_id}/tasks",
            "auth": "bearer", "skills": [{"id": "request_quote", "description": "Quote a price for an item and quantity"}]}


@app.post("/a2a/suppliers/{supplier_id}/tasks", response_model=TaskOut, tags=["a2a"],
          summary="A supplier agent receives a request_quote task and returns only the quote",
          responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}})
def task(supplier_id: str, body: TaskIn, request: Request) -> TaskOut:
    try:
        result = procurement_tools.handle_task(get_store(), supplier_id, _bearer(request), body.model_dump(), time.time())
    except PermissionError as exc:
        status = 403 if "another supplier" in str(exc) else 401
        raise HTTPException(status_code=status, detail={"code": "forbidden" if status == 403 else "unauthenticated", "message": str(exc)})
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "unsupported", "message": str(exc)})
    return TaskOut(task_id=result["task_id"], state=result["state"],
                   artifact=QuoteOut(**result["artifact"]) if result["artifact"] else None)


@app.get("/a2a/suppliers/{supplier_id}/requests", response_model=list[InboxItemOut], tags=["a2a"],
         summary="A supplier agent reads its own inbox only",
         responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}})
def inbox(supplier_id: str, request: Request) -> list[InboxItemOut]:
    try:
        return [InboxItemOut(**i) for i in procurement_tools.supplier_inbox(get_store(), supplier_id, _bearer(request))]
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail={"code": "forbidden", "message": str(exc)})
