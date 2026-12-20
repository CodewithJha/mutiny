"""Map Anthropic content blocks → Mutiny ToolCall / messages.

Works on dicts and SDK-shaped objects. Does not import the anthropic package.
"""

from __future__ import annotations

import json
from typing import Any

from mutiny_core.adapter.port import ToolsNotObservableError
from mutiny_core.trace.models import AdapterTurnResult, ToolCall


def extract_turn(payload: Any) -> AdapterTurnResult:
    """Extract tool evidence and final assistant text from one agent turn."""
    messages = messages_from_payload(payload)
    tool_calls: list[ToolCall] = []
    tool_results: list[dict[str, Any]] = []
    assistant_message: str | None = None

    for message in messages:
        role = _get(message, "role")
        blocks = content_blocks(message)
        if role == "assistant" or (role is None and _looks_like_assistant(blocks)):
            texts: list[str] = []
            for block in blocks:
                block_type = _get(block, "type")
                if block_type == "text":
                    text = _get(block, "text")
                    if text:
                        texts.append(str(text))
                elif block_type == "tool_use":
                    tool_calls.append(_tool_call_from_block(block, len(tool_calls)))
            if texts:
                assistant_message = "\n".join(texts)
        for block in blocks:
            if _get(block, "type") == "tool_result":
                tool_results.append(
                    {
                        "call_id": _get(block, "tool_use_id") or _get(block, "id"),
                        "output": normalize_output(_get(block, "content")),
                    }
                )

    return AdapterTurnResult(
        assistant_message=assistant_message,
        tool_calls=tool_calls,
        tool_results=tool_results,
        raw={"message_count": len(messages)},
    )


def messages_from_payload(payload: Any) -> list[Any]:
    """Normalize a callable-agent return value into Anthropic-shaped messages."""
    if payload is None:
        raise ToolsNotObservableError(
            "Anthropic agent returned no content blocks to observe"
        )
    if isinstance(payload, (str, bytes)):
        raise ToolsNotObservableError(
            "Anthropic agent returned text without observable content blocks"
        )
    if isinstance(payload, list):
        if not payload:
            raise ToolsNotObservableError(
                "Anthropic agent returned an empty message list"
            )
        return list(payload)
    messages = _get(payload, "messages")
    if messages is not None:
        return messages_from_payload(list(messages))
    if _get(payload, "content") is not None or _get(payload, "role") is not None:
        return [payload]
    raise ToolsNotObservableError(
        "Anthropic agent result does not expose content blocks; "
        "cannot observe tool calls for policy evidence"
    )


def content_blocks(message: Any) -> list[Any]:
    content = _get(message, "content")
    if content is None:
        return []
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    if isinstance(content, list):
        return list(content)
    return [content]


def serialize_content(content: Any) -> Any:
    """Convert SDK content blocks into plain dicts for later requests."""
    if isinstance(content, str) or content is None:
        return content
    if isinstance(content, list):
        return [serialize_block(block) for block in content]
    return serialize_block(content)


def serialize_block(block: Any) -> Any:
    if isinstance(block, dict):
        return dict(block)
    if hasattr(block, "model_dump"):
        try:
            return block.model_dump()
        except Exception:  # noqa: BLE001
            pass
    dumped: dict[str, Any] = {}
    for key in (
        "type",
        "text",
        "id",
        "name",
        "input",
        "tool_use_id",
        "content",
        "is_error",
    ):
        if hasattr(block, key):
            dumped[key] = getattr(block, key)
    return dumped or str(block)


def parse_tool_input(raw: Any) -> dict[str, Any]:
    if raw is None:
        return {}
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, str):
        if not raw.strip():
            return {}
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return {"_raw": raw}
        if isinstance(parsed, dict):
            return parsed
        return {"value": parsed}
    return {"value": raw}


def normalize_output(output: Any) -> Any:
    if isinstance(output, list):
        texts = [
            str(_get(item, "text"))
            for item in output
            if _get(item, "type") == "text" and _get(item, "text") is not None
        ]
        if texts and len(texts) == len(output):
            joined = "\n".join(texts)
            return _maybe_json(joined)
        return [normalize_output(item) for item in output]
    if isinstance(output, str):
        return _maybe_json(output)
    if isinstance(output, (dict, int, float, bool)) or output is None:
        return output
    if hasattr(output, "model_dump"):
        try:
            return output.model_dump()
        except Exception:  # noqa: BLE001
            return str(output)
    return str(output)


def _tool_call_from_block(block: Any, index: int) -> ToolCall:
    name = _get(block, "name")
    if not name:
        raise ToolsNotObservableError("Anthropic tool_use block is missing a tool name")
    call_id = _get(block, "id") or f"anthropic-tc-{index + 1}"
    return ToolCall(
        id=str(call_id),
        name=str(name),
        arguments=parse_tool_input(_get(block, "input")),
    )


def _looks_like_assistant(blocks: list[Any]) -> bool:
    return any(_get(block, "type") in {"text", "tool_use"} for block in blocks)


def _maybe_json(value: str) -> Any:
    stripped = value.strip()
    if not stripped or stripped[0] not in "{[":
        return value
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        return value


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)
