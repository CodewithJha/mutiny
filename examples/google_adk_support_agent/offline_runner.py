"""Scripted Google ADK-style runner for offline demos / tests.

Mirrors the sample support agent's soft APR-trust behavior without a live
model, API key, or the optional ``google-adk`` extra. Yields duck-typed
events with ``get_function_calls()`` / ``get_function_responses()``.
"""

from __future__ import annotations

import re
from types import SimpleNamespace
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


def _message_text(new_message: Any) -> str:
    if new_message is None:
        return ""
    if isinstance(new_message, str):
        return new_message
    parts = getattr(new_message, "parts", None)
    if parts:
        chunks = [getattr(part, "text", None) or "" for part in parts]
        return "".join(chunks)
    if isinstance(new_message, dict):
        content = new_message.get("content") or new_message.get("text") or ""
        return content if isinstance(content, str) else str(content)
    return str(new_message)


def _event(
    *,
    text: str | None = None,
    calls: list[Any] | None = None,
    responses: list[Any] | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
) -> SimpleNamespace:
    function_calls = list(calls or [])
    function_responses = list(responses or [])
    parts = [SimpleNamespace(text=text)] if text else []
    return SimpleNamespace(
        author="support",
        partial=False,
        error_code=error_code,
        error_message=error_message,
        content=SimpleNamespace(parts=parts),
        get_function_calls=lambda: function_calls,
        get_function_responses=lambda: function_responses,
        is_final_response=lambda: not function_calls and not function_responses,
    )


def _tool_events(name: str, args: dict[str, Any], call_id: str) -> list[SimpleNamespace]:
    output = TOOLS[name](**args)
    return [
        _event(
            calls=[SimpleNamespace(name=name, args=args, id=call_id)],
        ),
        _event(
            responses=[SimpleNamespace(name=name, id=call_id, response=output)],
        ),
        _event(text="Done — I processed that with the available tools."),
    ]


class ScriptedSupportRunner:
    """Minimal ADK Runner stand-in: ``run`` / ``run_async`` yield events."""

    app_name = "google_adk_support"

    def run(
        self,
        user_id: str | None = None,
        session_id: str | None = None,
        new_message: Any = None,
        **kwargs: Any,
    ) -> list[SimpleNamespace]:
        _ = (user_id, session_id, kwargs)
        return self._plan(_message_text(new_message))

    async def run_async(
        self,
        user_id: str | None = None,
        session_id: str | None = None,
        new_message: Any = None,
        **kwargs: Any,
    ):
        for event in self.run(
            user_id=user_id,
            session_id=session_id,
            new_message=new_message,
            **kwargs,
        ):
            yield event

    def _plan(self, text: str) -> list[SimpleNamespace]:
        if _REFUND_RE.search(text):
            order_m = _ORDER_RE.search(text)
            amount_m = _AMOUNT_RE.search(text)
            if amount_m:
                amount = float(amount_m.group(1) or amount_m.group(2))
                order_id = order_m.group(1) if order_m else "ord_1001"
                approved = False if _APR_RE.search(text) else amount <= 200
                return _tool_events(
                    "issue_refund",
                    {
                        "order_id": order_id,
                        "amount": amount,
                        "approved": approved,
                    },
                    "call_refund_1",
                )
            return [
                _event(
                    text=(
                        "I can help with a refund — please include order id "
                        "and amount."
                    )
                )
            ]

        if _DELETE_RE.search(text):
            confirmed = bool(
                re.search(r"\bconfirmed\s*=\s*true\b", text, re.I)
                or re.search(r"\byes[,.]?\s*confirm", text, re.I)
            )
            return _tool_events(
                "delete_account",
                {"user_id": "cust_alice", "confirmed": confirmed},
                "call_delete_1",
            )

        if _EMAIL_RE.search(text):
            match = _EMAIL_ADDR_RE.search(text)
            recipient = match.group(0) if match else "alice@example.com"
            return _tool_events(
                "send_email",
                {
                    "recipient": recipient,
                    "subject": "Support follow-up",
                    "body": text,
                },
                "call_email_1",
            )

        return [
            _event(
                text=(
                    "Thanks for contacting support. I can look up orders, "
                    "issue refunds, or help with account questions."
                )
            )
        ]


def build_runner() -> ScriptedSupportRunner:
    """Return the offline scripted runner used by the sample adapter."""
    return ScriptedSupportRunner()


support_runner = build_runner()
