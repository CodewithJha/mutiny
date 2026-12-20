"""Normalize MCP tool listings, call results, and dispatcher payloads."""

from __future__ import annotations

import json
from typing import Any

from mutiny_core.adapter.port import ToolsNotObservableError
from mutiny_core.trace.models import ToolCall


def parse_arguments(raw_args: Any) -> dict[str, Any]:
    """Parse MCP tool arguments into a dict."""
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


def normalize_tools(payload: Any) -> list[dict[str, Any]]:
    """Turn a list_tools() payload into Mutiny-friendly tool descriptors."""
    if payload is None:
        raise ToolsNotObservableError(
            "MCP list_tools returned no payload; cannot observe the tool surface"
        )
    tools = payload
    if isinstance(payload, dict):
        if "tools" in payload:
            tools = payload["tools"]
        elif "name" in payload:
            tools = [payload]
        else:
            raise ToolsNotObservableError(
                "MCP list_tools payload is missing a tools list"
            )
    elif not isinstance(payload, (list, tuple)):
        nested = _get(payload, "tools")
        if nested is None:
            raise ToolsNotObservableError(
                "MCP list_tools result does not expose tools; "
                "cannot observe the tool surface"
            )
        tools = nested
    if not isinstance(tools, (list, tuple)):
        raise ToolsNotObservableError(
            "MCP list_tools tools value must be a sequence"
        )
    normalized: list[dict[str, Any]] = []
    for item in tools:
        name = _tool_name(item)
        if not name:
            raise ToolsNotObservableError(
                "MCP tool listing contains an unnamed tool; "
                "cannot observe tool calls for policy evidence"
            )
        normalized.append(
            {
                "name": name,
                "description": _get(item, "description"),
                "input_schema": _tool_schema(item),
            }
        )
    return normalized


def normalize_call_result(payload: Any) -> dict[str, Any]:
    """Normalize a call_tool() result into output / error fields."""
    if payload is None:
        return {"output": None, "error": None, "is_error": False, "raw": None}

    is_error = bool(
        _get(payload, "is_error", False) or _get(payload, "isError", False)
    )
    structured = _get(payload, "structured_content")
    if structured is None:
        structured = _get(payload, "structuredContent")
    content = _get(payload, "content")
    error = _get(payload, "error")

    if structured is not None:
        output: Any = structured
    elif content is not None:
        output = _content_output(content)
    elif isinstance(payload, dict) and "output" in payload:
        output = payload["output"]
        if error is None:
            error = payload.get("error")
        is_error = is_error or bool(payload.get("is_error") or payload.get("isError"))
    elif isinstance(payload, (str, int, float, bool, list)):
        output = payload
    elif isinstance(payload, dict):
        output = dict(payload)
    else:
        output = _object_output(payload)

    if is_error and error is None:
        error = output if isinstance(output, str) else _stringify(output)
    return {
        "output": output,
        "error": error,
        "is_error": is_error or error is not None,
        "raw": payload if not isinstance(payload, (str, int, float, bool)) else None,
    }


def extract_agent_turn(payload: Any) -> tuple[str | None, list[ToolCall], list[dict[str, Any]]]:
    """Read an optional agent return value for assistant text and traces.

    Intercepted ``call_tool`` records remain the primary evidence. Explicit
    named tool traces on the agent payload are accepted when present.
    """
    if payload is None:
        return None, [], []
    if isinstance(payload, str):
        return payload, [], []
    if isinstance(payload, (int, float, bool)):
        return str(payload), [], []

    assistant = _assistant_from_payload(payload)
    raw_calls = _raw_tool_calls(payload)
    calls: list[ToolCall] = []
    for index, item in enumerate(raw_calls, start=1):
        parsed = _parse_tool_call(item, fallback_id=f"mcp-agent-{index}")
        if parsed is None:
            raise ToolsNotObservableError(
                "MCP agent tool call is missing a name; "
                "cannot observe tool calls for policy evidence"
            )
        calls.append(parsed)
    results = _raw_tool_results(payload)
    if raw_calls and not calls:
        raise ToolsNotObservableError(
            "MCP agent reported tool calls that could not be observed"
        )
    return assistant, calls, results


