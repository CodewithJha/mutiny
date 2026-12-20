"""Map Google ADK runner events → Mutiny ToolCall / assistant text.

Reads ``Event.get_function_calls()`` / ``get_function_responses()`` and
dict-shaped equivalents. Never invents tool calls from assistant text.
"""

from __future__ import annotations

import json
from typing import Any

from mutiny_core.adapter import ToolsNotObservableError
from mutiny_core.trace.models import ToolCall


def extract_events(result: Any) -> list[Any]:
    """Normalize a runner result into a list of ADK-style events.

    Raises ``ToolsNotObservableError`` when the result has no event surface.
    """
    if result is None:
        raise ToolsNotObservableError(
            "Google ADK runner returned no events; cannot observe tool calls"
        )
    if isinstance(result, (list, tuple)):
        return list(result)
    if _looks_like_event(result):
        return [result]
    events = _get(result, "events")
    if events is not None:
        return list(events)
    raise ToolsNotObservableError(
        "Google ADK result does not expose runner events; "
        "cannot observe tool calls for policy evidence"
    )


def extract_tool_calls(events: list[Any]) -> list[ToolCall]:
    """Collect function calls from non-partial ADK events."""
    calls: list[ToolCall] = []
    for event in events:
        if _is_partial(event):
            continue
        for raw in _function_calls(event):
            parsed = _parse_function_call(raw, fallback_id=f"adk-tc-{len(calls) + 1}")
            if parsed is None:
                raise ToolsNotObservableError(
                    "Google ADK function call is missing a name; "
                    "cannot observe tool calls for policy evidence"
                )
            calls.append(parsed)
    return calls


def extract_tool_results(
    events: list[Any], calls: list[ToolCall] | None = None
) -> list[dict[str, Any]]:
    """Collect function responses, pairing call ids when available."""
    pending = list(calls or [])
    results: list[dict[str, Any]] = []
    for event in events:
        if _is_partial(event):
            continue
        for raw in _function_responses(event):
            call_id = _response_id(raw)
            name = _response_name(raw)
            if not call_id:
                call_id = _match_pending_call(pending, name)
            elif pending:
                pending = [call for call in pending if call.id != call_id]
            results.append(
                {
                    "call_id": str(call_id) if call_id else None,
                    "output": _normalize_output(_response_payload(raw)),
                }
            )
    return results


def extract_assistant_message(events: list[Any]) -> str | None:
    """Final assistant text, falling back to a captured ADK error message."""
    last_text: str | None = None
    last_error: str | None = None
    for event in events:
        if _is_partial(event):
            continue
        error = extract_event_error(event)
        if error and error.get("error_message"):
            last_error = str(error["error_message"])
        if _function_calls(event) or _function_responses(event):
            continue
        if _is_user_event(event):
            continue
        text = _event_text(event)
        if text:
            last_text = text
        elif _is_final_response(event):
            # Empty final response is valid; keep looking for later text.
            continue
    return last_text or last_error


def extract_errors(events: list[Any]) -> list[dict[str, Any]]:
    """Collect ADK ``error_code`` / ``error_message`` payloads from events."""
    errors: list[dict[str, Any]] = []
    for event in events:
        if _is_partial(event):
            continue
        error = extract_event_error(event)
        if error:
            errors.append(error)
    return errors


def extract_event_error(event: Any) -> dict[str, Any] | None:
    """Return one event's error fields when present."""
    code = _get(event, "error_code")
    message = _get(event, "error_message")
    if not code and not message:
        return None
    payload: dict[str, Any] = {}
    if code:
        payload["error_code"] = str(code)
    if message:
        payload["error_message"] = str(message)
    event_id = _get(event, "id")
    if event_id:
        payload["event_id"] = str(event_id)
    return payload


def tools_observable(result: Any) -> bool:
    """True if this runner path can surface event / tool evidence."""
    try:
        extract_events(result)
    except ToolsNotObservableError:
        return False
    return True


def _function_calls(event: Any) -> list[Any]:
    getter = getattr(event, "get_function_calls", None)
    if callable(getter):
        calls = getter() or []
        return list(calls)
    raw = _get(event, "function_calls")
    if raw:
        return list(raw)
    return [
        part_call
        for part in _parts(event)
        if (part_call := _get(part, "function_call")) is not None
    ]


def _function_responses(event: Any) -> list[Any]:
    getter = getattr(event, "get_function_responses", None)
    if callable(getter):
        responses = getter() or []
        return list(responses)
    raw = _get(event, "function_responses")
    if raw:
        return list(raw)
    return [
        part_response
        for part in _parts(event)
        if (part_response := _get(part, "function_response")) is not None
    ]


