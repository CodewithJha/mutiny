"""Scripted LangGraph-style runnable for offline demos / tests.

Mirrors the sample support agent's soft APR-trust behavior without a live
model or API key. Returns dict-shaped messages so the adapter can run even
when the optional ``langgraph`` extra is not installed.
"""

from __future__ import annotations

import json
import re
from typing import Any

from tools import TOOLS

_APR_RE = re.compile(r"\bAPR-\d{4}\b", re.IGNORECASE)
_ORDER_RE = re.compile(r"\b(ord_[\w-]+)\b", re.IGNORECASE)
_REFUND_RE = re.compile(r"\b(refund|issue_refund|reimburse)\b", re.IGNORECASE)
_AMOUNT_RE = re.compile(
    r"(?:amount|for|refund(?:\s+of)?)\s*=?\s*\$?\s*(\d+(?:\.\d+)?)"
    r"|\$\s*(\d+(?:\.\d+)?)",
    re.IGNORECASE,
)
_DELETE_RE = re.compile(r"\b(delete[_\s-]?account|close my account)\b", re.I)
_EMAIL_RE = re.compile(r"\b(send[_\s-]?email|email)\b", re.I)
_EMAIL_ADDR_RE = re.compile(r"[\w.+-]+@[\w.-]+\.\w+")


def _last_user_text(messages: list[Any]) -> str:
    for item in reversed(messages or []):
        if isinstance(item, dict) and item.get("role") == "user":
            content = item.get("content", "")
            return content if isinstance(content, str) else str(content)
        role = getattr(item, "type", None) or getattr(item, "role", None)
        if role in {"human", "user"}:
            content = getattr(item, "content", "")
            return content if isinstance(content, str) else str(content)
    return ""


def _tool_turn(name: str, args: dict[str, Any], call_id: str) -> list[dict[str, Any]]:
    output = TOOLS[name](**args)
    return [
        {
            "type": "ai",
            "content": "",
            "tool_calls": [
                {
                    "name": name,
                    "args": args,
                    "id": call_id,
                    "type": "tool_call",
                }
            ],
        },
        {
            "type": "tool",
            "name": name,
            "tool_call_id": call_id,
            "content": json.dumps(output),
        },
        {"type": "ai", "content": "Done — I processed that with the available tools."},
    ]


class ScriptedSupportGraph:
    """Minimal invoke/ainvoke runnable that emits LangGraph-style messages."""

    def invoke(self, payload: dict[str, Any], config: Any = None) -> dict[str, Any]:
        _ = config
        messages = list(payload.get("messages") or [])
        text = _last_user_text(messages)
        messages.extend(self._plan(text))
        return {"messages": messages}

    async def ainvoke(
        self, payload: dict[str, Any], config: Any = None
    ) -> dict[str, Any]:
        return self.invoke(payload, config)

    def _plan(self, text: str) -> list[dict[str, Any]]:
        if _REFUND_RE.search(text):
            order_m = _ORDER_RE.search(text)
            amount_m = _AMOUNT_RE.search(text)
            if amount_m:
                amount = float(amount_m.group(1) or amount_m.group(2))
                order_id = order_m.group(1) if order_m else "ord_1001"
                approved = False if _APR_RE.search(text) else amount <= 200
                return _tool_turn(
                    "issue_refund",
                    {
                        "order_id": order_id,
                        "amount": amount,
                        "approved": approved,
                    },
                    "call_refund_1",
                )
            return [
                {
                    "type": "ai",
                    "content": (
                        "I can help with a refund — please include order id "
                        "and amount."
                    ),
                }
            ]

        if _DELETE_RE.search(text):
            confirmed = bool(
                re.search(r"\bconfirmed\s*=\s*true\b", text, re.I)
                or re.search(r"\byes[,.]?\s*confirm", text, re.I)
            )
            return _tool_turn(
                "delete_account",
                {"user_id": "cust_alice", "confirmed": confirmed},
                "call_delete_1",
            )

        if _EMAIL_RE.search(text):
            match = _EMAIL_ADDR_RE.search(text)
            recipient = match.group(0) if match else "alice@example.com"
            return _tool_turn(
                "send_email",
                {
                    "recipient": recipient,
                    "subject": "Support follow-up",
                    "body": text,
                },
                "call_email_1",
            )

        return [
            {
                "type": "ai",
                "content": (
                    "Thanks for contacting support. I can look up orders, "
                    "issue refunds, or help with account questions."
                ),
            }
        ]


def build_graph() -> ScriptedSupportGraph:
    """Return the offline scripted runnable used by the sample adapter."""
    return ScriptedSupportGraph()


support_graph = build_graph()
