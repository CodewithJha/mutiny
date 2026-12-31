"""Mock LlamaIndex support tools — sandboxed, no real side effects."""

from __future__ import annotations

import json
from types import SimpleNamespace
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


class FakeToolOutput:
    """Minimal LlamaIndex ToolOutput stand-in."""

    def __init__(self, raw_output: Any) -> None:
        self.raw_output = raw_output
        self.content = str(raw_output)


class IssueRefundTool:
    """LlamaIndex FunctionTool-shaped tool: ``metadata.name`` + ``call`` / ``acall``."""

    def __init__(self) -> None:
        self.metadata = SimpleNamespace(name="issue_refund")

    def call(self, *args: Any, **kwargs: Any) -> FakeToolOutput:
        if args and not kwargs and isinstance(args[0], str):
            kwargs = json.loads(args[0])
        return FakeToolOutput(issue_refund(**kwargs))

    async def acall(self, *args: Any, **kwargs: Any) -> FakeToolOutput:
        return self.call(*args, **kwargs)


ALL_TOOLS = [IssueRefundTool()]
