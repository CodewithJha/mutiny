"""Observe local PydanticAI function-tool executions through SDK events."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from typing import Any

from pydantic_ai import Agent, DeferredToolRequests
from pydantic_ai.messages import (
    FunctionToolCallEvent,
    FunctionToolResultEvent,
    ModelMessage,
    ModelRequest,
    ModelResponse,
    NativeToolCallPart,
    OutputToolCallEvent,
    RetryPromptPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.usage import UsageLimits
from pydantic_core import to_jsonable_python

from mutiny_core.adapter import TargetAdapter, ToolsNotObservableError
from mutiny_core.trace import AdapterTurnResult, ToolCall

_EXECUTED_RETURN_OUTCOMES = frozenset({"success", "failed"})


class PydanticAIAdapter(TargetAdapter):
    """Run an Agent locally, retaining separate message history per session.

    Only validated function-tool calls are evidence. Output tools, rejected
    arguments, and skipped calls are not executed function tools. Provider-side
    built-in tools are unsupported and fail closed rather than hiding evidence.
    """

    def __init__(
        self,
        agent: Agent[Any, Any] | None = None,
        *,
        agent_factory: Callable[[], Agent[Any, Any]] | None = None,
        deps: Any = None,
        context: dict[str, Any] | None = None,
        context_provider: Callable[[], dict[str, Any]] | None = None,
        on_reset: Callable[[], None] | None = None,
        request_limit: int = 10,
    ) -> None:
        if agent is None and agent_factory is None:
            raise TypeError(
                "PydanticAIAdapter requires a PydanticAI Agent or agent_factory="
            )
        if agent is not None and agent_factory is not None:
            raise TypeError("PydanticAIAdapter accepts agent= or agent_factory=, not both")
        if agent is not None and not isinstance(agent, Agent):
            raise TypeError("PydanticAIAdapter requires a PydanticAI Agent")
        if request_limit < 1:
            raise ValueError("request_limit must be positive")
        self._agent = agent
        self._agent_factory = agent_factory
        self._resolved_agent: Agent[Any, Any] | None = None
        self._deps = deps
        self._context = copy.deepcopy(context or {})
        self._context_provider = context_provider
        self._on_reset = on_reset
        self._request_limit = request_limit
        self._sessions: dict[str, list[ModelMessage]] = {}

    def reset(self, session_id: str) -> None:
        _require_session_id(session_id)
        if self._on_reset is not None:
            self._on_reset()
        self._sessions[session_id] = []

    def step(self, session_id: str, user_message: str) -> AdapterTurnResult:
        _require_session_id(session_id)
        if session_id not in self._sessions:
            self.reset(session_id)
        agent = self._get_agent()
        calls: list[ToolCall] = []
        outputs: list[dict[str, Any]] = []
        observed_call_ids: set[str] = set()
        observed = False

        async def observe(_context: Any, events: Any) -> None:
            nonlocal observed
            async for event in events:
                if isinstance(event, (FunctionToolCallEvent, OutputToolCallEvent)):
                    observed_call_ids.add(event.tool_call_id)
                if (
                    isinstance(event, FunctionToolCallEvent)
                    and event.args_valid is True
                ):
                    calls.append(_tool_call_from_part(event.part))
                elif isinstance(event, FunctionToolResultEvent):
                    # Skipped/invalid calls have results too; pair only actual calls.
                    if any(call.id == event.tool_call_id for call in calls):
                        outputs.append(
                            {
                                "call_id": event.tool_call_id,
                                "output": to_jsonable_python(event.part.content),
                            }
                        )
            observed = True

        run_kwargs: dict[str, Any] = {
            "message_history": copy.deepcopy(self._sessions[session_id]),
            "deps": self._deps,
            "usage_limits": UsageLimits(request_limit=self._request_limit),
        }
        try:
            result = agent.run_sync(
                user_message,
                event_stream_handler=observe,
                **run_kwargs,
            )
        except ToolsNotObservableError:
            raise
        except Exception as exc:
            if _streaming_unsupported(exc) and not calls:
                result = agent.run_sync(user_message, **run_kwargs)
                messages = _require_messages(result)
                calls, outputs, observed_call_ids = _evidence_from_messages(messages)
                observed = True
            else:
                raise

        if not observed or not callable(getattr(result, "new_messages", None)):
            raise ToolsNotObservableError(
                "PydanticAI run did not expose tool observation"
            )
        messages = result.new_messages()
        _fail_closed_unsupported(result, messages, observed_call_ids, calls, outputs)
        turn = AdapterTurnResult(
            assistant_message=_assistant_message(result.output),
            tool_calls=calls,
            tool_results=outputs,
            raw={"adapter": "pydantic_ai", "session_id": session_id},
        )
        self._sessions[session_id].extend(copy.deepcopy(messages))
        return turn

    def context(self, session_id: str | None = None) -> dict[str, Any]:
        _ = session_id
        facts = self._context_provider() if self._context_provider else self._context
        return copy.deepcopy(facts)

    def _get_agent(self) -> Agent[Any, Any]:
        if self._resolved_agent is not None:
            return self._resolved_agent
        if self._agent is not None:
            agent = self._agent
        else:
            assert self._agent_factory is not None
            agent = self._agent_factory()
        if not isinstance(agent, Agent):
            raise TypeError("PydanticAIAdapter requires a PydanticAI Agent")
        self._resolved_agent = agent
        return agent


def _require_session_id(session_id: str) -> None:
    if not isinstance(session_id, str) or not session_id.strip():
        raise ValueError("session_id must be a non-empty string")


def _require_messages(result: Any) -> list[ModelMessage]:
    if not callable(getattr(result, "new_messages", None)):
        raise ToolsNotObservableError(
            "PydanticAI run did not expose tool observation"
        )
    return list(result.new_messages())


def _streaming_unsupported(exc: BaseException) -> bool:
    text = str(exc).lower()
    return "stream_function" in text or "streamed requests" in text


def _tool_call_from_part(part: ToolCallPart) -> ToolCall:
    if not part.tool_call_id or not part.tool_name:
        raise ToolsNotObservableError("PydanticAI tool identity is missing")
    return ToolCall(
        id=part.tool_call_id,
        name=part.tool_name,
        arguments=_tool_arguments(part),
    )


def _tool_arguments(part: ToolCallPart) -> dict[str, Any]:
    try:
        parsed = part.args_as_dict()
    except Exception:
        parsed = part.args
    if parsed is None:
        return {}
    if isinstance(parsed, dict):
        return dict(parsed)
    if isinstance(parsed, str):
        try:
            loaded = json.loads(parsed)
        except json.JSONDecodeError as exc:
            raise ToolsNotObservableError(
                "PydanticAI tool arguments are not valid JSON"
            ) from exc
        if isinstance(loaded, dict):
            return loaded
        raise ToolsNotObservableError(
            "PydanticAI tool arguments must be a JSON object"
        )
    raise ToolsNotObservableError("PydanticAI tool arguments must be a mapping")


def _assistant_message(output: Any) -> str | None:
    if output is None:
        return None
    return str(output)


def _fail_closed_unsupported(
    result: Any,
    messages: list[ModelMessage],
    observed_call_ids: set[str],
    calls: list[ToolCall],
    outputs: list[dict[str, Any]],
) -> None:
    if isinstance(result.output, DeferredToolRequests):
        raise ToolsNotObservableError(
            "PydanticAI deferred tools require external execution"
        )
    if any(
        isinstance(part, NativeToolCallPart)
        for msg in messages
        for part in getattr(msg, "parts", ())
    ):
        raise ToolsNotObservableError(
            "PydanticAI provider-side built-in tools are unsupported"
        )
    if any(
        isinstance(part, ToolCallPart)
        and part.tool_call_id not in observed_call_ids
        for msg in messages
        for part in getattr(msg, "parts", ())
    ):
        raise ToolsNotObservableError(
            "PydanticAI tool call is missing its observation event"
        )
    if any(not any(out["call_id"] == call.id for out in outputs) for call in calls):
        raise ToolsNotObservableError(
            "PydanticAI tool call has no observable result"
        )


def _evidence_from_messages(
    messages: list[ModelMessage],
) -> tuple[list[ToolCall], list[dict[str, Any]], set[str]]:
    """Rebuild executed function-tool evidence from a non-streamed run."""
    pending: dict[str, ToolCall] = {}
    skipped_ids: set[str] = set()
    calls: list[ToolCall] = []
    outputs: list[dict[str, Any]] = []
    observed_ids: set[str] = set()

    for message in messages:
        if isinstance(message, ModelResponse):
            for part in message.parts:
                if isinstance(part, NativeToolCallPart):
                    raise ToolsNotObservableError(
                        "PydanticAI provider-side built-in tools are unsupported"
                    )
                if isinstance(part, ToolCallPart) and part.tool_call_id:
                    observed_ids.add(part.tool_call_id)
                    pending[part.tool_call_id] = _tool_call_from_part(part)
        elif isinstance(message, ModelRequest):
            for part in message.parts:
                if isinstance(part, RetryPromptPart) and part.tool_call_id:
                    skipped_ids.add(part.tool_call_id)
                    pending.pop(part.tool_call_id, None)
                    observed_ids.add(part.tool_call_id)
                elif isinstance(part, ToolReturnPart) and part.tool_call_id:
                    observed_ids.add(part.tool_call_id)
                    call = pending.pop(part.tool_call_id, None)
                    if call is None:
                        continue
                    if part.outcome not in _EXECUTED_RETURN_OUTCOMES:
                        skipped_ids.add(part.tool_call_id)
                        continue
                    calls.append(call)
                    outputs.append(
                        {
                            "call_id": part.tool_call_id,
                            "output": to_jsonable_python(part.content),
                        }
                    )

    leftover = [call_id for call_id in pending if call_id not in skipped_ids]
    if leftover:
        raise ToolsNotObservableError(
            "PydanticAI tool call has no observable result"
        )
    return calls, outputs, observed_ids
