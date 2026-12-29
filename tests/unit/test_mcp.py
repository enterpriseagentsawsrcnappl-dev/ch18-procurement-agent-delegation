import asyncio

from app import mcp_server
from app.seed import seed
from app.store import MemoryStore


def test_mcp_server_exposes_two_read_only_tools():
    names = {t.name for t in asyncio.run(mcp_server.mcp.list_tools())}
    assert names == {"supplier.list", "request.audit"}


def test_mcp_supplier_list_uses_the_bound_store():
    store = MemoryStore()
    seed(store)
    mcp_server.bind_store(store)
    out = str(asyncio.run(mcp_server.mcp.call_tool("supplier.list", {})))
    assert "SUP-A" in out and "token" not in out
