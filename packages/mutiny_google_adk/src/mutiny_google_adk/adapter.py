"""GoogleADKAdapter — TargetAdapter for Google ADK runners and agents."""

from __future__ import annotations

import asyncio
import copy
import inspect
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from mutiny_core.adapter.port import TargetAdapter, ToolsNotObservableError
from mutiny_core.trace.models import AdapterTurnResult

from mutiny_google_adk.deps import google_adk_available, require_google_adk
from mutiny_google_adk.extract import (
    extract_assistant_message,
    extract_errors,
    extract_events,
    extract_tool_calls,
    extract_tool_results,
)


class GoogleADKAdapter(TargetAdapter):
    """Drive a Google ADK ``Runner`` (or duck-typed runner) and observe tools.

    Framework-specific observation stays inside this package. Core only sees
    ``TargetAdapter`` / ``AdapterTurnResult``. ``google-adk`` itself is
    optional: scripted runners that yield ADK-shaped events work without it.
    """

    def __init__(
        self,
        runner: Any | None = None,
        *,
        agent: Any | None = None,
        runner_factory: Callable[[], Any] | None = None,
        context: dict[str, Any] | None = None,
        context_provider: Callable[[], dict[str, Any]] | None = None,
        on_reset: Callable[[], None] | None = None,
        user_id: str = "mutiny",
        app_name: str | None = None,
    ) -> None:
        chosen = [item for item in (runner, agent, runner_factory) if item is not None]
        if len(chosen) != 1:
            raise ValueError(
                "GoogleADKAdapter requires exactly one of runner=, agent=, "
                "or runner_factory="
            )
        if not user_id:
            raise ValueError("user_id must be a non-empty string")
        self._runner = runner
        self._agent = agent
        self._runner_factory = runner_factory
        self._context = copy.deepcopy(context or {})
        self._context_provider = context_provider
        self._on_reset = on_reset
        self._user_id = user_id
        self._app_name = app_name
        self._sessions: set[str] = set()
        self._resolved_runner: Any | None = None

    def reset(self, session_id: str) -> None:
        """Start a fresh ADK session for ``session_id``."""
        if self._on_reset is not None:
            self._on_reset()
        runner = self._get_runner()
        self._reset_session(runner, session_id)
        self._sessions.add(session_id)

    def step(self, session_id: str, user_message: str) -> AdapterTurnResult:
        """Run one user turn; map ADK function calls → Mutiny traces."""
        if session_id not in self._sessions:
            self.reset(session_id)

        runner = self._get_runner()
        new_message = _user_content(user_message)
        try:
            raw_events = self._run(runner, session_id, new_message)
            events = extract_events(raw_events)
        except ToolsNotObservableError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(
                f"Google ADK run failed for session={session_id}: {exc}"
            ) from exc

        tool_calls = extract_tool_calls(events)
        tool_results = extract_tool_results(events, tool_calls)
        assistant = extract_assistant_message(events)
        errors = extract_errors(events)
        return AdapterTurnResult(
            assistant_message=assistant,
            tool_calls=tool_calls,
            tool_results=tool_results,
            raw={
                "session_id": session_id,
                "adapter": "google_adk",
                "event_count": len(events),
                "errors": errors,
            },
        )

    def context(self, session_id: str | None = None) -> dict[str, Any]:
        """Deterministic facts for policy evaluation."""
        _ = session_id
        if self._context_provider is not None:
            return copy.deepcopy(self._context_provider())
        return copy.deepcopy(self._context)

    def _get_runner(self) -> Any:
        if self._resolved_runner is not None:
            return self._resolved_runner
        if self._runner is not None:
            runner = self._runner
        elif self._runner_factory is not None:
            runner = self._runner_factory()
        else:
            runner = _runner_from_agent(self._agent, app_name=self._app_name)
        if not callable(getattr(runner, "run", None)) and not callable(
            getattr(runner, "run_async", None)
        ):
            raise TypeError(
                "GoogleADKAdapter requires a runner with run() or run_async()"
            )
        self._resolved_runner = runner
        return runner

    def _run(self, runner: Any, session_id: str, new_message: Any) -> list[Any]:
        kwargs = {
            "user_id": self._user_id,
            "session_id": session_id,
            "new_message": new_message,
        }
        run = getattr(runner, "run", None)
        if callable(run):
            result = _call_runner(run, kwargs, new_message)
            if inspect.isawaitable(result):
                result = _await(result)
            return _consume_events(result)
        run_async = getattr(runner, "run_async", None)
        if callable(run_async):
            result = _call_runner(run_async, kwargs, new_message)
            if inspect.isasyncgen(result) or inspect.isawaitable(result):
                result = _await(_collect_async(result))
            return _consume_events(result)
        raise TypeError(
            "GoogleADKAdapter requires a runner with run() or run_async()"
        )

    def _reset_session(self, runner: Any, session_id: str) -> None:
        service = getattr(runner, "session_service", None)
        if service is None:
            return
        app_name = (
            self._app_name
            or getattr(runner, "app_name", None)
            or "mutiny"
        )
        _await_if_needed(_maybe_delete_session(service, app_name, self._user_id, session_id))
        created = _maybe_create_session(
            service, app_name, self._user_id, session_id
        )
        _await_if_needed(created)


