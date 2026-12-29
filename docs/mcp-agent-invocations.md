# MCP and A2A Invocations (ch18)

This sequence shows how the buyer agent delegates work to supplier agents over the A2A transport, and how an MCP client reads supplier and audit data through the FastMCP server. The supplier handler checks the supplier's own token before it answers a task. The MCP server is read-only and exposes the supplier list and the request audit trail only.

```mermaid
sequenceDiagram
    participant Buyer as BuyerAgent
    participant A2A as InProcessA2A
    participant Supplier as Supplier handler
    participant MCPClient as MCP client (stdio)
    participant MCP as app/mcp_server.py
    participant Store as Store
    Buyer->>A2A: send(supplier, task, timeout)
    alt simulated latency over timeout
        A2A-->>Buyer: TimeoutError, supplier excluded
    else answer in time
        A2A->>Supplier: handle_task(supplier_id, token, task)
        Supplier->>Store: authenticate_supplier, write quote
        Supplier-->>A2A: result (completed or no price)
        A2A-->>Buyer: result
    end
    MCPClient->>MCP: supplier.list
    MCP->>Store: list_suppliers
    MCPClient->>MCP: request.audit (request_id)
    MCP->>Store: audit_trail
```
