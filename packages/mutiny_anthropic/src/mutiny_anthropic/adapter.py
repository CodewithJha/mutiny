"""AnthropicTargetAdapter — TargetAdapter for Anthropic tool-use agents."""

from __future__ import annotations

import asyncio
import copy
import inspect
import json
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from mutiny_core.adapter.port import TargetAdapter, ToolsNotObservableError
from mutiny_core.trace.models import AdapterTurnResult

from mutiny_anthropic.extract import (
    content_blocks,
    extract_turn,
    messages_from_payload,
    parse_tool_input,
    serialize_content,
)

_INSTALL_HINT = (
    "The anthropic package is required to create a live Anthropic client. "
    "Install it with: pip install 'mutiny-anthropic[anthropic]' "
    "or pip install anthropic"
)


def load_anthropic() -> Any:
    """Import the optional Anthropic SDK or raise a clear install hint."""
    try:
        import anthropic
    except ImportError as exc:
        raise ImportError(_INSTALL_HINT) from exc
    return anthropic


class AnthropicTargetAdapter(TargetAdapter):
    """Drive an Anthropic tool-use loop or callable agent and observe tools.

    Framework-specific imports stay inside this package. Core only sees
    ``TargetAdapter`` / ``AdapterTurnResult``.
    """

    def __init__(
        self,
        agent: Callable[..., Any] | None = None,
        *,
        client: Any | None = None,
        model: str = "claude-sonnet-4-5",
        max_tokens: int = 1024,
        system: str | None = None,
        tools: list[dict[str, Any]] | None = None,
        tool_handlers: Mapping[str, Callable[..., Any]] | None = None,
        context: dict[str, Any] | None = None,
        context_provider: Callable[[], dict[str, Any]] | None = None,
        on_reset: Callable[[], None] | None = None,
        max_tool_rounds: int = 10,
    ) -> None:
        if agent is None and client is None:
            raise ValueError("AnthropicTargetAdapter requires agent= or client=")
        if max_tool_rounds < 1:
            raise ValueError("max_tool_rounds must be positive")
        self._agent = agent
        self._client = client
        self._model = model
        self._max_tokens = max_tokens
        self._system = system
        self._tools = list(tools or [])
        self._tool_handlers = dict(tool_handlers or {})
        self._context = copy.deepcopy(context or {})
        self._context_provider = context_provider
        self._on_reset = on_reset
        self._max_tool_rounds = max_tool_rounds
        self._sessions: dict[str, list[Any]] = {}

    def reset(self, session_id: str) -> None:
        if self._on_reset is not None:
            self._on_reset()
        self._sessions[session_id] = []

    def step(self, session_id: str, user_message: str) -> AdapterTurnResult:
        if session_id not in self._sessions:
            self.reset(session_id)
        history = self._sessions[session_id]
        if self._agent is not None:
            produced = self._run_callable(session_id, user_message, history)
        else:
            produced = self._run_client_loop(user_message, history)

        turn = extract_turn(produced)
        history.append({"role": "user", "content": user_message})
        history.extend(_history_message(item) for item in produced)
        return AdapterTurnResult(
            assistant_message=turn.assistant_message,
            tool_calls=turn.tool_calls,
            tool_results=turn.tool_results,
            raw={
                "session_id": session_id,
                "adapter": "anthropic",
                "message_count": turn.raw.get("message_count"),
            },
        )

    def context(self, session_id: str | None = None) -> dict[str, Any]:
        _ = session_id
        facts = self._context_provider() if self._context_provider else self._context
        return copy.deepcopy(facts)

    def _run_callable(
        self,
        session_id: str,
        user_message: str,
        history: list[Any],
    ) -> list[Any]:
        assert self._agent is not None
        result = _invoke_agent(
            self._agent,
            user_message,
            history=copy.deepcopy(history),
            session_id=session_id,
        )
        if inspect.isawaitable(result):
            result = _await(result)
        return messages_from_payload(result)

    def _run_client_loop(self, user_message: str, history: list[Any]) -> list[Any]:
        if self._client is None or not hasattr(self._client, "messages"):
            raise ToolsNotObservableError(
                "Anthropic client does not expose messages.create"
            )
        produced: list[Any] = []
        request_messages = copy.deepcopy(history) + [
            {"role": "user", "content": user_message}
        ]
        response = self._create_message(request_messages)
        produced.append(_message_from_response(response))

        rounds = 0
        while _get(response, "stop_reason") == "tool_use":
            rounds += 1
            if rounds > self._max_tool_rounds:
                raise RuntimeError(
                    f"Anthropic tool-use loop exceeded max_tool_rounds="
                    f"{self._max_tool_rounds}"
                )
            tool_uses = [
                block
                for block in content_blocks(response)
                if _get(block, "type") == "tool_use"
            ]
            if not tool_uses:
                raise ToolsNotObservableError(
                    "Anthropic stop_reason is tool_use but no tool_use blocks "
                    "were present"
                )
            result_blocks = [self._execute_tool(block) for block in tool_uses]
            result_message = {"role": "user", "content": result_blocks}
            produced.append(result_message)
            request_messages.append(
                {
                    "role": "assistant",
                    "content": serialize_content(_get(response, "content")),
                }
            )
            request_messages.append(result_message)
            response = self._create_message(request_messages)
            produced.append(_message_from_response(response))
        return produced

    def _create_message(self, messages: list[Any]) -> Any:
        kwargs: dict[str, Any] = {
            "model": self._model,
            "max_tokens": self._max_tokens,
            "messages": messages,
        }
        if self._system is not None:
            kwargs["system"] = self._system
        if self._tools:
            kwargs["tools"] = self._tools
        try:
            return self._client.messages.create(**kwargs)
        except ToolsNotObservableError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"Anthropic messages.create failed: {exc}") from exc

    def _execute_tool(self, block: Any) -> dict[str, Any]:
        name = _get(block, "name")
        call_id = _get(block, "id")
        arguments = parse_tool_input(_get(block, "input"))
        handler = self._tool_handlers.get(str(name)) if name else None
        is_error = False
        if handler is None:
            output: Any = {"error": f"no handler registered for tool {name!r}"}
            is_error = True
        else:
            try:
                output = _call_handler(handler, arguments)
            except Exception as exc:  # noqa: BLE001
                output = {"error": str(exc)}
                is_error = True
        payload: dict[str, Any] = {
            "type": "tool_result",
            "tool_use_id": call_id,
            "content": _tool_result_content(output),
        }
        if is_error:
            payload["is_error"] = True
        return payload