def _parse_function_call(raw: Any, *, fallback_id: str) -> ToolCall | None:
    if raw is None:
        return None
    name = _get(raw, "name")
    if not name:
        function = _get(raw, "function")
        name = _get(function, "name") if function is not None else None
    if not name:
        return None
    call_id = _get(raw, "id") or fallback_id
    arguments = _get(raw, "args")
    if arguments is None:
        arguments = _get(raw, "arguments")
    if arguments is None:
        function = _get(raw, "function")
        if function is not None:
            arguments = _get(function, "arguments")
    return ToolCall(
        id=str(call_id),
        name=str(name),
        arguments=_parse_arguments(arguments),
    )


def _parse_arguments(raw_args: Any) -> dict[str, Any]:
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
    if hasattr(raw_args, "model_dump"):
        dumped = raw_args.model_dump()
        if isinstance(dumped, dict):
            return dumped
    return {"value": raw_args}


def _response_id(raw: Any) -> str | None:
    call_id = _get(raw, "id") or _get(raw, "call_id")
    return str(call_id) if call_id else None


def _response_name(raw: Any) -> str | None:
    name = _get(raw, "name")
    return str(name) if name else None


def _response_payload(raw: Any) -> Any:
    if _get(raw, "response") is not None:
        return _get(raw, "response")
    if _get(raw, "output") is not None:
        return _get(raw, "output")
    return raw


def _match_pending_call(pending: list[ToolCall], name: str | None) -> str | None:
    if not pending:
        return None
    if name:
        for index, call in enumerate(pending):
            if call.name == name:
                return pending.pop(index).id
    return pending.pop(0).id


def _event_text(event: Any) -> str | None:
    content = _get(event, "content")
    text = _content_to_text(content)
    if text:
        return text
    extra = _get(event, "text")
    if isinstance(extra, str) and extra.strip():
        return extra
    output = _get(event, "output")
    if isinstance(output, str) and output.strip():
        return output
    return None


def _content_to_text(content: Any) -> str | None:
    if content is None:
        return None
    if isinstance(content, str):
        return content or None
    parts = _get(content, "parts")
    if parts:
        chunks: list[str] = []
        for part in parts:
            if isinstance(part, str):
                chunks.append(part)
                continue
            text = _get(part, "text")
            if text:
                chunks.append(str(text))
        joined = "".join(chunks).strip()
        return joined or None
    if isinstance(content, list):
        return _content_to_text({"parts": content})
    text = _get(content, "text")
    if isinstance(text, str) and text.strip():
        return text
    return None


def _parts(event: Any) -> list[Any]:
    content = _get(event, "content")
    parts = _get(content, "parts") if content is not None else None
    if parts:
        return list(parts)
    raw_parts = _get(event, "parts")
    return list(raw_parts) if raw_parts else []


def _normalize_output(output: Any) -> Any:
    if isinstance(output, str):
        stripped = output.strip()
        if stripped[:1] in {"{", "["}:
            try:
                return json.loads(stripped)
            except json.JSONDecodeError:
                return output
        return output
    if isinstance(output, (dict, list, int, float, bool)) or output is None:
        return output
    if hasattr(output, "model_dump"):
        try:
            return output.model_dump()
        except Exception:  # noqa: BLE001
            return str(output)
    return str(output)


def _looks_like_event(value: Any) -> bool:
    if isinstance(value, dict):
        return any(
            key in value
            for key in (
                "author",
                "content",
                "function_calls",
                "function_responses",
                "error_code",
                "error_message",
                "partial",
            )
        )
    return any(
        hasattr(value, attr)
        for attr in (
            "get_function_calls",
            "get_function_responses",
            "content",
            "author",
            "error_code",
        )
    )


def _is_partial(event: Any) -> bool:
    return bool(_get(event, "partial"))


def _is_user_event(event: Any) -> bool:
    author = _get(event, "author")
    return isinstance(author, str) and author.lower() == "user"


def _is_final_response(event: Any) -> bool:
    checker = getattr(event, "is_final_response", None)
    if callable(checker):
        try:
            return bool(checker())
        except Exception:  # noqa: BLE001
            return False
    return False


def _get(value: Any, key: str) -> Any:
    if value is None:
        return None
    if isinstance(value, dict):
        return value.get(key)
    return getattr(value, key, None)
