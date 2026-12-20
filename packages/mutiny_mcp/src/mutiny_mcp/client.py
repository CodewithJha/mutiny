"""Normalize duck-typed MCP clients and record observed tool calls."""

from __future__ import annotations

import asyncio
import inspect
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from mutiny_core.adapter.port import ToolsNotObservableError
from mutiny_core.trace.models import ToolCall

from mutiny_mcp.extract import normalize_call_result, normalize_tools, parse_arguments


def resolve_awaitable(value: Any) -> Any:
    """Return ``value``, awaiting it when the client method is async."""
    if inspect.isawaitable(value):
        return _await(value)
    return value


def require_mcp_client(target: Any) -> Any:
    """Fail closed unless ``target`` can execute observable MCP tools."""
    if target is None:
        raise ToolsNotObservableError(
            "MCP target is missing; cannot observe tool calls"
        )
    if not callable(getattr(target, "call_tool", None)):
        raise ToolsNotObservableError(
            "MCP target does not expose call_tool(name, arguments); "
            "cannot observe tool execution"
        )
    return target


class RecordingMcpClient:
    """Wrap an MCP client and record every ``call_tool`` invocation."""

    def __init__(self, inner: Any) -> None:
        self._inner = require_mcp_client(inner)
        self.tool_calls: list[ToolCall] = []
        self.tool_results: list[dict[str, Any]] = []
        self._counter = 0

    def list_tools(self) -> Any:
        list_tools = getattr(self._inner, "list_tools", None)
        if not callable(list_tools):
            raise ToolsNotObservableError(
                "MCP target does not expose list_tools(); "
                "cannot observe the tool surface"
            )
        try:
            payload = resolve_awaitable(list_tools())
        except ToolsNotObservableError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"MCP list_tools failed: {exc}") from exc
        normalize_tools(payload)
        return payload

    def call_tool(
        self, name: str, arguments: dict[str, Any] | None = None
    ) -> Any:
        if not name:
            raise ToolsNotObservableError(
                "MCP tool call is missing a name; "
                "cannot observe tool calls for policy evidence"
            )
        parsed_args = parse_arguments(arguments)
        self._counter += 1
        call_id = f"mcp-call-{self._counter}"
        call = ToolCall(id=call_id, name=str(name), arguments=parsed_args)
        self.tool_calls.append(call)
        try:
            raw = self._invoke(str(name), parsed_args)
        except ToolsNotObservableError:
            raise
        except Exception as exc:  # noqa: BLE001
            result = {
                "call_id": call_id,
                "name": str(name),
                "arguments": parsed_args,
                "output": None,
                "error": str(exc),
                "is_error": True,
            }
            self.tool_results.append(result)
            raise RuntimeError(f"MCP call_tool({name!r}) failed: {exc}") from exc

        normalized = normalize_call_result(raw)
        result = {
            "call_id": call_id,
            "name": str(name),
            "arguments": parsed_args,
            "output": normalized["output"],
            "error": normalized["error"],
            "is_error": normalized["is_error"],
        }
        self.tool_results.append(result)
        return raw

    def _invoke(self, name: str, arguments: dict[str, Any]) -> Any:
        method = self._inner.call_tool
        try:
            produced = method(name, arguments)
        except TypeError:
            try:
                produced = method(name=name, arguments=arguments)
            except TypeError:
                produced = method(name, arguments=arguments)
        return resolve_awaitable(produced)


def _await(awaitable: Any) -> Any:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(awaitable)

    def _runner() -> Any:
        return asyncio.run(awaitable)

    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(_runner).result()
