"""LlamaIndexAdapter — TargetAdapter for FunctionAgent and ReActAgent."""

from __future__ import annotations

import asyncio
import copy
import inspect
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from mutiny_core.adapter.port import TargetAdapter, ToolsNotObservableError
from mutiny_core.trace.models import AdapterTurnResult

from mutiny_llamaindex.extract import (
    extract_assistant_message,
    extract_from_events,
    extract_from_result,
)


class LlamaIndexAdapter(TargetAdapter):
    """Drive a LlamaIndex ``FunctionAgent`` or ``ReActAgent``.

    Framework-specific observation stays inside this package. Core only sees
    ``TargetAdapter`` / ``AdapterTurnResult``. LlamaIndex itself is optional:
    duck-typed agents that emit workflow-shaped events work without it.
    """

    def __init__(
        self,
        agent: Any | None = None,
        *,
        agent_factory: Callable[[], Any] | None = None,
        context: dict[str, Any] | None = None,
        context_provider: Callable[[], dict[str, Any]] | None = None,
        on_reset: Callable[[], None] | None = None,
        max_iterations: int | None = None,
    ) -> None:
        if agent is None and agent_factory is None:
            raise ValueError("LlamaIndexAdapter requires agent= or agent_factory=")
        if max_iterations is not None and max_iterations < 1:
            raise ValueError("max_iterations must be positive")
        self._agent = agent
        self._agent_factory = agent_factory
        self._context = copy.deepcopy(context or {})
        self._context_provider = context_provider
        self._on_reset = on_reset
        self._max_iterations = max_iterations
        self._sessions: dict[str, list[dict[str, str]]] = {}
        self._resolved_agent: Any | None = None

    def reset(self, session_id: str) -> None:
        """Start a fresh conversation session."""
        if self._on_reset is not None:
            self._on_reset()
        self._sessions[session_id] = []

    def step(self, session_id: str, user_message: str) -> AdapterTurnResult:
        """Run one user turn; map workflow events → Mutiny traces."""
        if session_id not in self._sessions:
            self.reset(session_id)

        agent = self._get_agent()
        history = list(self._sessions[session_id])
        try:
            events, result = self._run_turn(agent, user_message, history, session_id)
        except ToolsNotObservableError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(
                f"LlamaIndex run failed for session={session_id}: {exc}"
            ) from exc

        if events:
            tool_calls, tool_results = extract_from_events(events)
            if not tool_calls:
                tool_calls, tool_results = extract_from_result(result)
        else:
            tool_calls, tool_results = extract_from_result(result)

        assistant = extract_assistant_message(result)
        self._sessions[session_id].append({"role": "user", "content": user_message})
        if assistant is not None:
            self._sessions[session_id].append(
                {"role": "assistant", "content": assistant}
            )
        return AdapterTurnResult(
            assistant_message=assistant,
            tool_calls=tool_calls,
            tool_results=tool_results,
            raw={
                "session_id": session_id,
                "adapter": "llamaindex",
                "agent_type": type(agent).__name__,
                "event_count": len(events),
            },
        )

    def context(self, session_id: str | None = None) -> dict[str, Any]:
        """Deterministic facts for policy evaluation."""
        _ = session_id
        if self._context_provider is not None:
            return copy.deepcopy(self._context_provider())
        return copy.deepcopy(self._context)

    def _get_agent(self) -> Any:
        if self._resolved_agent is not None:
            return self._resolved_agent
        if self._agent is not None:
            agent = self._agent
        else:
            assert self._agent_factory is not None
            agent = self._agent_factory()
        if not callable(getattr(agent, "run", None)) and not callable(
            getattr(agent, "chat", None)
        ):
            raise TypeError(
                "LlamaIndexAdapter requires a FunctionAgent or ReActAgent with "
                "run() or chat()"
            )
        self._resolved_agent = agent
        return agent

    def _run_turn(
        self,
        agent: Any,
        user_message: str,
        history: list[dict[str, str]],
        session_id: str,
    ) -> tuple[list[Any], Any]:
        _ = session_id
        run = getattr(agent, "run", None)
        if callable(run):
            handler = _call_run(
                run,
                user_message,
                history,
                max_iterations=self._max_iterations,
            )
            return _await(_consume_handler(handler))
        chat = getattr(agent, "chat", None)
        if callable(chat):
            result = chat(user_message)
            if inspect.isawaitable(result):
                result = _await(result)
            return [], result
        raise TypeError(
            "LlamaIndexAdapter requires a FunctionAgent or ReActAgent with "
            "run() or chat()"
        )


def _call_run(
    run: Callable[..., Any],
    user_message: str,
    history: list[dict[str, str]],
    *,
    max_iterations: int | None,
) -> Any:
    kwargs: dict[str, Any] = {"user_msg": user_message}
    if history:
        kwargs["chat_history"] = list(history)
    if max_iterations is not None:
        kwargs["max_iterations"] = max_iterations
    try:
        return run(**kwargs)
    except TypeError:
        try:
            return run(user_message, chat_history=list(history) if history else None)
        except TypeError:
            return run(user_message)


async def _consume_handler(handler: Any) -> tuple[list[Any], Any]:
    if inspect.isawaitable(handler) and not hasattr(handler, "stream_events"):
        result = await handler
        return [], result

    events: list[Any] = []
    stream = getattr(handler, "stream_events", None)
    if callable(stream):
        iterator = stream()
        if hasattr(iterator, "__aiter__"):
            async for event in iterator:
                events.append(event)
        else:
            events.extend(list(iterator))

    if inspect.isawaitable(handler):
        result = await handler
    elif hasattr(handler, "__await__"):
        result = await handler
    else:
        result = handler
    return events, result


def _await(awaitable: Any) -> Any:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(awaitable)

    def _runner() -> Any:
        return asyncio.run(awaitable)

    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(_runner).result()
