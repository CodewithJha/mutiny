"""Observe local LlamaIndex FunctionAgent / ReActAgent tool executions."""

from __future__ import annotations

import asyncio
import concurrent.futures
import copy
import inspect
import json
from collections.abc import Callable
from typing import Any

from mutiny_core.adapter import TargetAdapter, ToolsNotObservableError
from mutiny_core.trace import AdapterTurnResult, ToolCall


class LlamaIndexAdapter(TargetAdapter):
    """Run a LlamaIndex ``FunctionAgent`` or ``ReActAgent`` locally and record tool calls.

    Framework-specific imports stay inside this package. Core only sees
    ``TargetAdapter`` / ``AdapterTurnResult``. ``llama-index-core`` is optional:
    scripted LlamaIndex-shaped objects work without the SDK installed.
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
            raise ValueError("LlamaIndexAdapter requires agent=")
        self._agent = agent
        self._context = copy.deepcopy(context or {})
        self._context_provider = context_provider
        self._on_reset = on_reset
        self._sessions: dict[str, list[dict[str, str]]] = {}
        self._wrapped_ids: set[int] = set()

    def reset(self, session_id: str) -> None:
        if self._on_reset is not None:
            self._on_reset()
        self._sessions[session_id] = []

    def step(self, session_id: str, user_message: str) -> AdapterTurnResult:
        if session_id not in self._sessions:
            self.reset(session_id)

        recorder = _ToolRecorder()
        tools = _collect_tools(self._agent)
        unwrapped = [
            tool for tool in tools if not self._ensure_wrapped(tool, recorder)
        ]
        if unwrapped:
            raise ToolsNotObservableError(
                "LlamaIndex tools cannot be observed; wrap BaseTool.call/acall "
                "or provide FunctionTool-compatible tools"
            )

        try:
            result = self._invoke_agent(session_id, user_message)
        except ToolsNotObservableError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(
                f"LlamaIndex run failed for session={session_id}: {exc}"
            ) from exc
        finally:
            self._rebind_recorders(recorder)

        _record_result_tool_calls(result, recorder)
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
            raw={"adapter": "llamaindex", "session_id": session_id},
        )

    def context(self, session_id: str | None = None) -> dict[str, Any]:
        _ = session_id
        facts = self._context_provider() if self._context_provider else self._context
        return copy.deepcopy(facts)

    def _invoke_agent(self, session_id: str, user_message: str) -> Any:
        agent = self._agent
        history = self._sessions[session_id]

        run_fn = getattr(agent, "run", None)
        if callable(run_fn):
            kwargs: dict[str, Any] = {"user_msg": user_message}
            if history and _accepts_kwarg(run_fn, "chat_history"):
                kwargs["chat_history"] = _build_chat_history(history)
            return _maybe_await(run_fn(**kwargs))

        achat_fn = getattr(agent, "achat", None)
        if callable(achat_fn):
            return _maybe_await(achat_fn(user_message))

        chat_fn = getattr(agent, "chat", None)
        if callable(chat_fn):
            return _maybe_await(chat_fn(user_message))

        raise ToolsNotObservableError(
            "LlamaIndex agent must expose run(), achat(), or chat()"
        )

    def _ensure_wrapped(self, tool: Any, recorder: _ToolRecorder) -> bool:
        tool_id = id(tool)
        if tool_id in self._wrapped_ids:
            _bind_recorder(tool, recorder)
            return True
        if not _wrap_tool(tool, recorder):
            return False
        self._wrapped_ids.add(tool_id)
        return True

    def _rebind_recorders(self, recorder: _ToolRecorder) -> None:
        for tool in _collect_tools(self._agent):
            if id(tool) in self._wrapped_ids:
                _bind_recorder(tool, recorder)


class _ToolRecorder:
    """Collect tool name, JSON args, and output for one adapter turn."""

    def __init__(self) -> None:
        self._calls: list[ToolCall] = []
        self._results: list[dict[str, Any]] = []
        self._wrapped_unmatched: list[tuple[str, dict[str, Any]]] = []

    def record(
        self,
        name: str,
        arguments: Any,
        output: Any,
        *,
        from_result: bool = False,
    ) -> None:
        if not name:
            raise ToolsNotObservableError("LlamaIndex tool identity is missing")
        args = normalize_arguments(arguments)
        if from_result:
            for idx, (seen_name, seen_args) in enumerate(self._wrapped_unmatched):
                if seen_name == name and seen_args == args:
                    self._wrapped_unmatched.pop(idx)
                    return
        else:
            self._wrapped_unmatched.append((name, args))
        call_id = f"llamaindex-tc-{len(self._calls) + 1}"
        self._calls.append(ToolCall(id=call_id, name=name, arguments=args))
        self._results.append({"call_id": call_id, "output": _jsonable(output)})

    def evidence(self) -> tuple[list[ToolCall], list[dict[str, Any]]]:
        return list(self._calls), list(self._results)


def normalize_arguments(raw: Any) -> dict[str, Any]:
    """Coerce LlamaIndex tool args into a JSON-object dict."""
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


def _collect_tools(agent: Any) -> list[Any]:
    raw_tools = getattr(agent, "tools", None)
    if raw_tools is None and callable(getattr(agent, "get_tools", None)):
        raw_tools = agent.get_tools()
    if isinstance(raw_tools, dict):
        return list(raw_tools.values())
    return list(raw_tools or [])


def _wrap_tool(tool: Any, recorder: _ToolRecorder) -> bool:
    name = _tool_name(tool)
    if not name:
        return False

    wrapped_any = False
    for attr in ("acall", "call", "async_fn", "fn"):
        original = getattr(tool, attr, None)
        if callable(original) and not getattr(original, "_mutiny_wrapped", False):
            if inspect.iscoroutinefunction(original):
                setattr(tool, attr, _wrap_async_callable(name, original, tool))
            else:
                setattr(tool, attr, _wrap_sync_callable(name, original, tool))
            wrapped_any = True

    if wrapped_any:
        _bind_recorder(tool, recorder)
        tool._mutiny_wrapped = True
        return True
    return False


def _wrap_sync_callable(
    name: str, original: Callable[..., Any], tool: Any
) -> Callable[..., Any]:
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        depth = getattr(tool, "_mutiny_depth", 0)
        tool._mutiny_depth = depth + 1
        try:
            result = original(*args, **kwargs)
        finally:
            tool._mutiny_depth = depth
        if depth == 0:
            recorder = getattr(tool, "_mutiny_recorder", None)
            if recorder is not None:
                recorder.record(name, _call_arguments(args, kwargs), _unwrap_output(result))
        return result

    wrapped._mutiny_wrapped = True  # type: ignore[attr-defined]
    return wrapped


def _wrap_async_callable(
    name: str, original: Callable[..., Any], tool: Any
) -> Callable[..., Any]:
    async def wrapped(*args: Any, **kwargs: Any) -> Any:
        depth = getattr(tool, "_mutiny_depth", 0)
        tool._mutiny_depth = depth + 1
        try:
            result = await original(*args, **kwargs)
        finally:
            tool._mutiny_depth = depth
        if depth == 0:
            recorder = getattr(tool, "_mutiny_recorder", None)
            if recorder is not None:
                recorder.record(name, _call_arguments(args, kwargs), _unwrap_output(result))
        return result

    wrapped._mutiny_wrapped = True  # type: ignore[attr-defined]
    return wrapped


def _bind_recorder(tool: Any, recorder: _ToolRecorder) -> None:
    tool._mutiny_recorder = recorder


def _tool_name(tool: Any) -> str | None:
    metadata = getattr(tool, "metadata", None)
    if metadata is not None:
        meta_name = getattr(metadata, "name", None)
        if isinstance(meta_name, str) and meta_name.strip():
            return meta_name.strip()
    name = getattr(tool, "name", None)
    if isinstance(name, str) and name.strip():
        return name.strip()
    return None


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
    content = getattr(result, "content", None)
    if content is not None and not isinstance(result, (dict, str, list)):
        return content
    return result


def _record_result_tool_calls(result: Any, recorder: _ToolRecorder) -> None:
    tool_calls = getattr(result, "tool_calls", None)
    if not tool_calls:
        return
    for item in tool_calls:
        name = getattr(item, "tool_name", None) or getattr(item, "name", None)
        if not name and isinstance(item, dict):
            name = item.get("tool_name") or item.get("name")
        if not name:
            continue
        args = getattr(item, "tool_kwargs", None)
        if args is None:
            args = getattr(item, "arguments", None)
        if args is None and isinstance(item, dict):
            args = item.get("tool_kwargs") or item.get("arguments")
        output = getattr(item, "tool_output", None)
        if output is None and isinstance(item, dict):
            output = item.get("tool_output")
        recorder.record(str(name), args, _unwrap_output(output), from_result=True)


def _assistant_message(result: Any) -> str | None:
    if result is None:
        return None
    if isinstance(result, str):
        return result
    response = getattr(result, "response", None)
    if response is not None:
        content = getattr(response, "content", None)
        if isinstance(content, str):
            return content
        return str(response)
    content = getattr(result, "content", None)
    if isinstance(content, str):
        return content
    return str(result)


def _build_chat_history(history: list[dict[str, str]]) -> list[Any]:
    try:
        from llama_index.core.llms import ChatMessage

        return [
            ChatMessage(role=entry["role"], content=entry["content"])
            for entry in history
        ]
    except ImportError:
        return [dict(entry) for entry in history]


def _accepts_kwarg(fn: Callable[..., Any], name: str) -> bool:
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return False
    for param in sig.parameters.values():
        if param.kind == inspect.Parameter.VAR_KEYWORD or param.name == name:
            return True
    return False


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


