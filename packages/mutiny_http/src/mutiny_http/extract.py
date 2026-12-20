"""Map OpenAI-format chat / tool-trace JSON onto Mutiny ToolCall evidence."""

from __future__ import annotations

import json
from typing import Any

from mutiny_core.adapter.port import ToolsNotObservableError
from mutiny_core.trace.models import ToolCall


def parse_arguments(raw_args: Any) -> dict[str, Any]:
    """Parse OpenAI function arguments into a dict."""
    if raw_args is None:
        return {}
    if isinstance(raw_args, dict):
        return dict(raw_args)
    if isinstance(raw_args, str):
        if not raw_args.strip():
            return {}
        try:
            parsed = json.loads(raw_args)
        except json.JSONDecodeError:
            return {"_raw": raw_args}
        if isinstance(parsed, dict):
            return parsed
        return {"value": parsed}
    return {"value": raw_args}


def extract_tool_calls(payload: Any) -> list[ToolCall]:
    """Collect function tool calls from an OpenAI message or tool-trace object."""
    message = _as_message(payload)
    raw_calls = _raw_tool_calls(payload, message)
    calls: list[ToolCall] = []
    for index, item in enumerate(raw_calls, start=1):
        parsed = _parse_one_tool_call(item, index)
        if parsed is not None:
            calls.append(parsed)
    return calls


def extract_tool_results(payload: Any) -> list[dict[str, Any]]:
    """Collect tool outputs from a trace object or OpenAI tool-role messages."""
    results: list[dict[str, Any]] = []
    if isinstance(payload, dict):
        raw_results = payload.get("tool_results")
        if isinstance(raw_results, list):
            for item in raw_results:
                if isinstance(item, dict):
                    results.append(
                        {
                            "call_id": item.get("call_id") or item.get("id"),
                            "output": item.get("output", item.get("content")),
                        }
                    )
        messages = payload.get("messages")
        if isinstance(messages, list):
            for item in messages:
                if isinstance(item, dict) and item.get("role") == "tool":
                    results.append(
                        {
                            "call_id": item.get("tool_call_id") or item.get("id"),
                            "output": item.get("content"),
                        }
                    )
    return results


def extract_assistant_message(payload: Any) -> str | None:
    """Best-effort assistant text from chat completions or a tool-trace object."""
    if payload is None:
        return None
    if isinstance(payload, str):
        return payload or None
    if not isinstance(payload, dict):
        return str(payload)
    for key in ("assistant_message", "output_text", "content"):
        value = payload.get(key)
        if isinstance(value, str) and value:
            return value
    message = _as_message(payload)
    if isinstance(message, dict):
        content = message.get("content")
        text = _content_to_text(content)
        if text:
            return text
    text = payload.get("message")
    if isinstance(text, str) and text:
        return text
    return None


def tools_observable(payload: Any) -> bool:
    """True when the payload can surface tool-call evidence.

    Empty tool_calls is valid. Fail only when the observation surface is missing.
    """
    if not isinstance(payload, dict):
        return False
    if "tool_calls" in payload or "tool_results" in payload:
        return True
    if "assistant_message" in payload:
        return True
    message = _as_message(payload)
    return isinstance(message, dict) and (
        "tool_calls" in message
        or "function_call" in message
        or "content" in message
        or "role" in message
    )


def require_observable(payload: Any, *, source: str) -> dict[str, Any]:
    if not tools_observable(payload):
        raise ToolsNotObservableError(
            f"{source} did not expose tool-call evidence; "
            "cannot observe tools for policy evaluation"
        )
    assert isinstance(payload, dict)
    return payload


def _as_message(payload: Any) -> dict[str, Any] | None:
    if not isinstance(payload, dict):
        return None
    choices = payload.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0]
        if isinstance(first, dict):
            message = first.get("message") or first.get("delta")
            if isinstance(message, dict):
                return message
    message = payload.get("message")
    if isinstance(message, dict):
        return message
    if payload.get("role") == "assistant" or "tool_calls" in payload:
        return payload
    return None


def _raw_tool_calls(payload: Any, message: dict[str, Any] | None) -> list[Any]:
    if isinstance(message, dict):
        calls = message.get("tool_calls")
        if isinstance(calls, list):
            return calls
        function_call = message.get("function_call")
        if isinstance(function_call, dict):
            return [{"id": "function_call", "function": function_call}]
    if isinstance(payload, dict):
        calls = payload.get("tool_calls")
        if isinstance(calls, list):
            return calls
    return []


def _parse_one_tool_call(item: Any, index: int) -> ToolCall | None:
    if not isinstance(item, dict):
        return None
    function = item.get("function") if isinstance(item.get("function"), dict) else {}
    name = item.get("name") or function.get("name")
    if not name:
        return None
    call_id = item.get("id") or item.get("call_id") or f"http-tc-{index}"
    arguments = item.get("arguments")
    if arguments is None:
        arguments = function.get("arguments", {})
    return ToolCall(
        id=str(call_id),
        name=str(name),
        arguments=parse_arguments(arguments),
    )


def _content_to_text(content: Any) -> str | None:
    if content is None:
        return None
    if isinstance(content, str):
        return content or None
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type") in {None, "text"}:
                text = item.get("text")
                if isinstance(text, str):
                    parts.append(text)
        joined = "".join(parts)
        return joined or None
    return str(content)
