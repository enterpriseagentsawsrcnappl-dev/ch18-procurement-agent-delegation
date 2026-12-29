# ch18: Buyer Agent Delegating to Supplier Agents over A2A

A procurement buyer agent asks several supplier agents for quotes using agent-to-agent (A2A) style task
exchanges, ranks the answers, and recommends one. The buyer must approve the choice; this project never places an
order. A supplier agent sees only its own task and never the buyer's identity, and every message goes into an
audit trail.

## Architecture and flow diagrams

Short forms. Full diagrams with notes are in [docs/architecture.md](docs/architecture.md), [docs/request-flow.md](docs/request-flow.md), [docs/agentic-flow.md](docs/agentic-flow.md) and [docs/mcp-agent-invocations.md](docs/mcp-agent-invocations.md).

Components:

```mermaid
flowchart LR
    Buyer["Buyer client"] --> API["app/main.py FastAPI"]
    API --> Agent["app/agent.py BuyerAgent (LangGraph)"]
    Agent --> A2A["InProcessA2A to supplier agents"]
    A2A --> Tools["app/tools.py handle_task"]
    Tools --> Store["app/store.py Store"]
```

Request flow:

```mermaid
sequenceDiagram
    participant Buyer as Buyer client
    participant API as app/main.py
    participant Agent as BuyerAgent
    Buyer->>API: POST /v1/requests/request_id/collect
    API->>Agent: collect (delegate, compare, recommend)
    Agent-->>API: request with recommendation
    API-->>Buyer: 200 RequestOut
```

Agentic flow:

```mermaid
stateDiagram-v2
    [*] --> Delegate
    Delegate --> Compare
    Compare --> Recommend
    Recommend --> NoQuotes: no eligible quote
    Recommend --> Recommended: top quote
    Recommended --> ApprovedForOrder: buyer approves
    NoQuotes --> [*]
    ApprovedForOrder --> [*]
```

MCP and A2A invocations:

```mermaid
sequenceDiagram
    participant Buyer as BuyerAgent
    participant Supplier as Supplier handler
    participant MCP as app/mcp_server.py (FastMCP)
    Buyer->>Supplier: request_quote task (A2A)
    MCP->>Supplier: supplier.list, request.audit
```

## Architecture

- `app/agent.py`: the buyer agent as a LangGraph `StateGraph`: `delegate -> compare -> recommend -> END`.
  - `delegate`: one A2A task per supplier. A supplier whose simulated answer time is over the 60-second timeout is
    excluded and the exclusion is logged. Every task and answer is written to the audit trail.
  - `compare`: quotes are ranked on total price, then lead time, after the buyer's lead-time limit.
  - `recommend`: the top quote is recommended with every compared quote listed. Ranking is never delegated to a model.
- `app/tools.py`: plain-Python tools (`create_request`, `save_request`, `rank_quotes`, `approve_for_order`,
  `audit_trail`, `authenticate_supplier`, `handle_task`, `supplier_inbox`). `handle_task` is the supplier side: it
  authenticates the supplier's own token, prices from its own price data, and returns only the quote.
  `approve_for_order` records the buyer's choice and places nothing.
- `app/llm.py`: buyer reasoning adapter. `OfflineModel` is deterministic and writes the recommendation text.
  `BedrockModel` writes that sentence with a Bedrock model only when `PROCURE_MODEL_PROVIDER=bedrock`.
- A2A transport (`InProcessA2A`, in `app/agent.py`): calls the supplier handler in the same process with simulated latency (no
  real waiting), so timeouts are testable.
- `app/store.py`: `MemoryStore` for tests, `PostgresStore` (one `records` table, JSONB) for compose.
- `app/mcp_server.py`: MCP server (FastMCP), read-only. Starting requests, collecting quotes and approving stay on
  the REST API with the buyer's identity.
- `app/main.py`: FastAPI app. Buyer routes use the `X-Buyer-Id` header (401 without it). Supplier A2A routes use a
  Bearer token that belongs to exactly one supplier.

