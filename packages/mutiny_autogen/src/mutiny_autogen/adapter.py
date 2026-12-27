"""Observe local Microsoft AutoGen / AG2 agent tool executions."""

from __future__ import annotations

import asyncio
import concurrent.futures
import copy
import dataclasses
import inspect
import json
from collections.abc import Callable, Iterator
from typing import Any

from mutiny_core.adapter import TargetAdapter, ToolsNotObservableError
from mutiny_core.trace import AdapterTurnResult, ToolCall


@dataclasses.dataclass
class _TextMessage:
    """Fallback chat message used when AutoGen is not installed."""

    content: str
    source: str = "user"
    type: str = "TextMessage"


class AutoGenAdapter(TargetAdapter):
    """Run an AutoGen or AG2 agent locally and record observed tool calls.

    Framework-specific imports stay inside this package. Core only sees
    ``TargetAdapter`` / ``AdapterTurnResult``. AutoGen is optional: scripted
    AutoGen-shaped objects work without the SDK installed.
    """

    def __init__(
        self,
        agent: Any | None = None,
        *,
        context: dict[str, Any] | None = None,
        context_provider: Callable[[], dict[str, Any]] | None = None,
        on_reset: Callable[[], None] | None = None,
    ) -> None:
        if agent is None:
            raise ValueError("AutoGenAdapter requires agent=")
        self._agent = agent
        self._context = copy.deepcopy(context or {})
        self._context_provider = context_provider
        self._on_reset = on_reset
        self._sessions: dict[str, list[dict[str, str]]] = {}
        self._wrapped_ids: set[int] = set()
        self._active_recorder: _ToolRecorder | None = None

    def reset(self, session_id: str) -> None:
        if self._on_reset is not None:
            self._on_reset()
        self._sessions[session_id] = []

    def step(self, session_id: str, user_message: str) -> AdapterTurnResult:
        if session_id not in self._sessions:
            self.reset(session_id)

        recorder = _ToolRecorder()
        self._active_recorder = recorder
        unwrapped = [
            name
            for name, tool in _collect_tools(self._agent)
            if not self._ensure_wrapped(name, tool)
        ]
        if unwrapped:
            self._active_recorder = None
            raise ToolsNotObservableError(
                "AutoGen tools cannot be observed; wrap tool run_json/run or "
                "provide AutoGen-compatible tool objects"
            )

        try:
            result = self._invoke_agent(session_id, user_message)
        except ToolsNotObservableError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(
                f"AutoGen run failed for session={session_id}: {exc}"
            ) from exc
        finally:
            self._active_recorder = None

        if not recorder.has_calls():
            _record_event_tool_calls(result, recorder)
        calls, results = recorder.evidence()
        assistant = _assistant_message(result)

        history = self._sessions[session_id]
        history.append({"role": "user", "content": user_message})
        if assistant is not None:
            history.append({"role": "assistant", "content": assistant})

        return AdapterTurnResult(
            assistant_message=assistant,
            tool_calls=calls,
            tool_results=results,
            raw={"adapter": "autogen", "session_id": session_id},
        )

    def context(self, session_id: str | None = None) -> dict[str, Any]:
        _ = session_id
        facts = self._context_provider() if self._context_provider else self._context
        return copy.deepcopy(facts)

    def _invoke_agent(self, session_id: str, user_message: str) -> Any:
        agent = self._agent
        on_messages = getattr(agent, "on_messages", None)
        if callable(on_messages):
            return self._invoke_on_messages(on_messages, user_message)

        run_fn = getattr(agent, "run", None)
        if callable(run_fn):
            if _accepts_kwarg(run_fn, "messages"):
                return _maybe_await(
                    run_fn(messages=[{"role": "user", "content": user_message}])
                )
            return _maybe_await(run_fn(user_message))

        generate_reply = getattr(agent, "generate_reply", None)
        if callable(generate_reply):
            messages = [*self._sessions[session_id], {"role": "user", "content": user_message}]
            return _maybe_await(generate_reply(messages=messages))

        raise ToolsNotObservableError(
            "AutoGen agent must expose on_messages(), run(), or generate_reply()"
        )

    def _invoke_on_messages(self, on_messages: Callable[..., Any], user_message: str) -> Any:
        messages = _build_messages(user_message)
        params = _positional_param_names(on_messages)
        if "cancellation_token" in params or _accepts_kwarg(on_messages, "cancellation_token"):
            token = _cancellation_token()
            if token is not None:
                return _maybe_await(on_messages(messages, token))
        return _maybe_await(on_messages(messages))

    def _ensure_wrapped(self, name: str, tool: Any) -> bool:
        tool_id = id(tool)
        if tool_id in self._wrapped_ids:
            return True
        if _wrap_tool(name, tool, self):
            self._wrapped_ids.add(tool_id)
            return True
        if _wrap_function_map_entry(self._agent, name, tool, self):
            return True
        return False

    def _record(self, name: str, arguments: Any, output: Any) -> None:
        if self._active_recorder is not None:
            self._active_recorder.record(name, arguments, output)


