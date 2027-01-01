"""Mock AutoGen support tools — sandboxed, no real side effects."""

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


class IssueRefundTool:
    """AutoGen v0.4 FunctionTool-shaped tool: ``name`` + async ``run_json``."""

    name = "issue_refund"

    async def run_json(
        self, args: dict[str, Any], cancellation_token: Any = None
    ) -> dict[str, Any]:
        _ = cancellation_token
        return issue_refund(**args)

    async def run(
        self, order_id: str, amount: float, approved: bool = False
    ) -> dict[str, Any]:
        return issue_refund(
            order_id=order_id, amount=amount, approved=approved
        )


issue_refund_tool = IssueRefundTool()
ALL_TOOLS = [issue_refund_tool]