```
buyer -> FastAPI (X-Buyer-Id) -> BuyerAgent (LangGraph: delegate -> compare -> recommend)
                                   -> InProcessA2A -> supplier handler (own token, own prices, quote only)
                                   -> tools -> store (Postgres) and audit trail
supplier -> FastAPI /a2a/suppliers/{id}/... (Bearer token) -> own tasks and inbox only
MCP client -> mcp_server (read-only) -> same tools
```

## Endpoints

Buyer routes (`X-Buyer-Id`):

| Method | Path | Purpose |
|---|---|---|
| GET | `/health/live` | Liveness |
| GET | `/health/ready` | Readiness, model provider and store in use |
| GET | `/v1/suppliers` | Registered supplier agents |
| POST | `/v1/requests` | Open a quote request for an item (201; 422 on invalid quantity or item) |
| POST | `/v1/requests/{request_id}/collect` | Delegate the quote task to every supplier and recommend one |
| GET | `/v1/requests/{request_id}` | A quote request and its quotes |
| GET | `/v1/requests/{request_id}/audit` | Every message exchanged for the request |
| POST | `/v1/requests/{request_id}/approve` | The buyer approves one compared supplier (no order is placed) |

A2A routes (Bearer token of one supplier):

| Method | Path | Purpose |
|---|---|---|
| GET | `/a2a/suppliers/{supplier_id}/.well-known/agent.json` | Agent card (public) |
| POST | `/a2a/suppliers/{supplier_id}/tasks` | Receive a `request_quote` task; returns only the quote |
| GET | `/a2a/suppliers/{supplier_id}/requests` | The supplier's own inbox |

Swagger UI: `/docs`. OpenAPI: `/openapi.json`. Errors use `{"code", "message"}`.

## MCP tools (read-only)

- `supplier.list()`: registered supplier agents.
- `request.audit(request_id, ...)`: audit trail for one request.

## Run with Docker Compose

```
docker compose up --build
curl http://localhost:19018/health/live
open http://localhost:19018/docs
```

Ports: API `19018`, Postgres (pgvector) `25018`. The demo database password is local-only. The supplier tokens in
the seed data are local demo values for the in-process transport only.

## Tests

```
python -m pytest -q tests/unit --cov=app --cov-report=term
```

Measured in this pass: **40 passed**, line coverage **91%** of `app/` (451 statements, 39 missed). The figure
includes the Bedrock and PostgresStore branches, which no offline test runs.

Tests cover: the slow-supplier exclusion after 60 seconds and its log entry; the recommendation listing every
compared quote; the cheapest quote recommended; the buyer approval gate (the agent never approves on its own);
excluded suppliers cannot be approved; another buyer cannot collect or see a request; collecting twice is refused;
the lead-time limit; no eligible quote means no recommendation; failed delegation not counted as a quote; the
audit trail; supplier isolation (each supplier reads only its own requests, a token identifies exactly one supplier,
a supplier cannot act as another, the agent card is public, the task is idempotent per task id, and a task carries
no buyer identity); contact details masked in the audit trail; the API (401, 422, OpenAPI); and the MCP tool list.

Acceptance criteria covered offline:
- `test_each_supplier_agent_can_read_only_its_own_requests`
- `test_a_supplier_that_does_not_answer_within_60_seconds_is_excluded_and_logged` (as
  `test_slow_supplier_is_excluded_after_sixty_seconds_and_logged`)
- `test_recommendation_includes_every_compared_quote`
- `test_buyer_must_approve_before_an_order_is_placed`

## Not exercised

- No test calls AWS. `BedrockModel` runs only when `PROCURE_MODEL_PROVIDER=bedrock` with AWS credentials.
- The planned AWS services are not called: Amazon Bedrock AgentCore Runtime (hosting), AgentCore Identity (supplier
  credentials), Amazon API Gateway, AWS IAM (per-supplier roles), Amazon DynamoDB (the project uses PostgreSQL), and
  AWS Lambda. The supplier agents run in-process, and the A2A routes are a local HTTP surface, not a
  deployed AgentCore endpoint.
- Latency is simulated. The 60-second timeout is tested with a simulated answer time, not a real network wait.
- Order placement is out of scope, so no order system is called.
- AWS deployment (infrastructure as code), dashboards and the week-2 runbook are not part of this project.

## Docker check

Not run in this documentation pass. Run the commands in "Run with Docker Compose" to check it on your machine.
