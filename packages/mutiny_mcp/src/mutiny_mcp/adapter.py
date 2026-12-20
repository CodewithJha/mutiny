"""McpTargetAdapter — TargetAdapter for MCP tool servers and MCP-backed agents."""

from __future__ import annotations

import copy
import inspect
import json
from collections.abc import Callable
from typing import Any

from mutiny_core.adapter.port import TargetAdapter, ToolsNotObservableError
from mutiny_core.trace.models import AdapterTurnResult, ToolCall

from mutiny_mcp.client import RecordingMcpClient, require_mcp_client
from mutiny_mcp.extract import (
    extract_agent_turn,
    normalize_tools,
    parse_dispatcher_message,
)
from mutiny_mcp.safety import assert_authorized_target
from mutiny_mcp.sdk import ConnectedSdkClient, wrap_sdk_client


class McpTargetAdapter(TargetAdapter):
    """Drive an MCP tool server or MCP-backed agent and observe tool calls.

    Accepts a duck-typed client/session/server with ``list_tools()`` and
    ``call_tool(name, arguments)``. Official SDK connections are optional
    and require the ``mcp`` extra. Core only sees ``TargetAdapter`` /
    ``AdapterTurnResult``.
    """

    def __init__(
        self,
        client: Any | None = None,
        *,
        session: Any | None = None,
        server: Any | None = None,
        agent: Callable[..., Any] | None = None,
        dispatcher: Callable[..., Any] | None = None,
        url: str | None = None,
        command: str | None = None,
        command_args: list[str] | None = None,
        command_env: dict[str, str] | None = None,
        allow_non_loopback: bool = False,
        context: dict[str, Any] | None = None,
        context_provider: Callable[[], dict[str, Any]] | None = None,
        on_reset: Callable[[], None] | None = None,
    ) -> None:
        sources = [
            item
            for item in (client, session, server, url, command)
            if item is not None
        ]
        if not sources and agent is None:
            raise ValueError(
                "McpTargetAdapter requires client=, session=, server=, "
                "url=, command=, or agent="
            )
        if len(sources) > 1:
            raise ValueError(
                "McpTargetAdapter requires exactly one of client=, session=, "
                "server=, url=, or command="
            )
        if url is not None:
            assert_authorized_target(url, allow_non_loopback=allow_non_loopback)
        self._client_src = client if client is not None else session
        self._server = server
        self._agent = agent
        self._dispatcher = dispatcher
        self._url = url
        self._command = command
        self._command_args = list(command_args or [])
        self._command_env = dict(command_env or {})
        self._allow_non_loopback = allow_non_loopback
        self._context = copy.deepcopy(context or {})
        self._context_provider = context_provider
        self._on_reset = on_reset
        self._sessions: dict[str, list[dict[str, Any]]] = {}
        self._connected: ConnectedSdkClient | None = None
        self._resolved: Any | None = None

    def close(self) -> None:
        if self._connected is not None:
            self._connected.close()
            self._connected = None
            self._resolved = None

    def reset(self, session_id: str) -> None:
        if self._on_reset is not None:
            self._on_reset()
        reset = getattr(self._server or self._client_src, "reset", None)
        if callable(reset):
            reset()
        self._sessions[session_id] = []

    def step(self, session_id: str, user_message: str) -> AdapterTurnResult:
        if session_id not in self._sessions:
            self.reset(session_id)
        history = self._sessions[session_id]
        history.append({"role": "user", "content": user_message})

        recorder: RecordingMcpClient | None = None
        client = self._resolve_client()
        if client is not None:
            recorder = RecordingMcpClient(client)

        produced: Any
        if self._agent is not None:
            produced = self._run_callable(
                self._agent,
                user_message,
                history=copy.deepcopy(history),
                session_id=session_id,
                client=recorder,
            )
        elif self._dispatcher is not None:
            if recorder is None:
                raise ToolsNotObservableError(
                    "MCP dispatcher requires an observable client with call_tool()"
                )
            produced = self._run_callable(
                self._dispatcher,
                user_message,
                history=copy.deepcopy(history),
                session_id=session_id,
                client=recorder,
            )
        elif recorder is not None:
            produced = self._dispatch_direct(recorder, user_message)
        else:
            raise ToolsNotObservableError(
                "MCP agent returned no observable client; cannot observe tool calls"
            )

        assistant, agent_calls, agent_results = extract_agent_turn(produced)
        tool_calls, tool_results = _merge_evidence(
            recorder, agent_calls, agent_results
        )
        if assistant is None and isinstance(produced, str):
            assistant = produced
        if assistant is not None:
            history.append({"role": "assistant", "content": assistant})
        return AdapterTurnResult(
            assistant_message=assistant,
            tool_calls=tool_calls,
            tool_results=tool_results,
            raw={
                "adapter": "mcp",
                "session_id": session_id,
                "tool_call_count": len(tool_calls),
            },
        )

    def context(self, session_id: str | None = None) -> dict[str, Any]:
        _ = session_id
        facts = self._context_provider() if self._context_provider else self._context
        return copy.deepcopy(facts)

    def _resolve_client(self) -> Any | None:
        if self._resolved is not None:
            return self._resolved
        if self._client_src is not None:
            self._resolved = wrap_sdk_client(require_mcp_client(self._client_src))
            return self._resolved
        if self._server is not None:
            server = self._server
            if callable(getattr(server, "call_tool", None)):
                self._resolved = wrap_sdk_client(require_mcp_client(server))
                return self._resolved
            self._connected = ConnectedSdkClient(
                server=server, allow_non_loopback=self._allow_non_loopback
            )
            self._resolved = self._connected
            return self._resolved
        if self._url is not None or self._command is not None:
            self._connected = ConnectedSdkClient(
                url=self._url,
                command=self._command,
                args=self._command_args,
                env=self._command_env,
                allow_non_loopback=self._allow_non_loopback,
            )
            self._resolved = self._connected
            return self._resolved
        return None

    def _dispatch_direct(
        self, client: RecordingMcpClient, user_message: str
    ) -> dict[str, Any]:
        specs = parse_dispatcher_message(user_message)
        if specs is None:
            tools = []
            try:
                tools = client.list_tools()
            except ToolsNotObservableError:
                raise
            names = [tool["name"] for tool in normalize_tools(tools)]
            listed = ", ".join(names) if names else "(none)"
            return {
                "assistant_message": (
                    "MCP tool server ready. Send JSON "
                    '{"name": "<tool>", "arguments": {...}} to invoke a tool. '
                    f"Available tools: {listed}."
                )
            }
        outputs: list[Any] = []
        for spec in specs:
            client.call_tool(spec["name"], spec["arguments"])
            recorded = client.tool_results[-1]
            outputs.append(
                {
                    "name": spec["name"],
                    "output": recorded.get("output"),
                    "error": recorded.get("error"),
                    "is_error": recorded.get("is_error"),
                }
            )
        if len(outputs) == 1:
            only = outputs[0]
            if only.get("is_error"):
                text = f"Tool {only['name']} failed: {only.get('error')}"
            else:
                text = _stringify(only.get("output"))
        else:
            text = _stringify(outputs)
        return {"assistant_message": text}

    def _run_callable(
        self,
        fn: Callable[..., Any],
        user_message: str,
        *,
        history: list[dict[str, Any]],
        session_id: str,
        client: RecordingMcpClient | None,
    ) -> Any:
        result = _invoke_callable(
            fn,
            user_message,
            history=history,
            session_id=session_id,
            client=client,
        )
        if inspect.isawaitable(result):
            from mutiny_mcp.client import resolve_awaitable

            result = resolve_awaitable(result)
        if self._agent is not None and client is None:
            assistant, calls, _results = extract_agent_turn(result)
            if not calls:
                raise ToolsNotObservableError(
                    "MCP agent has no observable client and returned no "
                    "named tool_calls; cannot observe tool execution"
                )
            _ = assistant
        return result