def _invoke_agent(
    agent: Callable[..., Any],
    user_message: str,
    *,
    history: list[Any],
    session_id: str,
) -> Any:
    try:
        signature = inspect.signature(agent)
    except (TypeError, ValueError):
        return agent(user_message)
    params = signature.parameters
    accepts_var_kw = any(
        param.kind == inspect.Parameter.VAR_KEYWORD for param in params.values()
    )
    kwargs: dict[str, Any] = {}
    if accepts_var_kw or "history" in params:
        kwargs["history"] = history
    if accepts_var_kw or "session_id" in params:
        kwargs["session_id"] = session_id
    if kwargs:
        return agent(user_message, **kwargs)
    return agent(user_message)


def _call_handler(handler: Callable[..., Any], arguments: dict[str, Any]) -> Any:
    try:
        signature = inspect.signature(handler)
    except (TypeError, ValueError):
        return handler(**arguments)
    params = signature.parameters
    if any(param.kind == inspect.Parameter.VAR_KEYWORD for param in params.values()):
        return handler(**arguments)
    positional = [
        param
        for param in params.values()
        if param.kind
        in (
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
        )
    ]
    if len(positional) == 1 and positional[0].name not in arguments:
        return handler(arguments)
    return handler(**arguments)


def _history_message(message: Any) -> dict[str, Any]:
    role = _get(message, "role") or "assistant"
    content = copy.deepcopy(serialize_content(_get(message, "content")))
    return {"role": str(role), "content": content}


def _message_from_response(response: Any) -> dict[str, Any]:
    if _get(response, "content") is None and _get(response, "role") is None:
        raise ToolsNotObservableError(
            "Anthropic messages.create result does not expose content blocks"
        )
    return {
        "role": _get(response, "role") or "assistant",
        "content": serialize_content(_get(response, "content")),
    }


def _tool_result_content(output: Any) -> str:
    if isinstance(output, str):
        return output
    try:
        return json.dumps(output)
    except TypeError:
        return str(output)


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _await(awaitable: Any) -> Any:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(awaitable)

    def _runner() -> Any:
        return asyncio.run(awaitable)

    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(_runner).result()
