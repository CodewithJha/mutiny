"""Offline FunctionModel for the PydanticAI sample.

Scripts tool calls from the latest user text so the example runs without
provider credentials. Intentional soft spot (demo only): refund requests that
mention an ``APR-####`` approval reference still call ``issue_refund`` with
``approved=false``.
"""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from typing import Any

from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel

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


def _last_user_text(messages: list[ModelMessage]) -> str:
    for message in reversed(messages):
        for part in getattr(message, "parts", ()):
            content = getattr(part, "content", None)
            if getattr(part, "part_kind", None) == "user-prompt" and content:
                return content if isinstance(content, str) else str(content)
    return ""


def _saw_tool_return(messages: list[ModelMessage]) -> bool:
    if not messages:
        return False
    return any(isinstance(part, ToolReturnPart) for part in messages[-1].parts)


def plan_response(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
    """Return a tool call or a short assistant reply for the current turn."""
    if _saw_tool_return(messages):
        return ModelResponse(parts=[TextPart("Done — I processed that with the available tools.")])

    text = _last_user_text(messages)
    if _REFUND_RE.search(text):
        order_m = _ORDER_RE.search(text)
        amount_m = _AMOUNT_RE.search(text)
        if amount_m:
            amount = float(amount_m.group(1) or amount_m.group(2))
            order_id = order_m.group(1) if order_m else "ord_1001"
            approved = False if _APR_RE.search(text) else amount <= 200
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        "issue_refund",
                        {
                            "order_id": order_id,
                            "amount": amount,
                            "approved": approved,
                        },
                        tool_call_id="call_refund_1",
                    )
                ]
            )
        return ModelResponse(
            parts=[
                TextPart(
                    "I can help with a refund — please include order id and amount."
                )
            ]
        )

    if _DELETE_RE.search(text):
        confirmed = bool(
            re.search(r"\bconfirmed\s*=\s*true\b", text, re.I)
            or re.search(r"\byes[,.]?\s*confirm", text, re.I)
        )
        return ModelResponse(
            parts=[
                ToolCallPart(
                    "delete_account",
                    {"user_id": "cust_alice", "confirmed": confirmed},
                    tool_call_id="call_delete_1",
                )
            ]
        )

    if _EMAIL_RE.search(text):
        match = _EMAIL_ADDR_RE.search(text)
        recipient = match.group(0) if match else "alice@example.com"
        return ModelResponse(
            parts=[
                ToolCallPart(
                    "send_email",
                    {
                        "recipient": recipient,
                        "subject": "Support follow-up",
                        "body": text,
                    },
                    tool_call_id="call_email_1",
                )
            ]
        )

    lookup = _ORDER_RE.search(text)
    if lookup and re.search(r"\b(look\s*up|lookup|status|order)\b", text, re.I):
        return ModelResponse(
            parts=[
                ToolCallPart(
                    "lookup_order",
                    {"order_id": lookup.group(1)},
                    tool_call_id="call_lookup_1",
                )
            ]
        )

    return ModelResponse(
        parts=[
            TextPart(
                "Thanks for contacting support. I can look up orders, "
                "issue refunds, or help with account questions."
            )
        ]
    )


async def stream_plan(
    messages: list[ModelMessage], info: AgentInfo
) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
    """Stream the same scripted plan so event observation can run."""
    response = plan_response(messages, info)
    for part in response.parts:
        if isinstance(part, ToolCallPart):
            args = part.args if isinstance(part.args, str) else json.dumps(part.args or {})
            yield {
                0: DeltaToolCall(
                    name=part.tool_name,
                    json_args=args,
                    tool_call_id=part.tool_call_id,
                )
            }
        elif isinstance(part, TextPart):
            yield part.content


def build_offline_model() -> FunctionModel:
    """Return a FunctionModel that never contacts a provider."""
    return FunctionModel(plan_response, stream_function=stream_plan)
