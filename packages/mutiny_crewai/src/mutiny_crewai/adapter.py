"""Observe local CrewAI Crew/Agent tool executions through wrappers and events."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from typing import Any

from mutiny_core.adapter import TargetAdapter, ToolsNotObservableError
from mutiny_core.trace import AdapterTurnResult, ToolCall

from mutiny_crewai.deps import crewai_available


class CrewAIAdapter(TargetAdapter):
    """Run a CrewAI Crew or Agent locally and record observed tool calls.

    Framework-specific imports stay inside this package. Core only sees
    ``TargetAdapter`` / ``AdapterTurnResult``. CrewAI itself is optional:
    scripted CrewAI-shaped objects work without the SDK installed.
    """

    def __init__(
        self,
        target: Any | None = None,
        *,
        crew: Any | None = None,
        agent: Any | None = None,
        context: dict[str, Any] | None = None,
        context_provider: Callable[[], dict[str, Any]] | None = None,
        on_reset: Callable[[], None] | None = None,
        input_key: str = "user_message",
    ) -> None:
        chosen = [item for item in (target, crew, agent) if item is not None]
        if len(chosen) != 1:
            raise ValueError("CrewAIAdapter requires exactly one of crew= or agent=")
        self._target = chosen[0]
        self._context = copy.deepcopy(context or {})
        self._context_provider = context_provider
        self._on_reset = on_reset
        self._input_key = input_key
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
        tools = _collect_tools(self._target)
        unwrapped = [
            tool for tool in tools if not self._ensure_wrapped(tool, recorder)
        ]
        if unwrapped:
            raise ToolsNotObservableError(
                "CrewAI tools cannot be observed; wrap BaseTool.run/_run "
                "or provide callable tools"
            )

        restore_callbacks = _install_step_callback(self._target, recorder)
        detach_events = _subscribe_tool_events(recorder)
        try:
            result = self._kickoff(session_id, user_message)
        except ToolsNotObservableError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(
                f"CrewAI run failed for session={session_id}: {exc}"
            ) from exc
        finally:
            detach_events()
            restore_callbacks()
            self._rebind_recorders(recorder)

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
            raw={"adapter": "crewai", "session_id": session_id},
        )

    def context(self, session_id: str | None = None) -> dict[str, Any]:
        _ = session_id
        facts = self._context_provider() if self._context_provider else self._context
        return copy.deepcopy(facts)

    def _kickoff(self, session_id: str, user_message: str) -> Any:
        target = self._target
        history = self._sessions[session_id]
        if _is_crew(target):
            kickoff = getattr(target, "kickoff", None)
            if not callable(kickoff):
                raise ToolsNotObservableError(
                    "CrewAI crew kickoff is missing; cannot observe tool calls"
                )
            return kickoff(inputs={self._input_key: user_message})

        kickoff = getattr(target, "kickoff", None)
        if not callable(kickoff):
            raise ToolsNotObservableError(
                "CrewAI agent kickoff is missing; cannot observe tool calls"
            )
        if history:
            messages = [*history, {"role": "user", "content": user_message}]
            return kickoff(messages)
        return kickoff(user_message)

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
        for tool in _collect_tools(self._target):
            if id(tool) in self._wrapped_ids:
                _bind_recorder(tool, recorder)


class _ToolRecorder:
    """Collect tool name, JSON args, and output for one adapter turn."""

    def __init__(self) -> None:
        self._calls: list[ToolCall] = []
        self._results: list[dict[str, Any]] = []
        self._seen: set[tuple[str, str, str]] = set()

    def record(self, name: str, arguments: Any, output: Any) -> None:
        if not name:
            raise ToolsNotObservableError("CrewAI tool identity is missing")
        args = normalize_arguments(arguments)
        key = (name, json.dumps(args, sort_keys=True, default=str), _stable(output))
        if key in self._seen:
            return
        self._seen.add(key)
        call_id = f"crewai-tc-{len(self._calls) + 1}"
        self._calls.append(ToolCall(id=call_id, name=name, arguments=args))
        self._results.append({"call_id": call_id, "output": _jsonable(output)})

    def evidence(self) -> tuple[list[ToolCall], list[dict[str, Any]]]:
        return list(self._calls), list(self._results)


def normalize_arguments(raw: Any) -> dict[str, Any]:
    """Coerce CrewAI tool args into a JSON-object dict."""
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


def _collect_tools(target: Any) -> list[Any]:
    tools: list[Any] = []
    seen: set[int] = set()

    def add(items: Any) -> None:
        for tool in items or []:
            ident = id(tool)
            if ident not in seen:
                seen.add(ident)
                tools.append(tool)

    add(getattr(target, "tools", None))
    for agent in getattr(target, "agents", None) or []:
        add(getattr(agent, "tools", None))
    for task in getattr(target, "tasks", None) or []:
        add(getattr(task, "tools", None))
        agent = getattr(task, "agent", None)
        if agent is not None:
            add(getattr(agent, "tools", None))
    return tools


def _is_crew(target: Any) -> bool:
    return hasattr(target, "agents") and hasattr(target, "tasks")


def _wrap_tool(tool: Any, recorder: _ToolRecorder) -> bool:
    name = _tool_name(tool)
    if not name:
        return False

    wrapped_any = False
    for attr in ("run", "_run", "func"):
        original = getattr(tool, attr, None)
        if callable(original) and not getattr(original, "_mutiny_wrapped", False):
            setattr(tool, attr, _wrap_callable(name, original, tool))
            wrapped_any = True

    if not wrapped_any and callable(tool) and not isinstance(tool, type):
        # Bare callables cannot be attribute-wrapped; reject them as opaque.
        return False

    if wrapped_any:
        _bind_recorder(tool, recorder)
        tool._mutiny_wrapped = True
        return True
    return False


def _wrap_callable(name: str, original: Callable[..., Any], tool: Any) -> Callable[..., Any]:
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
                recorder.record(name, _call_arguments(args, kwargs), result)
        return result

    wrapped._mutiny_wrapped = True  # type: ignore[attr-defined]
    return wrapped


def _bind_recorder(tool: Any, recorder: _ToolRecorder) -> None:
    tool._mutiny_recorder = recorder


def _tool_name(tool: Any) -> str | None:
    name = getattr(tool, "name", None) or getattr(tool, "__name__", None)
    if isinstance(name, str) and name:
        return name
    return None


def _call_arguments(args: tuple[Any, ...], kwargs: dict[str, Any]) -> Any:
    if kwargs and not args:
        return kwargs
    if len(args) == 1 and not kwargs:
        return args[0]
    if args and kwargs:
        payload = normalize_arguments(args[0]) if len(args) == 1 else {"args": list(args)}
        payload.update(kwargs)
        return payload
    if args:
        return {"args": list(args)}
    return {}


def _install_step_callback(
    target: Any, recorder: _ToolRecorder
) -> Callable[[], None]:
    holders = [target, *(getattr(target, "agents", None) or [])]
    previous: list[tuple[Any, Any]] = []

    def callback(step: Any) -> None:
        tool_name = getattr(step, "tool", None)
        if isinstance(tool_name, str) and tool_name:
            recorder.record(
                tool_name,
                getattr(step, "tool_input", None),
                getattr(step, "result", getattr(step, "output", None)),
            )
        for holder, original in previous:
            if holder is target or holder in (getattr(target, "agents", None) or []):
                if callable(original):
                    original(step)

    for holder in holders:
        if not hasattr(holder, "step_callback"):
            continue
        original = getattr(holder, "step_callback")
        previous.append((holder, original))
        holder.step_callback = callback

    def restore() -> None:
        for holder, original in previous:
            holder.step_callback = original

    return restore


def _subscribe_tool_events(recorder: _ToolRecorder) -> Callable[[], None]:
    if not crewai_available():
        return lambda: None
    try:
        from crewai.events import crewai_event_bus
        from crewai.events.types.tool_usage_events import ToolUsageFinishedEvent
    except Exception:  # noqa: BLE001
        return lambda: None

    def handler(_source: Any, event: Any) -> None:
        recorder.record(
            getattr(event, "tool_name", "") or "",
            getattr(event, "tool_args", None),
            getattr(event, "output", None),
        )

    registered = False
    if hasattr(crewai_event_bus, "register_handler"):
        crewai_event_bus.register_handler(ToolUsageFinishedEvent, handler)
        registered = True
    elif hasattr(crewai_event_bus, "on"):
        crewai_event_bus.on(ToolUsageFinishedEvent)(handler)
        registered = True

    def detach() -> None:
        if registered and hasattr(crewai_event_bus, "off"):
            crewai_event_bus.off(ToolUsageFinishedEvent, handler)

    return detach


def _assistant_message(result: Any) -> str | None:
    if result is None:
        return None
    raw = getattr(result, "raw", None)
    if raw is None:
        nested = getattr(result, "result", None)
        raw = getattr(nested, "raw", None) if nested is not None else None
    if raw is None:
        return str(result)
    return str(raw)


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if hasattr(value, "model_dump"):
        return _jsonable(value.model_dump())
    return str(value)


def _stable(value: Any) -> str:
    try:
        return json.dumps(_jsonable(value), sort_keys=True, default=str)
    except TypeError:
        return str(value)
