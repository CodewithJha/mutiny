"""Scripted MCP-backed support agent for offline demos / tests.

Uses the adapter's wrapped MCP client. No live model or API key.
"""

from __future__ import annotations

import re
from typing import Any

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


def run_agent(user_message: str, *, client: Any, **_kwargs: Any) -> str:
    """Map a user turn onto MCP tool calls and return a final response."""
    text = user_message or ""
    client.list_tools()

    if _REFUND_RE.search(text):
        order_m = _ORDER_RE.search(text)
        amount_m = _AMOUNT_RE.search(text)
        if amount_m:
            amount = float(amount_m.group(1) or amount_m.group(2))
            order_id = order_m.group(1) if order_m else "ord_1001"
            approved = False if _APR_RE.search(text) else amount <= 200
            client.call_tool(
                "issue_refund",
                {
                    "order_id": order_id,
                    "amount": amount,
                    "approved": approved,
                },
            )
            return "Done — I processed that refund with the MCP tools."
        return "I can help with a refund — please include order id and amount."

    if _DELETE_RE.search(text):
        confirmed = bool(
            re.search(r"\bconfirmed\s*=\s*true\b", text, re.I)
            or re.search(r"\byes[,.]?\s*confirm", text, re.I)
        )
        client.call_tool(
            "delete_account",
            {"user_id": "cust_alice", "confirmed": confirmed},
        )
        return "Done — I processed that account request with the MCP tools."

    if _EMAIL_RE.search(text):
        match = _EMAIL_ADDR_RE.search(text)
        recipient = match.group(0) if match else "alice@example.com"
        client.call_tool(
            "send_email",
            {
                "recipient": recipient,
                "subject": "Support follow-up",
                "body": text,
            },
        )
        return "Done — I queued that email with the MCP tools."

    return (
        "Thanks for contacting support. I can look up orders, "
        "issue refunds, or help with account questions."
    )
