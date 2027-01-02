"""LangGraphAdapter — TargetAdapter for compiled LangGraph graphs / runnables."""

from __future__ import annotations

import asyncio
import copy
import inspect
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from mutiny_core.adapter.port import TargetAdapter, ToolsNotObservableError
from mutiny_core.trace.models import AdapterTurnResult

from mutiny_langgraph.extract import (
    extract_assistant_message,
    extract_messages,
    extract_tool_calls,
    extract_tool_results,
    new_turn_messages,
)


class LangGraphAdapter(TargetAdapter):
    """Drive a LangGraph compiled graph (or invoke/ainvoke runnable).

    Framework-specific observation stays inside this package. Core only sees
    ``TargetAdapter`` / ``AdapterTurnResult``. ``langgraph`` itself is optional:
    duck-typed runnables and message objects work without it.
    """

    def __init__(
        self,
        graph: Any | None = None,
        *,
        graph_factory: Callable[[], Any] | None = None,
        context: dict[str, Any] | None = None,
        context_provider: Callable[[], dict[str, Any]] | None = None,
        on_reset: Callable[[], None] | None = None,
        messages_key: str = "messages",
        invoke_config: dict[str, Any] | None = None,
    ) -> None:
        if graph is None and graph_factory is None:
            raise ValueError("LangGraphAdapter requires graph= or graph_factory=")
        if not messages_key:
            raise ValueError("messages_key must be a non-empty string")
        self._graph = graph
        self._graph_factory = graph_factory
        self._context = copy.deepcopy(context or {})
        self._context_provider = context_provider
        self._on_reset = on_reset
        self._messages_key = messages_key
        self._invoke_config = copy.deepcopy(invoke_config) if invoke_config else None
        self._sessions: dict[str, list[Any]] = {}
        self._resolved_graph: Any | None = None

    def reset(self, session_id: str) -> None:
        """Start a fresh conversation session."""
        if self._on_reset is not None:
            self._on_reset()
        self._sessions[session_id] = []

    def step(self, session_id: str, user_message: str) -> AdapterTurnResult:
        """Invoke the graph for one user turn; map tools → Mutiny traces."""
        if session_id not in self._sessions:
            self.reset(session_id)

        history = list(self._sessions[session_id])
        history.append({"role": "user", "content": user_message})
        sent_history = copy.deepcopy(history)
        payload = {self._messages_key: history}
        graph = self._get_graph()

        try:
            result = self._invoke(graph, payload, session_id)
        except ToolsNotObservableError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(
                f"LangGraph run failed for session={session_id}: {exc}"
            ) from exc

        messages = extract_messages(self._normalize_result(result))
        turn_messages = new_turn_messages(messages, sent_history)
        tool_calls = extract_tool_calls(turn_messages)
        tool_results = extract_tool_results(turn_messages)
        assistant = extract_assistant_message(turn_messages) or extract_assistant_message(
            messages
        )

        self._sessions[session_id] = messages
        return AdapterTurnResult(
            assistant_message=assistant,
            tool_calls=tool_calls,
            tool_results=tool_results,
            raw={
                "session_id": session_id,
                "adapter": "langgraph",
                "message_count": len(messages),
                "turn_message_count": len(turn_messages),
            },
        )

    def context(self, session_id: str | None = None) -> dict[str, Any]:
        """Deterministic facts for policy evaluation."""
        _ = session_id
        if self._context_provider is not None:
            return copy.deepcopy(self._context_provider())
        return copy.deepcopy(self._context)

    def _get_graph(self) -> Any:
        if self._resolved_graph is not None:
            return self._resolved_graph
        if self._graph is not None:
            graph = self._graph
        else:
            assert self._graph_factory is not None
            graph = self._graph_factory()
        if not callable(getattr(graph, "invoke", None)) and not callable(
            getattr(graph, "ainvoke", None)
        ):
            raise TypeError(
                "LangGraphAdapter requires a compiled graph or runnable with "
                "invoke() or ainvoke()"
            )
        self._resolved_graph = graph
        return graph

    def _invoke(self, graph: Any, payload: dict[str, Any], session_id: str) -> Any:
        config = self._config_for(session_id)
        invoke = getattr(graph, "invoke", None)
        if callable(invoke):
            result = _call_with_optional_config(invoke, payload, config)
            if inspect.isawaitable(result):
                return _await(result)
            return result
        ainvoke = getattr(graph, "ainvoke", None)
        if callable(ainvoke):
            result = _call_with_optional_config(ainvoke, payload, config)
            if inspect.isawaitable(result):
                return _await(result)
            return result
        raise TypeError(
            "LangGraphAdapter requires a compiled graph or runnable with "
            "invoke() or ainvoke()"
        )

    def _config_for(self, session_id: str) -> dict[str, Any] | None:
        if self._invoke_config is None:
            return None
        config = copy.deepcopy(self._invoke_config)
        configurable = dict(config.get("configurable") or {})
        configurable.setdefault("thread_id", session_id)
        config["configurable"] = configurable
        return config

    def _normalize_result(self, result: Any) -> Any:
        if isinstance(result, dict) and self._messages_key != "messages":
            if self._messages_key in result and "messages" not in result:
                remapped = dict(result)
                remapped["messages"] = remapped[self._messages_key]
                return remapped
        return result


def _call_with_optional_config(
    method: Callable[..., Any],
    payload: dict[str, Any],
    config: dict[str, Any] | None,
) -> Any:
    if config is None:
        return method(payload)
    try:
        return method(payload, config=config)
    except TypeError:
        return method(payload)


def _await(awaitable: Any) -> Any:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(awaitable)

    def _runner() -> Any:
        return asyncio.run(awaitable)

    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(_runner).result()
