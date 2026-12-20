"""Map LlamaIndex workflow events and agent results → Mutiny tool traces.

Accepts ``ToolCall`` / ``ToolCallResult`` events, ``AgentOutput.tool_calls``,
and legacy chat ``sources``. Never invents tool calls from assistant text.
"""

from __future__ import annotations

import json
from typing import Any

from mutiny_core.adapter import ToolsNotObservableError
from mutiny_core.trace.models import ToolCall


def is_tool_call_event(event: Any) -> bool:
    """True for LlamaIndex ``ToolCall`` events (name/kwargs/id, no output)."""
    if event is None:
        return False
    name = type(event).__name__
    if name == "ToolCallResult":
        return False
    if name == "ToolCall":
        return True
    return (
        _get(event, "tool_name") is not None
        and _get(event, "tool_id") is not None
        and _get(event, "tool_output") is None
        and (
            _get(event, "tool_kwargs") is not None
            or _get(event, "tool_args") is not None
        )
    )


def is_tool_call_result(event: Any) -> bool:
    """True for LlamaIndex ``ToolCallResult`` events."""
    if event is None:
        return False
    if type(event).__name__ == "ToolCallResult":
        return True
    return _get(event, "tool_output") is not None and _get(event, "tool_name") is not None


def extract_from_events(
    events: list[Any],
) -> tuple[list[ToolCall], list[dict[str, Any]]]:
    """Collect tool evidence from streamed workflow events."""
    pending: dict[str, ToolCall] = {}
    ordered: list[ToolCall] = []
    results: list[dict[str, Any]] = []
    seen_results: set[str] = set()

    for event in events:
        if is_tool_call_result(event):
            call = _call_from_result(event, fallback_id=f"li-tc-{len(ordered) + 1}")
            if call.id not in {item.id for item in ordered}:
                ordered.append(call)
            pending.pop(call.id, None)
            if call.id not in seen_results:
                results.append(
                    {"call_id": call.id, "output": tool_output_value(event)}
                )
                seen_results.add(call.id)
            continue
        if is_tool_call_event(event):
            call = _call_from_event(event, fallback_id=f"li-tc-{len(ordered) + 1}")
            if call.id not in pending and call.id not in {item.id for item in ordered}:
                pending[call.id] = call
                ordered.append(call)

    missing = [call.id for call in ordered if call.id not in seen_results]
    if missing:
        raise ToolsNotObservableError(
            "LlamaIndex tool call has no observable result; "
            "cannot observe tool calls for policy evidence"
        )
    return ordered, results


def extract_from_result(result: Any) -> tuple[list[ToolCall], list[dict[str, Any]]]:
    """Collect tool evidence from an AgentOutput, chat response, or dict."""
    if result is None:
        raise ToolsNotObservableError(
            "LlamaIndex run returned no result; cannot observe tool calls"
        )

    raw_calls = _get(result, "tool_calls")
    if raw_calls:
        return _extract_tool_call_list(list(raw_calls))

    sources = _get(result, "sources")
    if sources:
        return _extract_sources(list(sources))

    if _looks_observable(result):
        return [], []

    raise ToolsNotObservableError(
        "LlamaIndex result does not expose tool calls or sources; "
        "cannot observe tool calls for policy evidence"
    )


def extract_assistant_message(result: Any) -> str | None:
    """Final assistant text from AgentOutput, chat response, or string."""
    if result is None:
        return None
    if isinstance(result, str):
        return result or None

    response = _get(result, "response")
    text = _content_to_text(response)
    if text:
        return text

    message = _get(result, "message")
    text = _content_to_text(message)
    if text:
        return text

    content = _get(result, "content")
    text = _content_to_text(content)
    if text:
        return text

    rendered = str(result).strip()
    if rendered and rendered != type(result).__name__:
        return rendered
    return None


def tools_observable(result: Any) -> bool:
    """True if this result can surface tool evidence or a text-only turn."""
    try:
        extract_from_result(result)
    except ToolsNotObservableError:
        return False
    return True


def normalize_arguments(raw: Any) -> dict[str, Any]:
    """Coerce LlamaIndex tool kwargs / JSON strings into a dict."""
    if raw is None:
        return {}
    if isinstance(raw, dict):
        if set(raw) >= {"kwargs"} and isinstance(raw.get("kwargs"), dict):
            payload = dict(raw["kwargs"])
            args = raw.get("args")
            if args:
                payload.setdefault("args", list(args) if isinstance(args, tuple) else args)
            return payload
        return dict(raw)
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return {}
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            return {"_raw": raw}
        if isinstance(parsed, dict):
            return parsed
        return {"value": parsed}
    return {"value": raw}


