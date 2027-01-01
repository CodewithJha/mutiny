"""Observe smolagents streamed steps and local CodeAgent tool invocations."""

from __future__ import annotations

import copy
import inspect
import json
from collections.abc import Callable
from contextlib import ExitStack
from functools import wraps
from typing import Any

from mutiny_core.adapter import TargetAdapter, ToolsNotObservableError
from mutiny_core.trace import AdapterTurnResult, ToolCall


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [_jsonable(v) for v in value]
    return str(value)


def _arguments(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except ValueError:
            return {"value": value}
        return _arguments(parsed) if not isinstance(parsed, str) else {"value": parsed}
    if value is None:
        return {}
    if isinstance(value, dict):
        return _jsonable(value)
    return {"value": _jsonable(value)}


class SmolagentsAdapter(TargetAdapter):
    """Drive a local ToolCallingAgent or CodeAgent with streamed evidence.

    Supply a factory for a fresh agent and independent framework state per reset.
    An existing instance supports one active conversation; reset invokes SDK
    memory reset and the optional external-state reset hook.
    """

    def __init__(
        self,
        agent: Any | None = None,
        *,
        agent_factory: Callable[[], Any] | None = None,
        context: dict[str, Any] | None = None,
        context_provider: Callable[[], dict[str, Any]] | None = None,
        on_reset: Callable[[], None] | None = None,
    ) -> None:
        if (agent is None) == (agent_factory is None):
            raise ValueError("Provide exactly one of agent or agent_factory")
        self._agent = agent
        self._factory = agent_factory
        self._sessions: dict[str, Any] = {}
        self._started: set[str] = set()
        self._active: str | None = None
        self._context = copy.deepcopy(context or {})
        self._context_provider = context_provider
        self._on_reset = on_reset

    def reset(self, session_id: str) -> None:
        if self._on_reset:
            self._on_reset()
        if self._factory:
            self._sessions[session_id] = self._factory()
        else:
            self._sessions.clear()
            self._started.clear()
            self._sessions[session_id] = self._agent
            self._active = session_id
        self._started.discard(session_id)

    def context(self, session_id: str | None = None) -> dict[str, Any]:
        return copy.deepcopy(self._context_provider() if self._context_provider else self._context)

    def step(self, session_id: str, user_message: str) -> AdapterTurnResult:
        if self._active is not None and self._active != session_id and not self._factory:
            raise ValueError("Reset the new session or supply agent_factory for independent sessions")
        if session_id not in self._sessions:
            self.reset(session_id)
        agent = self._sessions[session_id]
        run = getattr(agent, "run", None)
        if not callable(run):
            raise ToolsNotObservableError("smolagents agent must expose run(stream=True)")
        if getattr(agent, "managed_agents", None):
            raise ToolsNotObservableError("Nested managed-agent tool execution is not observable")
        code = getattr(agent, "python_executor", None) is not None
        if code and getattr(agent, "executor_type", None) != "local":
            raise ToolsNotObservableError("CodeAgent requires the local executor to observe tool calls")
        calls: list[ToolCall] = []
        results: list[dict[str, Any]] = []
        pending: dict[str, str] = {}
        seen_step: set[tuple[str, str]] = set()

        def record(name: str, args: Any) -> str:
            cid = f"smolagents-tc-{len(calls) + 1}"
            calls.append(ToolCall(id=cid, name=name, arguments=_arguments(args)))
            return cid

        def result(cid: str, output: Any) -> None:
            results.append({"call_id": cid, "output": _jsonable(output)})

        def wrap_tool(name: str, tool: Any, stack: ExitStack) -> None:
            original = getattr(tool, "forward", None)
            if not callable(original):
                raise ToolsNotObservableError(f"Cannot observe CodeAgent tool {name}")
            signature = inspect.signature(original)

            @wraps(original)
            def observed(*args: Any, **kwargs: Any) -> Any:
                bound = signature.bind(*args, **kwargs)
                bound.apply_defaults()
                cid = record(name, dict(bound.arguments))
                output = original(*args, **kwargs)
                result(cid, output)
                return output

            had_instance = "forward" in vars(tool)
            setattr(tool, "forward", observed)
            if had_instance:
                stack.callback(setattr, tool, "forward", original)
            else:
                stack.callback(delattr, tool, "forward")

        final = None
        finished = False
        try:
            with ExitStack() as stack:
                if code:
                    tools = getattr(agent, "tools", None)
                    if not isinstance(tools, dict):
                        raise ToolsNotObservableError("CodeAgent tools must be observable")
                    for name, tool in tools.items():
                        if name != "final_answer":
                            wrap_tool(name, tool, stack)
                for event in run(user_message, stream=True, reset=session_id not in self._started):
                    kind = type(event).__name__
                    if kind == "ToolCall":
                        if event.id in pending or any(cid == event.id for cid, _ in seen_step):
                            raise ToolsNotObservableError("Duplicate smolagents tool-call id")
                        seen_step.add((event.id, event.name))
                        if event.name == "final_answer":
                            continue
                        args = {"code": event.arguments} if event.name == "python_interpreter" else event.arguments
                        pending[event.id] = record(event.name, args)
                    elif kind == "ToolOutput":
                        cid = pending.pop(event.id, None)
                        if cid is not None:
                            result(cid, event.output)
                        elif (event.id, "final_answer") not in seen_step:
                            raise ToolsNotObservableError("Unmatched smolagents tool output")
                    elif kind == "ActionStep":
                        # CodeAgent exposes interpreter output in action_output rather than ToolOutput.
                        for call in event.tool_calls or []:
                            if (call.id, call.name) not in seen_step:
                                raise ToolsNotObservableError("smolagents step contains an unobserved tool call")
                            if call.name == "python_interpreter":
                                cid = pending.pop(call.id, None)
                                if cid is not None and event.error is None:
                                    result(cid, event.action_output)
                        if pending and event.error is None:
                            raise ToolsNotObservableError("Successful smolagents action is missing tool output")
                        # Failed requests still have observed call evidence, not invented results.
                        pending.clear()
                        seen_step.clear()
                    elif kind == "FinalAnswerStep":
                        if pending:
                            raise ToolsNotObservableError("smolagents stream ended with pending tool calls")
                        final = event.output
                        finished = True
        except ToolsNotObservableError:
            raise
        except Exception as exc:
            raise RuntimeError(f"smolagents run failed for session={session_id}: {exc}") from exc
        if not finished:
            raise ToolsNotObservableError("smolagents stream did not expose a FinalAnswerStep")
        self._started.add(session_id)
        return AdapterTurnResult(
            assistant_message=None if final is None else str(final),
            tool_calls=calls,
            tool_results=results,
            raw={"adapter": "smolagents", "session_id": session_id},
        )
