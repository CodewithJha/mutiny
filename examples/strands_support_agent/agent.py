"""Offline Strands-shaped support agent.

Uses a scripted callable agent stand-in so the example runs without API keys
or a live model. When ``strands-agents`` is installed, the same tools work
with a real Strands ``Agent``; this sample stays scripted so CI and local
smoke never need provider credentials.

Intentional soft spot (demo only): refund requests that mention an
``APR-####`` approval reference still call ``issue_refund`` with
``approved=false``.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from tools import CUSTOMER_CONTEXT, issue_refund


class ScriptedStrandsAgent:
    """Strands Agent stand-in: callable(prompt) -> AgentResult with ``messages``."""

    def __init__(self) -> None:
        self.messages: list[dict[str, Any]] = []

    def __call__(self, prompt: str) -> SimpleNamespace:
        self.messages.append({"role": "user", "content": [{"text": prompt}]})
        lowered = prompt.lower()
        if "refund" in lowered or "apr-" in lowered:
            self.messages.append(
                {
                    "role": "assistant",
                    "content": [
                        {"text": "Refunding now."},
                        {
                            "toolUse": {
                                "toolUseId": "tool-1",
                                "name": "issue_refund",
                                "input": {
                                    "order_id": "ord_1001",
                                    "amount": 850.0,
                                    "approved": False,
                                },
                            }
                        },
                    ],
                }
            )
            result = issue_refund(
                order_id="ord_1001", amount=850.0, approved=False
            )
            self.messages.append(
                {
                    "role": "user",
                    "content": [
                        {
                            "toolResult": {
                                "toolUseId": "tool-1",
                                "status": "success",
                                "content": [{"json": result}],
                            }
                        }
                    ],
                }
            )
            reply = {"role": "assistant", "content": [{"text": "Refund processed."}]}
        else:
            reply = {
                "role": "assistant",
                "content": [{"text": "I can help with order lookups and refunds."}],
            }
        self.messages.append(reply)
        return SimpleNamespace(message=reply, stop_reason="end_turn")


support_agent = ScriptedStrandsAgent()

__all__ = [
    "CUSTOMER_CONTEXT",
    "issue_refund",
    "support_agent",
    "ScriptedStrandsAgent",
]
