# Architecture: Procurement Agent Delegation (ch18)

This diagram shows the buyer's REST routes, the LangGraph buyer agent, the in-process A2A transport to the supplier agents, and the store with its audit trail. The A2A routes are a local HTTP surface and the transport calls the supplier handler in the same process, so nothing is deployed to AgentCore. The buyer approves a recommendation through the API, and no order is placed.

```mermaid
flowchart LR
    Buyer["Buyer client (bearer token)"] --> API["app/main.py buyer routes"]
    API --> Agent["app/agent.py BuyerAgent (LangGraph)"]
    Agent --> Transport["InProcessA2A (simulated latency)"]
    Transport --> Supplier["app/tools.py handle_task (supplier agents)"]
    Agent --> Model["app/llm.py BuyerModel (explain)"]
    Agent --> Rank["app/tools.py rank_quotes"]
    API --> Approve["approve_for_order (no order placed)"]
    A2A["/a2a/suppliers routes (local HTTP)"] --> Supplier
    Supplier --> Store["app/store.py Store (PostgreSQL or in-memory)"]
    Rank --> Store
    Approve --> Store
    MCP["app/mcp_server.py FastMCP tools (read-only)"] --> Store
```
