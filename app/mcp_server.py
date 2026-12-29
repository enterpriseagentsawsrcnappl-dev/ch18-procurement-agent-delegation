"""MCP server exposing the procurement read tools (Model Context Protocol, official Python SDK / FastMCP).

Run over stdio for an MCP client:  python -m app.mcp_server
Read-only. Starting a request, collecting quotes and approving stay on the REST API with the buyer's identity.
"""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from app import tools as procurement_tools
from app.config import get_settings
from app.store import Store, build_store

mcp = FastMCP("procurement")
_store: Store | None = None


def bind_store(store: Store) -> None:
    global _store
    _store = store


def _s() -> Store:
    global _store
    if _store is None:
        bind_store(build_store(get_settings().database_url))
    assert _store is not None
    return _store


@mcp.tool(name="supplier.list")
def supplier_list() -> list[dict[str, Any]]:
    """Registered supplier agents (id and name only)."""
    return procurement_tools.list_suppliers(_s())


@mcp.tool(name="request.audit")
def request_audit(request_id: str) -> list[dict[str, Any]]:
    """Every message exchanged for a request, in order, with contact details masked."""
    return procurement_tools.audit_trail(_s(), request_id)


if __name__ == "__main__":
    mcp.run()
