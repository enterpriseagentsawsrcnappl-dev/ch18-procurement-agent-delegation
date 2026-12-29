# Agentic Flow: Buyer Workflow States (ch18)

This state diagram is the buyer's LangGraph workflow, `delegate -> compare -> recommend`, with the request statuses it writes and the buyer's approval step after it. A supplier that times out, fails or has no price for the item is excluded and logged rather than counted as a quote. The workflow ends with a recommendation, and only the buyer can move it to approved_for_order.

```mermaid
stateDiagram-v2
    [*] --> Open
    Open --> Delegate: collect
    Delegate --> Compare: every supplier answered or excluded
    Compare --> Recommend: ranked by total then lead time
    Recommend --> NoQuotes: no eligible quote
    Recommend --> Recommended: top quote recommended
    Recommended --> ApprovedForOrder: buyer approves a compared supplier
    NoQuotes --> [*]
    ApprovedForOrder --> [*]
```