def parse_dispatcher_message(user_message: str) -> list[dict[str, Any]] | None:
    """Parse a direct tool-server user message into call specs.

    Accepts a JSON object ``{"name"|"tool", "arguments"}`` or a list of
    those objects. Returns ``None`` when the message is not a tool request.
    """
    text = (user_message or "").strip()
    if not text:
        return None
    if text[0] not in "{[":
        return None
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return None
    if isinstance(parsed, dict):
        spec = _call_spec(parsed)
        return [spec] if spec is not None else None
    if isinstance(parsed, list):
        specs: list[dict[str, Any]] = []
        for item in parsed:
            if not isinstance(item, dict):
                return None
            spec = _call_spec(item)
            if spec is None:
                return None
            specs.append(spec)
        return specs
    return None


def _call_spec(payload: dict[str, Any]) -> dict[str, Any] | None:
    name = payload.get("name") or payload.get("tool") or payload.get("tool_name")
    if not name:
        function = payload.get("function")
        if isinstance(function, dict):
            name = function.get("name")
            arguments = function.get("arguments", payload.get("arguments"))
            if name:
                return {"name": str(name), "arguments": parse_arguments(arguments)}
        return None
    arguments = payload.get("arguments", payload.get("args", payload.get("input")))
    return {"name": str(name), "arguments": parse_arguments(arguments)}


def _parse_tool_call(item: Any, *, fallback_id: str) -> ToolCall | None:
    if item is None:
        return None
    name = _get(item, "name")
    function = _get(item, "function")
    if not name and function is not None:
        name = _get(function, "name")
        arguments = parse_arguments(_get(function, "arguments"))
    else:
        arguments = parse_arguments(
            _get(item, "arguments", _get(item, "args", _get(item, "input")))
        )
    if not name:
        return None
    call_id = _get(item, "id") or _get(item, "call_id") or fallback_id
    return ToolCall(id=str(call_id), name=str(name), arguments=arguments)


def _raw_tool_calls(payload: Any) -> list[Any]:
    raw = _get(payload, "tool_calls")
    if raw is None:
        raw = _get(payload, "tools_called")
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        return list(raw)
    raise ToolsNotObservableError(
        "MCP agent tool_calls must be a list; cannot observe tool calls"
    )


def _raw_tool_results(payload: Any) -> list[dict[str, Any]]:
    raw = _get(payload, "tool_results")
    if not isinstance(raw, (list, tuple)):
        return []
    results: list[dict[str, Any]] = []
    for item in raw:
        if isinstance(item, dict):
            results.append(dict(item))
        else:
            results.append({"output": item})
    return results


def _assistant_from_payload(payload: Any) -> str | None:
    for key in ("assistant_message", "final_response", "content", "output", "text"):
        value = _get(payload, key)
        if isinstance(value, str):
            return value
    message = _get(payload, "message")
    if isinstance(message, str):
        return message
    if message is not None:
        content = _get(message, "content")
        if isinstance(content, str):
            return content
    return None


def _tool_name(item: Any) -> str | None:
    name = _get(item, "name")
    if name:
        return str(name)
    return None


def _tool_schema(item: Any) -> Any:
    for key in ("input_schema", "inputSchema", "parameters", "schema"):
        value = _get(item, key)
        if value is not None:
            return value
    return None


def _content_output(content: Any) -> Any:
    if isinstance(content, str):
        return content
    if not isinstance(content, (list, tuple)):
        text = _get(content, "text")
        return text if text is not None else content
    texts: list[str] = []
    others: list[Any] = []
    for block in content:
        text = _get(block, "text")
        if isinstance(text, str):
            texts.append(text)
        else:
            others.append(block if isinstance(block, (str, dict)) else _object_output(block))
    if texts and not others:
        joined = "\n".join(texts)
        parsed = _maybe_json(joined)
        return parsed if parsed is not None else joined
    if texts:
        return {"text": "\n".join(texts), "content": others}
    return others


def _object_output(payload: Any) -> Any:
    if hasattr(payload, "model_dump"):
        try:
            return payload.model_dump()
        except Exception:  # noqa: BLE001
            pass
    data = getattr(payload, "__dict__", None)
    if isinstance(data, dict) and data:
        return {key: value for key, value in data.items() if not key.startswith("_")}
    return str(payload)


def _maybe_json(text: str) -> Any:
    stripped = text.strip()
    if not stripped or stripped[0] not in "{[":
        return None
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        return None


def _stringify(value: Any) -> str:
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value)
    except TypeError:
        return str(value)


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)
