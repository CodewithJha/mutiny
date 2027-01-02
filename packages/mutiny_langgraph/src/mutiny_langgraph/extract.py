"""Map LangGraph / LangChain message states → Mutiny ToolCall / messages.

Accepts ``AIMessage`` / ``ToolMessage`` objects and dict-shaped messages.
Never invents tool calls from assistant text.
"""

from __future__ import annotations

import json
from typing import Any

from mutiny_core.adapter import ToolsNotObservableError
from mutiny_core.trace.models import ToolCall

_AI_KINDS = {"ai", "assistant", "aimessage", "aimessagechunk"}
_TOOL_KINDS = {"tool", "toolmessage"}


def extract_messages(result: Any) -> list[Any]:
    """Return the message list from a graph invoke result.

    Raises ``ToolsNotObservableError`` when the result has no message surface.
    """
    if result is None:
        raise ToolsNotObservableError(
            "LangGraph invoke returned no result; cannot observe tool calls"
        )
    if isinstance(result, dict):
        if "messages" in result:
            messages = result["messages"]
            if messages is None:
                raise ToolsNotObservableError(
                    "LangGraph state 'messages' is missing; cannot observe tool calls"
                )
            return list(messages)
        if _looks_like_message(result):
            return [result]
        raise ToolsNotObservableError(
            "LangGraph result does not expose messages; "
            "cannot observe tool calls for policy evidence"
        )
    if isinstance(result, (list, tuple)):
        return list(result)
    messages = getattr(result, "messages", None)
    if messages is not None:
        return list(messages)
    if _looks_like_message(result):
        return [result]
    raise ToolsNotObservableError(
        "LangGraph result does not expose messages; "
        "cannot observe tool calls for policy evidence"
    )


def new_turn_messages(
    messages: list[Any], previous: int | list[Any]
) -> list[Any]:
    """Slice messages produced by the current step.

    ``previous`` may be the sent history list (preferred, handles sliding-window
    compaction and fails closed on wholesale replacement) or a message count.
    """
    if isinstance(previous, int):
        if previous <= 0:
            return list(messages)
        if len(messages) >= previous:
            return list(messages[previous:])
        raise ToolsNotObservableError(
            "LangGraph shortened message history without turn-boundary context; "
            "cannot observe current-turn tool calls reliably"
        )

    history = list(previous)
    if not history:
        return list(messages)

    prior = history[:-1]
    user_msg = history[-1]
    if not prior:
        if messages and _same_message(messages[0], user_msg):
            return list(messages[1:])
        return list(messages)

    # Fast path: full history echoed unchanged at the front.
    if len(messages) >= len(history) and all(
        _same_message(messages[i], history[i]) for i in range(len(history))
    ):
        return list(messages[len(history) :])

    if not messages:
        return []

    # Compaction / sliding-window path: match the longest leading prefix of
    # ``messages`` that aligns in order with ``history``.
    best_prefix = _longest_history_prefix(messages, history)
    if best_prefix > 0:
        return list(messages[best_prefix:])

    # Summarisation path: a synthetic summary message (without tool calls) at
    # index 0 followed by a kept suffix of ``history`` reaching ``user_msg``.
    if not _raw_tool_calls(messages[0]) and len(messages) > 1:
        after_summary = _prefix_reaching_history_end(messages[1:], history)
        if after_summary > 0:
            return list(messages[1 + after_summary :])

    raise ToolsNotObservableError(
        "LangGraph replaced or compacted message history without an observable "
        "turn boundary; refusing to attribute prior messages to current turn"
    )


def _longest_history_prefix(messages: list[Any], history: list[Any]) -> int:
    best = 0
    for start in range(len(history)):
        if not _same_message(messages[0], history[start]):
            continue
        m_idx = 1
        h_idx = start + 1
        while m_idx < len(messages) and h_idx < len(history):
            if _same_message(messages[m_idx], history[h_idx]):
                m_idx += 1
                h_idx += 1
            else:
                h_idx += 1
        if m_idx > best:
            best = m_idx
    return best


def _prefix_reaching_history_end(messages: list[Any], history: list[Any]) -> int:
    best = 0
    for start in range(len(history)):
        if not _same_message(messages[0], history[start]):
            continue
        m_idx = 0
        h_idx = start
        reached_end = False
        while m_idx < len(messages) and h_idx < len(history):
            if _same_message(messages[m_idx], history[h_idx]):
                if h_idx == len(history) - 1:
                    reached_end = True
                    m_idx += 1
                    break
                m_idx += 1
                h_idx += 1
            else:
                h_idx += 1
        if reached_end and m_idx > best:
            best = m_idx
    return best


def _canonical_role(message: Any) -> str:
    kind = _kind(message)
    if kind in {"human", "user", "humanmessage"}:
        return "user"
    if kind in _AI_KINDS:
        return "ai"
    if kind in _TOOL_KINDS:
        return "tool"
    if kind in {"system", "systemmessage"}:
        return "system"
    return kind


