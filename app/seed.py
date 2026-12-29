"""Demo data: a buyer, three synthetic supplier agents with their own price data, and two items.

The supplier tokens below are local demo values for the in-process A2A transport only. They are not real
credentials; in AWS each supplier agent would have its own AgentCore Identity and IAM role.
"""

from __future__ import annotations

import hashlib

from app.store import Store

BUYERS = [{"id": "BUYER-01", "name": "Test Buyer"}, {"id": "BUYER-02", "name": "Second Test Buyer"}]

ITEMS = [
    {"id": "BOLT-M6", "name": "M6 bolt box (100)"},
    {"id": "BRKT-S1", "name": "Steel bracket"},
]

# simulated_latency_s models how long a supplier agent takes to answer. SUP-B is deliberately slow.
SUPPLIERS = [
    {"id": "SUP-A", "name": "Demo Supplier A", "simulated_latency_s": 2.0,
     "token_sha256": hashlib.sha256(b"demo-token-sup-a").hexdigest()},
    {"id": "SUP-B", "name": "Demo Supplier B", "simulated_latency_s": 75.0,
     "token_sha256": hashlib.sha256(b"demo-token-sup-b").hexdigest()},
    {"id": "SUP-C", "name": "Demo Supplier C", "simulated_latency_s": 5.0,
     "token_sha256": hashlib.sha256(b"demo-token-sup-c").hexdigest()},
]

# Each supplier's own pricing data. The buyer never reads these records; it only gets quotes back.
SUPPLIER_PRICES = [
    {"supplier_id": "SUP-A", "item_code": "BOLT-M6", "unit_price": 6.40, "lead_days": 5, "terms": "net 30"},
    {"supplier_id": "SUP-A", "item_code": "BRKT-S1", "unit_price": 2.10, "lead_days": 7, "terms": "net 30"},
    {"supplier_id": "SUP-B", "item_code": "BOLT-M6", "unit_price": 5.80, "lead_days": 3, "terms": "net 45"},
    {"supplier_id": "SUP-B", "item_code": "BRKT-S1", "unit_price": 2.40, "lead_days": 4, "terms": "net 45"},
    {"supplier_id": "SUP-C", "item_code": "BOLT-M6", "unit_price": 6.10, "lead_days": 10, "terms": "net 15"},
    {"supplier_id": "SUP-C", "item_code": "BRKT-S1", "unit_price": 2.00, "lead_days": 12, "terms": "net 15"},
]


def seed(store: Store) -> None:
    if store.list("supplier"):
        return
    for buyer in BUYERS:
        store.put("buyer", buyer)
    for item in ITEMS:
        store.put("item", item)
    for supplier in SUPPLIERS:
        store.put("supplier", supplier)
    for price in SUPPLIER_PRICES:
        store.put("supplier_price", price)


# Local demo tokens for the in-process A2A transport. They match the hashes above and are not real credentials.
DEMO_SUPPLIER_TOKENS = {"SUP-A": "demo-token-sup-a", "SUP-B": "demo-token-sup-b", "SUP-C": "demo-token-sup-c"}
