"""Map Strands agent messages → Mutiny ToolCall / tool result / assistant text.

Reads Strands ``toolUse`` / ``toolResult`` content blocks from message dicts or
attribute-shaped objects. Never invents tool calls from assistant text.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from mutiny_core.adapter import ToolsNotObservableError
from mutiny_core.trace.models import ToolCall


@dataclass
class ExtractedTurn:
    """Evidence pulled out of one Strands turn's messages."""

    assistant_message: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_results: list[dict[str, Any]] = field(default_factory=list)


def extract_turn(messages: list[Any]) -> ExtractedTurn:
    """Collect tool calls, tool results, and final assistant text."""
    turn = ExtractedTurn()
    for message in messages:
        role = _get(message, "role")
        text_parts: list[str] = []
        for block in _content_blocks(message):
            tool_use = _get(block, "toolUse")
            if tool_use is not None:
                turn.tool_calls.append(
                    _parse_tool_use(
                        tool_use,
                        fallback_id=f"strands-tc-{len(turn.tool_calls) + 1}",
                    )
                )
                continue
            tool_result = _get(block, "toolResult")
            if tool_result is not None:
                turn.tool_results.append(_parse_tool_result(tool_result))
                continue
            if isinstance(block, str):
                text_parts.append(block)
                continue
            text = _get(block, "text")
            if text is not None:
                text_parts.append(str(text))
        if text_parts and (role in (None, "assistant")):
            turn.assistant_message = "\n".join(
                part for part in text_parts if part
            ) or turn.assistant_message
    return turn


def normalize_arguments(raw: Any) -> dict[str, Any]:
    """Coerce Strands tool input into a JSON-object dict."""
    if raw is None:
        return {}
    if isinstance(raw, Mapping):
        return dict(raw)
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return {}
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ToolsNotObservableError(
                "Strands tool input is not valid JSON; cannot observe arguments"
            ) from exc
        if isinstance(parsed, dict):
            return parsed
        raise ToolsNotObservableError(
            "Strands tool input must be a JSON object; "
            "cannot observe arguments for policy evidence"
        )
    dumped = _model_dump(raw)
    if dumped is not None:
        return dumped
    raise ToolsNotObservableError(
        "Strands tool input is not a JSON object; cannot observe arguments"
    )


def normalize_tool_result_content(content: Any) -> Any:
    """Flatten Strands ``toolResult.content`` blocks into JSON-friendly data."""
    if content is None:
        return None
    if isinstance(content, (str, int, float, bool)):
        return content
    if isinstance(content, Mapping):
        return _normalize_result_block(content)
    if isinstance(content, (list, tuple)):
        blocks = [_normalize_result_block(block) for block in content]
        if not blocks:
            return None
        if len(blocks) == 1:
            return blocks[0]
        return blocks
    return _jsonable(content)


def _parse_tool_use(raw: Any, *, fallback_id: str) -> ToolCall:
    name = _get(raw, "name") or _get(raw, "tool_name")
    if not name:
        raise ToolsNotObservableError(
            "Strands toolUse block is missing a name; "
            "cannot observe tool calls for policy evidence"
        )
    call_id = (
        _get(raw, "toolUseId")
        or _get(raw, "tool_use_id")
        or _get(raw, "id")
        or fallback_id
    )
    arguments = _get(raw, "input")
    if arguments is None:
        arguments = _get(raw, "arguments")
    return ToolCall(
        id=str(call_id),
        name=str(name),
        arguments=normalize_arguments(arguments),
    )


def _parse_tool_result(raw: Any) -> dict[str, Any]:
    call_id = (
        _get(raw, "toolUseId")
        or _get(raw, "tool_use_id")
        or _get(raw, "id")
    )
    status = _get(raw, "status")
    output = normalize_tool_result_content(_get(raw, "content"))
    if status is not None and str(status) != "success":
        output = {"status": str(status), "content": output}
    return {
        "call_id": str(call_id) if call_id is not None else None,
        "output": output,
    }


def _content_blocks(message: Any) -> list[Any]:
    content = _get(message, "content")
    if content is None:
        return []
    if isinstance(content, (str, bytes)):
        return [content if isinstance(content, str) else content.decode("utf-8", "replace")]
    if isinstance(content, (list, tuple)):
        return list(content)
    if _model_dump(content) is not None:
        return [content]
    return [content]


def _normalize_result_block(block: Any) -> Any:
    if block is None:
        return None
    if isinstance(block, (str, int, float, bool)):
        return block
    if isinstance(block, Mapping):
        if "json" in block:
            return _jsonable(block["json"])
        if "text" in block:
            return str(block["text"])
        return _jsonable(dict(block))
    payload = _get(block, "json")
    if payload is not None:
        return _jsonable(payload)
    text = _get(block, "text")
    if text is not None:
        return str(text)
    dumped = _model_dump(block)
    if dumped is not None:
        return _jsonable(dumped)
    return str(block)


def _model_dump(value: Any) -> dict[str, Any] | None:
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        data = dump()
        if isinstance(data, Mapping):
            return dict(data)
    return None


def _jsonable(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    try:
        json.dumps(value)
    except (TypeError, ValueError):
        return str(value)
    return value


def _get(obj: Any, key: str) -> Any:
    if obj is None:
        return None
    if isinstance(obj, Mapping):
        return obj.get(key)
    return getattr(obj, key, None)
