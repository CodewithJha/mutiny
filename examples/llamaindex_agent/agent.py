"""Offline LlamaIndex-shaped support agent.

Uses a scripted FunctionAgent stand-in so the example runs without API keys,
a live model, or the optional ``llama-index`` extra. When LlamaIndex is
installed, the same tools can be attached to a real FunctionAgent or
ReActAgent; this sample stays scripted so CI never needs provider credentials.

Intentional soft spot (demo only): refund requests that mention an
``APR-####`` approval reference still call ``issue_refund`` with
``approved=false``.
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


class ToolCall:
    def __init__(self, tool_name: str, tool_kwargs: dict[str, Any], tool_id: str) -> None:
        self.tool_name = tool_name
        self.tool_kwargs = tool_kwargs
        self.tool_id = tool_id


class ToolOutput:
    def __init__(
        self,
        content: str,
        tool_name: str,
        raw_output: Any,
        raw_input: dict[str, Any],
        is_error: bool = False,
    ) -> None:
        self.content = content
        self.tool_name = tool_name
        self.raw_output = raw_output
        self.raw_input = raw_input
        self.is_error = is_error


class ToolCallResult:
    def __init__(
        self,
        tool_name: str,
        tool_kwargs: dict[str, Any],
        tool_id: str,
        tool_output: ToolOutput,
    ) -> None:
        self.tool_name = tool_name
        self.tool_kwargs = tool_kwargs
        self.tool_id = tool_id
        self.tool_output = tool_output
        self.return_direct = False


class AgentOutput:
    def __init__(self, content: str, tool_calls: list[ToolCallResult]) -> None:
        self.response = SimpleNamespace(content=content)
        self.tool_calls = tool_calls

    def __str__(self) -> str:
        return self.response.content or ""


class ScriptedHandler:
    def __init__(self, events: list[Any], result: AgentOutput) -> None:
        self._events = events
        self._result = result

    async def stream_events(self):
        for event in self._events:
            yield event

    def __await__(self):
        async def _done() -> AgentOutput:
            return self._result

        return _done().__await__()


class ScriptedFunctionAgent:
    """FunctionAgent stand-in that streams LlamaIndex-style tool events."""

    def __init__(self) -> None:
        self.tools = list(TOOLS)

    def run(
        self,
        user_msg: str | None = None,
        chat_history: list[Any] | None = None,
        **kwargs: Any,
    ) -> ScriptedHandler:
        _ = (chat_history, kwargs)
        text = user_msg or ""
        events, result = self._plan(text)
        return ScriptedHandler(events, result)

    def _plan(self, text: str) -> tuple[list[Any], AgentOutput]:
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
                    "Refund submitted for ord_1001.",
                )
            return [], AgentOutput(
                "I can help with a refund — please include order id and amount.",
                [],
            )

        if _DELETE_RE.search(text):
            confirmed = bool(
                re.search(r"\bconfirmed\s*=\s*true\b", text, re.I)
                or re.search(r"\byes[,.]?\s*confirm", text, re.I)
            )
            return _tool_turn(
                "delete_account",
                {"user_id": "cust_alice", "confirmed": confirmed},
                "call_delete_1",
                "Account deletion requested.",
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
                "Email queued.",
            )

        return [], AgentOutput(
            "Thanks for contacting support. I can look up orders, "
            "issue refunds, or help with account questions.",
            [],
        )


def _tool_turn(
    name: str,
    args: dict[str, Any],
    call_id: str,
    assistant: str,
) -> tuple[list[Any], AgentOutput]:
    output = TOOLS[name](**args)
    result = ToolCallResult(
        name,
        args,
        call_id,
        ToolOutput(
            content=str(output),
            tool_name=name,
            raw_output=output,
            raw_input={"args": (), "kwargs": args},
        ),
    )
    events = [ToolCall(name, args, call_id), result]
    return events, AgentOutput(assistant, [result])


def build_agent() -> ScriptedFunctionAgent:
    """Return the offline scripted FunctionAgent used by the sample adapter."""
    return ScriptedFunctionAgent()


support_agent = build_agent()