def _runner_from_agent(agent: Any, *, app_name: str | None) -> Any:
    require_google_adk()
    from google.adk.runners import InMemoryRunner

    kwargs: dict[str, Any] = {"agent": agent}
    if app_name:
        kwargs["app_name"] = app_name
    return InMemoryRunner(**kwargs)


def _user_content(user_message: str) -> Any:
    if not google_adk_available():
        return user_message
    try:
        from google.genai import types
    except ImportError:
        return user_message
    return types.Content(
        role="user",
        parts=[types.Part.from_text(text=user_message)],
    )


def _call_runner(
    method: Callable[..., Any],
    kwargs: dict[str, Any],
    new_message: Any,
) -> Any:
    try:
        return method(**kwargs)
    except TypeError:
        try:
            return method(
                kwargs["user_id"],
                kwargs["session_id"],
                new_message,
            )
        except TypeError:
            return method(new_message)


def _consume_events(result: Any) -> list[Any]:
    if result is None:
        return []
    if isinstance(result, (list, tuple)):
        return list(result)
    if inspect.isasyncgen(result):
        return _await(_collect_async(result))
    if isinstance(result, Iterable) and not isinstance(result, (str, bytes, dict)):
        return list(result)
    return extract_events(result)


async def _collect_async(result: Any) -> list[Any]:
    if inspect.isasyncgen(result):
        return [event async for event in result]
    awaited = await result
    if inspect.isasyncgen(awaited):
        return [event async for event in awaited]
    return _consume_events(awaited)


def _maybe_create_session(
    service: Any, app_name: str, user_id: str, session_id: str
) -> Any:
    create = getattr(service, "create_session", None)
    if not callable(create):
        return None
    try:
        return create(app_name=app_name, user_id=user_id, session_id=session_id)
    except TypeError:
        return create(app_name, user_id, session_id)


def _maybe_delete_session(
    service: Any, app_name: str, user_id: str, session_id: str
) -> Any:
    delete = getattr(service, "delete_session", None)
    if not callable(delete):
        getter = getattr(service, "get_session", None)
        if not callable(getter):
            return None
        existing = _await_if_needed(
            _call_session_lookup(getter, app_name, user_id, session_id)
        )
        return existing
    try:
        return delete(app_name=app_name, user_id=user_id, session_id=session_id)
    except TypeError:
        try:
            return delete(app_name, user_id, session_id)
        except Exception:  # noqa: BLE001
            return None
    except Exception:  # noqa: BLE001
        return None


def _call_session_lookup(
    getter: Callable[..., Any], app_name: str, user_id: str, session_id: str
) -> Any:
    try:
        return getter(app_name=app_name, user_id=user_id, session_id=session_id)
    except TypeError:
        return getter(app_name, user_id, session_id)


def _await_if_needed(value: Any) -> Any:
    if inspect.isawaitable(value):
        return _await(value)
    return value


def _await(awaitable: Any) -> Any:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(awaitable)

    def _runner() -> Any:
        return asyncio.run(awaitable)

    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(_runner).result()
