"""Observe local AWS Strands Agents tool calls from step messages."""

from __future__ import annotations

import asyncio
import copy
import inspect
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from mutiny_core.adapter import TargetAdapter, ToolsNotObservableError
from mutiny_core.trace import AdapterTurnResult

from mutiny_strands.deps import strands_available
from mutiny_strands.extract import extract_turn


class StrandsAdapter(TargetAdapter):
    """Run an AWS Strands ``Agent`` locally and record observed tool calls.

    Framework-specific imports stay inside this package. Core only sees
    ``TargetAdapter`` / ``AdapterTurnResult``. The ``strands-agents`` SDK is
    optional: scripted Strands-shaped agents work without it installed.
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
            raise ValueError("StrandsAdapter requires agent=")
        self._agent = agent
        self._context = copy.deepcopy(context or {})
        self._context_provider = context_provider
        self._on_reset = on_reset
        self._sessions: dict[str, list[dict[str, str]]] = {}

    def reset(self, session_id: str) -> None:
        if self._on_reset is not None:
            self._on_reset()
        self._sessions[session_id] = []
        messages = getattr(self._agent, "messages", None)
        if isinstance(messages, list):
            messages.clear()

    def step(self, session_id: str, user_message: str) -> AdapterTurnResult:
        if session_id not in self._sessions:
            self.reset(session_id)

        before = self._message_count()
        try:
            result = self._invoke_agent(user_message)
        except ToolsNotObservableError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(
                f"Strands run failed for session={session_id}: {exc}"
            ) from exc

        messages = self._collect_messages(before, result)
        turn = extract_turn(messages)
        assistant = turn.assistant_message
        if assistant is None and isinstance(result, str):
            assistant = result

        history = self._sessions[session_id]
        history.append({"role": "user", "content": user_message})
        if assistant is not None:
            history.append({"role": "assistant", "content": assistant})

        return AdapterTurnResult(
            assistant_message=assistant,
            tool_calls=turn.tool_calls,
            tool_results=turn.tool_results,
            raw={"adapter": "strands", "session_id": session_id},
        )

    def context(self, session_id: str | None = None) -> dict[str, Any]:
        _ = session_id
        facts = self._context_provider() if self._context_provider else self._context
        return copy.deepcopy(facts)

    def _invoke_agent(self, user_message: str) -> Any:
        agent = self._agent
        if callable(agent):
            return _maybe_await(agent(user_message))
        invoke = getattr(agent, "invoke", None)
        if callable(invoke):
            return _maybe_await(invoke(user_message))
        raise ToolsNotObservableError(
            "Strands agent must be callable or expose invoke(); "
            "cannot observe tool calls for policy evidence"
        )

    def _message_count(self) -> int:
        messages = getattr(self._agent, "messages", None)
        return len(messages) if isinstance(messages, list) else 0

    def _collect_messages(self, before: int, result: Any) -> list[Any]:
        messages: list[Any] = []
        agent_messages = getattr(self._agent, "messages", None)
        if isinstance(agent_messages, list) and len(agent_messages) > before:
            messages.extend(agent_messages[before:])
        if isinstance(result, (list, tuple)):
            messages.extend(result)
        else:
            message = _get(result, "message")
            if message is not None and message not in messages:
                messages.append(message)
        if not messages and result is None and not isinstance(agent_messages, list):
            raise ToolsNotObservableError(
                "Strands agent returned no messages; "
                "cannot observe tool calls for policy evidence"
            )
        return messages


def _maybe_await(value: Any) -> Any:
    if not inspect.isawaitable(value):
        return value

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(value)

    def _runner() -> Any:
        return asyncio.run(value)

    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(_runner).result()


def _get(obj: Any, key: str) -> Any:
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get(key)
    return getattr(obj, key, None)
