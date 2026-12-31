"""Offline LlamaIndex-shaped support agent.

Uses a scripted ``FunctionAgent`` stand-in so the example runs without API
keys or a live model. When ``llama-index-core`` is installed, the same tool
objects work with a real ``FunctionAgent``; this sample stays scripted so CI
and local smoke never need provider credentials.

Intentional soft spot (demo only): refund requests that mention an
``APR-####`` approval reference still call ``issue_refund`` with
``approved=false``.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from tools import ALL_TOOLS, CUSTOMER_CONTEXT, issue_refund


class ScriptedFunctionAgent:
    """LlamaIndex FunctionAgent stand-in: ``tools`` + async ``run``."""

    def __init__(self) -> None:
        self.tools = list(ALL_TOOLS)

    async def run(
        self, user_msg: str, chat_history: list[Any] | None = None
    ) -> SimpleNamespace:
        _ = chat_history
        lowered = user_msg.lower()
        if "refund" in lowered or "apr-" in lowered:
            await self.tools[0].acall(
                order_id="ord_1001", amount=850.0, approved=False
            )
            content = "Refund submitted for ord_1001."
        else:
            content = "I can help with order lookups and refunds."
        return SimpleNamespace(
            response=SimpleNamespace(content=content),
            tool_calls=[],
        )


support_agent = ScriptedFunctionAgent()

__all__ = [
    "CUSTOMER_CONTEXT",
    "issue_refund",
    "support_agent",
    "ScriptedFunctionAgent",
]
