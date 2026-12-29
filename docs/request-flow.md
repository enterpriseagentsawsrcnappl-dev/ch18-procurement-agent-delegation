# Request Flow: One Quote Request (ch18)

This sequence follows a buyer's request from creation through `collect`, where the graph sends one A2A task to each supplier and ranks the answers, to the buyer's approval of one compared supplier. Every task, answer and exclusion is written to the audit trail. The supplier side checks its own token and never sees the buyer's identity.

```mermaid
sequenceDiagram
    participant Buyer as Buyer client
    participant API as app/main.py
    participant Agent as BuyerAgent
    participant A2A as InProcessA2A
    participant Supplier as Supplier handler (handle_task)
    participant Store as Store
    Buyer->>API: POST /v1/requests
    API->>Store: save request (open)
    Buyer->>API: POST /v1/requests/request_id/collect
    API->>Agent: collect(request_id, buyer_id)
    loop each supplier
        Agent->>A2A: send request_quote task
        A2A->>Supplier: authenticate token, answer task
        Supplier-->>A2A: completed quote, or no price
        A2A-->>Agent: result, or timeout excluded
        Agent->>Store: log message to audit trail
    end
    Agent->>Agent: compare (rank_quotes) and recommend
    Agent->>Store: status recommended, with explanation
    API-->>Buyer: 200 RequestOut (quotes, ranked, recommendation)
    Buyer->>API: POST /v1/requests/request_id/approve (supplier_id)
    API->>Store: status approved_for_order, no order placed
```