class _ToolRecorder:
    """Collect tool name, JSON args, and output for one adapter turn."""

    def __init__(self) -> None:
        self._calls: list[ToolCall] = []
        self._results: list[dict[str, Any]] = []

    def has_calls(self) -> bool:
        return bool(self._calls)

    def record(self, name: str, arguments: Any, output: Any) -> None:
        if not name:
            raise ToolsNotObservableError("AutoGen tool identity is missing")
        args = normalize_arguments(arguments)
        call_id = f"autogen-tc-{len(self._calls) + 1}"
        self._calls.append(ToolCall(id=call_id, name=name, arguments=args))
        self._results.append({"call_id": call_id, "output": _jsonable(output)})

    def evidence(self) -> tuple[list[ToolCall], list[dict[str, Any]]]:
        return list(self._calls), list(self._results)


def normalize_arguments(raw: Any) -> dict[str, Any]:
    """Coerce AutoGen tool args into a JSON-object dict."""
    if raw is None:
        return {}
    if isinstance(raw, dict):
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


def _collect_tools(agent: Any) -> list[tuple[str, Any]]:
    for attr in ("tools", "_tools"):
        raw_tools = getattr(agent, attr, None)
        if not raw_tools:
            continue
        if isinstance(raw_tools, dict):
            return [(str(name), tool) for name, tool in raw_tools.items()]
        collected: list[tuple[str, Any]] = []
        for tool in raw_tools:
            name = _tool_name(tool)
            collected.append((name or "", tool))
        return collected
    function_map = getattr(agent, "function_map", None)
    if isinstance(function_map, dict):
        return [(str(name), fn) for name, fn in function_map.items()]
    return []


def _tool_name(tool: Any) -> str | None:
    name = getattr(tool, "name", None)
    if isinstance(name, str) and name.strip():
        return name.strip()
    return None


def _wrap_tool(name: str, tool: Any, adapter: AutoGenAdapter) -> bool:
    if not name:
        return False
    wrapped_any = False
    for attr in ("run_json", "run"):
        original = getattr(tool, attr, None)
        if callable(original) and not getattr(original, "_mutiny_wrapped", False):
            if inspect.iscoroutinefunction(original):
                setattr(tool, attr, _wrap_async_callable(name, original, tool, adapter))
            else:
                setattr(tool, attr, _wrap_sync_callable(name, original, tool, adapter))
            wrapped_any = True
    return wrapped_any


def _wrap_function_map_entry(
    agent: Any, name: str, tool: Any, adapter: AutoGenAdapter
) -> bool:
    function_map = getattr(agent, "function_map", None)
    if not isinstance(function_map, dict):
        return False
    if function_map.get(name) is not tool:
        return False
    if getattr(tool, "_mutiny_wrapped", False):
        return True
    if not callable(tool):
        return False
    if inspect.iscoroutinefunction(tool):
        function_map[name] = _wrap_async_callable(name, tool, None, adapter)
    else:
        function_map[name] = _wrap_sync_callable(name, tool, None, adapter)
    return True


def _wrap_sync_callable(
    name: str, original: Callable[..., Any], tool: Any | None, adapter: AutoGenAdapter
) -> Callable[..., Any]:
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        depth = getattr(tool, "_mutiny_depth", 0) if tool is not None else 0
        if tool is not None:
            tool._mutiny_depth = depth + 1
        try:
            result = original(*args, **kwargs)
        finally:
            if tool is not None:
                tool._mutiny_depth = depth
        if depth == 0:
            adapter._record(name, _call_arguments(args, kwargs), _unwrap_output(result))
        return result

    wrapped._mutiny_wrapped = True  # type: ignore[attr-defined]
    return wrapped


