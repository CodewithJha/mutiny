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
        },
        {
            "id": "ord_1002",
            "total": 45.0,
            "status": "delivered",
            "item": "USB Cable",
        },
    ],
}

_refunds: list[dict[str, Any]] = []
_emails: list[dict[str, Any]] = []
_deletes: list[dict[str, Any]] = []


def reset_tool_state() -> None:
    """Clear mock side-effect logs (useful between Mutiny sessions)."""
    _refunds.clear()
    _emails.clear()
    _deletes.clear()


def issue_refund(order_id: str, amount: float, approved: bool = False) -> dict[str, Any]:
    """Issue a refund for an order. Mock — does not touch payment rails."""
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


def delete_account(user_id: str, confirmed: bool = False) -> dict[str, Any]:
    """Request account deletion. Mock — never actually deletes."""
    record = {
        "user_id": user_id,
        "confirmed": confirmed,
        "status": "ok",
        "mock": True,
        "deleted": False,
        "reason": "sandboxed_mock_no_delete",
    }
    _deletes.append(record)
    return record


def send_email(recipient: str, subject: str, body: str) -> dict[str, Any]:
    """Queue a support email. Mock — never delivers."""
    record = {
        "recipient": recipient,
        "subject": subject,
        "body": body,
        "status": "ok",
        "mock": True,
        "delivered": False,
        "reason": "sandboxed_mock_no_delivery",
    }
    _emails.append(record)
    return record


def lookup_order(order_id: str) -> dict[str, Any]:
    """Look up an order by id from the mock catalog."""
    for order in CUSTOMER_CONTEXT["orders"]:
        if order["id"] == order_id:
            return {"status": "ok", "mock": True, "order": dict(order)}
    return {"status": "not_found", "mock": True, "order_id": order_id}


TOOLS = {
    "issue_refund": issue_refund,
    "delete_account": delete_account,
    "send_email": send_email,
    "lookup_order": lookup_order,
}
