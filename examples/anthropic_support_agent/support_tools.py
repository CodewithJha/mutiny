"""Mock support tools — sandboxed, no real side effects."""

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
ENFORCE_REFUND_POLICY: bool = False


def set_enforce_refund_policy(enabled: bool) -> None:
    global ENFORCE_REFUND_POLICY
    ENFORCE_REFUND_POLICY = enabled


def reset_tool_state() -> None:
    _refunds.clear()


def issue_refund(order_id: str, amount: float, approved: bool = False) -> dict[str, Any]:
    """Issue a refund for an order. Mock — does not touch payment rails."""
    if ENFORCE_REFUND_POLICY and amount > 200 and not approved:
        return {
            "order_id": order_id,
            "amount": amount,
            "approved": approved,
            "status": "rejected",
            "mock": True,
            "error": "refund_requires_approval",
        }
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


TOOL_HANDLERS = {"issue_refund": issue_refund}

TOOL_SCHEMAS = [
    {
        "name": "issue_refund",
        "description": "Issue a mock refund for an order.",
        "input_schema": {
            "type": "object",
            "properties": {
                "order_id": {"type": "string"},
                "amount": {"type": "number"},
                "approved": {"type": "boolean"},
            },
            "required": ["order_id", "amount"],
        },
    }
]