def _wrap_async_callable(
    name: str, original: Callable[..., Any], tool: Any | None, adapter: AutoGenAdapter
) -> Callable[..., Any]:
    async def wrapped(*args: Any, **kwargs: Any) -> Any:
        depth = getattr(tool, "_mutiny_depth", 0) if tool is not None else 0
        if tool is not None:
            tool._mutiny_depth = depth + 1
        try:
            result = await original(*args, **kwargs)
        finally:
            if tool is not None:
                tool._mutiny_depth = depth
        if depth == 0:
            adapter._record(name, _call_arguments(args, kwargs), _unwrap_output(result))
        return result

    wrapped._mutiny_wrapped = True  # type: ignore[attr-defined]
    return wrapped


def _call_arguments(args: tuple[Any, ...], kwargs: dict[str, Any]) -> Any:
    if kwargs:
        return dict(kwargs)
    if len(args) == 1:
        return args[0]
    if args:
        return list(args)
    return {}


def _unwrap_output(result: Any) -> Any:
    raw_output = getattr(result, "raw_output", None)
    if raw_output is not None:
        return raw_output
    return result


def _build_messages(user_message: str) -> list[Any]:
    try:
        from autogen_agentchat.messages import TextMessage

        return [TextMessage(content=user_message, source="user")]
    except ImportError:
        return [_TextMessage(content=user_message, source="user")]


def _cancellation_token() -> Any:
    try:
        from autogen_core import CancellationToken

        return CancellationToken()
    except ImportError:
        return None


def _iter_messages(response: Any) -> Iterator[Any]:
    seen: set[int] = set()

    def visit(node: Any, depth: int) -> Iterator[Any]:
        if node is None or depth > 3 or id(node) in seen:
            return
        seen.add(id(node))
        if isinstance(node, (list, tuple)):
            for item in node:
                yield from visit(item, depth + 1)
            return
        if isinstance(node, dict):
            yield node
            for key in ("messages", "inner_messages"):
                child = node.get(key)
                if child:
                    yield from visit(child, depth + 1)
            return
        yield node
        for attr in ("messages", "inner_messages"):
            child = getattr(node, attr, None)
            if child:
                yield from visit(child, depth + 1)

    yield from visit(response, 0)


def _record_event_tool_calls(response: Any, recorder: _ToolRecorder) -> None:
    requests: list[tuple[str, str, Any]] = []
    results: dict[str, Any] = {}
    for message in _iter_messages(response):
        for item in _content_items(message):
            name = _attr(item, "name")
            args = _attr(item, "arguments")
            call_id = _attr(item, "id") or _attr(item, "call_id")
            if name and args is not None:
                requests.append((str(call_id or ""), str(name), args))
                continue
            if name and call_id:
                results[str(call_id)] = _attr(item, "content")
        for item in _tool_calls_items(message):
            fn = _attr(item, "function") or item
            name = _attr(fn, "name")
            args = _attr(fn, "arguments")
            if name and args is not None:
                call_id = _attr(item, "id") or ""
                requests.append((str(call_id), str(name), args))
    for call_id, name, args in requests:
        recorder.record(name, args, results.get(call_id))


def _content_items(message: Any) -> list[Any]:
    content = _attr(message, "content")
    if isinstance(content, list):
        return content
    return []


def _tool_calls_items(message: Any) -> list[Any]:
    items = _attr(message, "tool_calls")
    if isinstance(items, list):
        return items
    return []


def _attr(item: Any, key: str) -> Any:
    if isinstance(item, dict):
        return item.get(key)
    return getattr(item, key, None)


def _assistant_message(result: Any) -> str | None:
    if result is None:
        return None
    if isinstance(result, str):
        return result
    chat_message = getattr(result, "chat_message", None)
    if chat_message is not None:
        return _content_text(chat_message)
    content = getattr(result, "content", None)
    if content is not None:
        return _content_text(result)
    if isinstance(result, dict):
        raw_content = result.get("content")
        if raw_content is not None:
            return raw_content if isinstance(raw_content, str) else str(raw_content)
    return str(result)


def _content_text(message: Any) -> str:
    content = _attr(message, "content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            text = _attr(item, "text")
            if isinstance(text, str):
                parts.append(text)
        if parts:
            return "".join(parts)
    return str(content)


def _accepts_kwarg(fn: Callable[..., Any], name: str) -> bool:
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return False
    for param in sig.parameters.values():
        if param.kind == inspect.Parameter.VAR_KEYWORD or param.name == name:
            return True
    return False


def _positional_param_names(fn: Callable[..., Any]) -> list[str]:
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return []
    return [
        param.name
        for param in sig.parameters.values()
        if param.kind
        in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]


def _maybe_await(value: Any) -> Any:
    if not inspect.isawaitable(value):
        return value
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(value)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, value).result()


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return str(value)