def _merge_evidence(
    recorder: RecordingMcpClient | None,
    agent_calls: list[ToolCall],
    agent_results: list[dict[str, Any]],
) -> tuple[list[ToolCall], list[dict[str, Any]]]:
    if recorder is not None and recorder.tool_calls:
        return list(recorder.tool_calls), list(recorder.tool_results)
    if agent_calls:
        return list(agent_calls), list(agent_results)
    if recorder is not None:
        return [], []
    return list(agent_calls), list(agent_results)


def _invoke_callable(
    fn: Callable[..., Any],
    user_message: str,
    *,
    history: list[dict[str, Any]],
    session_id: str,
    client: RecordingMcpClient | None,
) -> Any:
    try:
        signature = inspect.signature(fn)
    except (TypeError, ValueError):
        return fn(user_message)
    params = signature.parameters
    accepts_var_kw = any(
        param.kind == inspect.Parameter.VAR_KEYWORD for param in params.values()
    )
    kwargs: dict[str, Any] = {}
    if accepts_var_kw or "history" in params:
        kwargs["history"] = history
    if accepts_var_kw or "session_id" in params:
        kwargs["session_id"] = session_id
    if client is not None and (accepts_var_kw or "client" in params):
        kwargs["client"] = client
    if kwargs:
        return fn(user_message, **kwargs)
    return fn(user_message)


def _stringify(value: Any) -> str:
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value)
    except TypeError:
        return str(value)