def _same_message(left: Any, right: Any) -> bool:
    if left is right:
        return True
    left_id = _get(left, "id")
    right_id = _get(right, "id")
    if left_id and right_id:
        return str(left_id) == str(right_id)
    if _canonical_role(left) != _canonical_role(right):
        return False
    if (_message_text(left) or "") != (_message_text(right) or ""):
        return False
    left_tc_id = _get(left, "tool_call_id")
    right_tc_id = _get(right, "tool_call_id")
    if (str(left_tc_id) if left_tc_id else None) != (
        str(right_tc_id) if right_tc_id else None
    ):
        return False
    left_calls = [
        (tc.id, tc.name, tc.arguments)
        for tc in (
            _parse_tool_call(raw, fallback_id=f"idx-{i}")
            for i, raw in enumerate(_raw_tool_calls(left))
        )
        if tc is not None
    ]
    right_calls = [
        (tc.id, tc.name, tc.arguments)
        for tc in (
            _parse_tool_call(raw, fallback_id=f"idx-{i}")
            for i, raw in enumerate(_raw_tool_calls(right))
        )
        if tc is not None
    ]
    return left_calls == right_calls


def extract_tool_calls(messages: list[Any]) -> list[ToolCall]:
    """Collect tool calls from AI messages in ``messages``."""
    calls: list[ToolCall] = []
    for message in messages:
        if not _is_ai_message(message):
            continue
        for raw in _raw_tool_calls(message):
            parsed = _parse_tool_call(raw, fallback_id=f"lg-tc-{len(calls) + 1}")
            if parsed is None:
                raise ToolsNotObservableError(
                    "LangGraph tool call is missing a name; "
                    "cannot observe tool calls for policy evidence"
                )
            calls.append(parsed)
    return calls


def extract_tool_results(messages: list[Any]) -> list[dict[str, Any]]:
    """Collect ToolMessage outputs paired with call ids when available."""
    results: list[dict[str, Any]] = []
    for message in messages:
        if not _is_tool_message(message):
            continue
        call_id = _get(message, "tool_call_id") or _get(message, "id")
        results.append(
            {
                "call_id": str(call_id) if call_id else None,
                "output": _normalize_output(_get(message, "content")),
            }
        )
    return results


def extract_assistant_message(messages: list[Any]) -> str | None:
    """Final assistant text from the last AI message that has content."""
    for message in reversed(messages):
        if not _is_ai_message(message):
            continue
        text = _message_text(message)
        if text:
            return text
    return None


def tools_observable(result: Any) -> bool:
    """True if this invoke path can surface message / tool evidence."""
    try:
        extract_messages(result)
    except ToolsNotObservableError:
        return False
    return True


def _looks_like_message(value: Any) -> bool:
    if isinstance(value, dict):
        return any(key in value for key in ("type", "role", "content", "tool_calls"))
    return hasattr(value, "content") or hasattr(value, "tool_calls") or hasattr(
        value, "type"
    )


def _kind(message: Any) -> str:
    raw = _get(message, "type") or _get(message, "role") or type(message).__name__
    return str(raw).replace("_", "").lower()


def _is_ai_message(message: Any) -> bool:
    kind = _kind(message)
    if kind in _AI_KINDS:
        return True
    return type(message).__name__.lower() in {"aimessage", "aimessagechunk"}


def _is_tool_message(message: Any) -> bool:
    kind = _kind(message)
    if kind in _TOOL_KINDS:
        return True
    return type(message).__name__.lower() == "toolmessage"


def _raw_tool_calls(message: Any) -> list[Any]:
    calls = _get(message, "tool_calls")
    if calls:
        return list(calls)
    extra = _get(message, "additional_kwargs") or {}
    if isinstance(extra, dict) and extra.get("tool_calls"):
        return list(extra["tool_calls"])
    if isinstance(message, dict) and message.get("invalid_tool_calls"):
        return []
    return []


def _parse_tool_call(raw: Any, *, fallback_id: str) -> ToolCall | None:
    if raw is None:
        return None
    if isinstance(raw, dict):
        function = raw.get("function") if isinstance(raw.get("function"), dict) else {}
        name = raw.get("name") or function.get("name")
        call_id = raw.get("id") or fallback_id
        arguments = raw.get("args")
        if arguments is None:
            arguments = raw.get("arguments")
        if arguments is None:
            arguments = function.get("arguments")
    else:
        function = getattr(raw, "function", None)
        name = getattr(raw, "name", None) or getattr(function, "name", None)
        call_id = getattr(raw, "id", None) or fallback_id
        arguments = getattr(raw, "args", None)
        if arguments is None:
            arguments = getattr(raw, "arguments", None)
        if arguments is None and function is not None:
            arguments = getattr(function, "arguments", None)
    if not name:
        return None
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
    return {"value": raw_args}


def _message_text(message: Any) -> str | None:
    content = _get(message, "content")
    text = _content_to_text(content)
    if text:
        return text
    extra_text = _get(message, "text")
    if isinstance(extra_text, str) and extra_text.strip():
        return extra_text
    return None


def _content_to_text(content: Any) -> str | None:
    if content is None:
        return None
    if isinstance(content, str):
        return content or None
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                if block.get("type") in {None, "text"} and block.get("text"):
                    parts.append(str(block["text"]))
            else:
                text = getattr(block, "text", None)
                if text:
                    parts.append(str(text))
        joined = "".join(parts).strip()
        return joined or None
    return str(content)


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


def _get(message: Any, key: str) -> Any:
    if isinstance(message, dict):
        return message.get(key)
    return getattr(message, key, None)