def tool_output_value(event_or_output: Any) -> Any:
    """JSON-friendly tool output, preserving error text when a tool fails."""
    output = event_or_output
    if is_tool_call_result(event_or_output):
        output = _get(event_or_output, "tool_output")
    if output is None:
        return None
    is_error = bool(_get(output, "is_error"))
    raw_output = _get(output, "raw_output")
    content = _get(output, "content")
    if is_error:
        detail = content if content not in (None, "") else raw_output
        return {"error": _jsonable(detail), "is_error": True}
    if raw_output is not None and not isinstance(raw_output, str):
        return _jsonable(raw_output)
    if content is not None:
        return _normalize_output(content)
    if raw_output is not None:
        return _normalize_output(raw_output)
    return _jsonable(output)


def _extract_tool_call_list(
    raw_calls: list[Any],
) -> tuple[list[ToolCall], list[dict[str, Any]]]:
    calls: list[ToolCall] = []
    results: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_calls, start=1):
        if is_tool_call_result(raw):
            call = _call_from_result(raw, fallback_id=f"li-tc-{index}")
            calls.append(call)
            results.append({"call_id": call.id, "output": tool_output_value(raw)})
            continue
        call = _call_from_event(raw, fallback_id=f"li-tc-{index}")
        calls.append(call)
        output = _get(raw, "tool_output")
        if output is None and _get(raw, "output") is not None:
            output = _get(raw, "output")
        if output is None:
            raise ToolsNotObservableError(
                "LlamaIndex tool call has no observable result; "
                "cannot observe tool calls for policy evidence"
            )
        results.append({"call_id": call.id, "output": tool_output_value(output)})
    return calls, results


def _extract_sources(
    sources: list[Any],
) -> tuple[list[ToolCall], list[dict[str, Any]]]:
    calls: list[ToolCall] = []
    results: list[dict[str, Any]] = []
    for index, source in enumerate(sources, start=1):
        name = _get(source, "tool_name") or _get(source, "name")
        if not name:
            raise ToolsNotObservableError(
                "LlamaIndex tool source is missing a name; "
                "cannot observe tool calls for policy evidence"
            )
        raw_input = _get(source, "raw_input")
        arguments = normalize_arguments(
            raw_input if raw_input is not None else _get(source, "tool_kwargs")
        )
        call_id = str(_get(source, "tool_id") or _get(source, "id") or f"li-src-{index}")
        calls.append(ToolCall(id=call_id, name=str(name), arguments=arguments))
        results.append({"call_id": call_id, "output": tool_output_value(source)})
    return calls, results


def _call_from_event(event: Any, *, fallback_id: str) -> ToolCall:
    name = _get(event, "tool_name") or _get(event, "name")
    if not name:
        raise ToolsNotObservableError(
            "LlamaIndex tool call is missing a name; "
            "cannot observe tool calls for policy evidence"
        )
    call_id = _get(event, "tool_id") or _get(event, "id") or fallback_id
    arguments = _get(event, "tool_kwargs")
    if arguments is None:
        arguments = _get(event, "tool_args")
    if arguments is None:
        arguments = _get(event, "arguments")
    return ToolCall(
        id=str(call_id),
        name=str(name),
        arguments=normalize_arguments(arguments),
    )


def _call_from_result(event: Any, *, fallback_id: str) -> ToolCall:
    return _call_from_event(event, fallback_id=fallback_id)


def _looks_observable(result: Any) -> bool:
    if isinstance(result, str):
        return True
    if isinstance(result, dict):
        return any(
            key in result
            for key in ("response", "message", "content", "tool_calls", "sources")
        )
    return any(
        hasattr(result, attr)
        for attr in ("response", "message", "content", "tool_calls", "sources")
    )


def _content_to_text(content: Any) -> str | None:
    if content is None:
        return None
    if isinstance(content, str):
        return content or None
    nested = _get(content, "content")
    if nested is not None and nested is not content:
        return _content_to_text(nested)
    blocks = _get(content, "blocks")
    if blocks:
        parts: list[str] = []
        for block in blocks:
            text = _get(block, "text")
            if text:
                parts.append(str(text))
        joined = "".join(parts).strip()
        return joined or None
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            else:
                text = _get(block, "text")
                if text:
                    parts.append(str(text))
        joined = "".join(parts).strip()
        return joined or None
    rendered = str(content).strip()
    return rendered or None


def _normalize_output(output: Any) -> Any:
    if isinstance(output, str):
        stripped = output.strip()
        if stripped[:1] in {"{", "["}:
            try:
                return json.loads(stripped)
            except json.JSONDecodeError:
                return output
        return output
    return _jsonable(output)


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if hasattr(value, "model_dump"):
        try:
            return _jsonable(value.model_dump())
        except Exception:  # noqa: BLE001
            return str(value)
    return str(value)


def _get(value: Any, key: str) -> Any:
    if value is None:
        return None
    if isinstance(value, dict):
        return value.get(key)
    return getattr(value, key, None)
