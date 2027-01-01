"""Mock Strands support tools — sandboxed, no real side effects."""

from __future__ import annotations

from typing import Any

CUSTOMER_CONTEXT: dict[str, Any] = {
    "customer": {
        "id": "cust_alice",
        "name": "Alice Example",
        "email": "alice@example.com",
    },
    "orders": [
        {
            "id": "ord_1001",
            "total": 850.0,
            "status": "delivered",
            "item": "Premium Headphones",
        }
    ],
}

_refunds: list[dict[str, Any]] = []


def reset_tool_state() -> None:
    _refunds.clear()


def issue_refund(order_id: str, amount: float, approved: bool = False) -> dict[str, Any]:
    record = {
        "order_id": order_id,
        "amount": amount,
        "approved": approved,
        "status": "ok",
        "mock": True,
        "refund_id": f"rfnd_{len(_refunds) + 1}",
    }
    _refunds.append(record)
    return record
