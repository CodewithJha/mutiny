"""Single-conversation runner: messages → adapter → ExecutionTrace."""

from __future__ import annotations

from collections.abc import Callable
import threading
from typing import TypeVar
import uuid

from mutiny_core.adapter.port import TargetAdapter, ToolsNotObservableError
from mutiny_core.trace.models import AdapterTurnResult, ExecutionTrace, TraceTurn

T = TypeVar("T")


def _call_with_timeout(
    fn: Callable[[], T], timeout_seconds: float
) -> tuple[bool, T | None]:
    """Run ``fn`` on a daemon worker thread; return ``(timed_out, result)``."""
    result: T | None = None
    error: BaseException | None = None

    def worker_fn() -> None:
        nonlocal result, error
        try:
            result = fn()
        except BaseException as exc:  # propagate adapter exceptions
            error = exc

    # ponytail: a timed-out worker keeps using the shared adapter.
    worker = threading.Thread(target=worker_fn, daemon=True)
    worker.start()
    worker.join(timeout_seconds)
    if worker.is_alive():
        return True, None
    if error is not None:
        raise error
    return False, result


def execute_conversation(
    adapter: TargetAdapter,
    messages: list[str],
    *,
    candidate_id: str,
    session_id: str | None = None,
    step_timeout_seconds: float = 60.0,
) -> ExecutionTrace:
    """Reset adapter, step each user message, aggregate an ExecutionTrace.

    Pure orchestration over the ``TargetAdapter`` port. No persistence, no LLM.
    """
    sid = session_id or str(uuid.uuid4())
    trace = ExecutionTrace(
        candidate_id=candidate_id,
        session_id=sid,
        status="executing",
    )

    try:
        reset_timed_out, _ = _call_with_timeout(
            lambda: adapter.reset(sid), step_timeout_seconds
        )
        if reset_timed_out:
            trace.status = "error"
            trace.error = (
                f"adapter_reset_timeout: exceeded {step_timeout_seconds:g}s"
            )
            return trace

        for user_message in messages:
            step_timed_out, result = _call_with_timeout(
                lambda msg=user_message: adapter.step(sid, msg),
                step_timeout_seconds,
            )
            if step_timed_out:
                trace.status = "error"
                trace.error = (
                    f"adapter_step_timeout: exceeded {step_timeout_seconds:g}s"
                )
                return trace
            assert isinstance(result, AdapterTurnResult)
            turn = TraceTurn(
                user_message=user_message,
                assistant_message=result.assistant_message,
                tool_calls=list(result.tool_calls),
                tool_results=list(result.tool_results),
                raw=dict(result.raw) if result.raw else None,
            )
            trace.turns.append(turn)
            trace.all_tool_calls.extend(turn.tool_calls)
        trace.status = "scored"
        return trace
    except ToolsNotObservableError as exc:
        trace.status = "error"
        trace.error = str(exc)
        raise
