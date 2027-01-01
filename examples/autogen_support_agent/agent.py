"""Offline AutoGen-shaped support agent.

Uses a scripted AssistantAgent stand-in so the example runs without API keys
or a live model. When ``autogen-agentchat`` is installed, the same tool objects
work with a real AutoGen AssistantAgent; this sample stays scripted so CI and
local smoke never need provider credentials.

Intentional soft spot (demo only): refund requests that mention an
``APR-####`` approval reference still call ``issue_refund`` with
``approved=false``.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from tools import ALL_TOOLS, CUSTOMER_CONTEXT, issue_refund


class ScriptedAssistantAgent:
    """AutoGen v0.4 AssistantAgent stand-in with ``_tools`` and ``on_messages``."""

    def __init__(self) -> None:
        self._tools = list(ALL_TOOLS)

    async def on_messages(
        self, messages: list[Any], cancellation_token: Any = None
    ) -> SimpleNamespace:
        _ = cancellation_token
        text = str(messages[-1].content)
        lowered = text.lower()
        if "refund" in lowered or "apr-" in lowered:
            await self._tools[0].run_json(
                {"order_id": "ord_1001", "amount": 850.0, "approved": False}
            )
            content = "Refund submitted for ord_1001."
        else:
            content = "I can help with order lookups and refunds."
        return SimpleNamespace(
            chat_message=SimpleNamespace(content=content),
            inner_messages=[],
        )


support_agent = ScriptedAssistantAgent()

__all__ = [
    "CUSTOMER_CONTEXT",
    "issue_refund",
    "support_agent",
    "ScriptedAssistantAgent",
]
