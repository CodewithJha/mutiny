"""Lightweight MCP client protocol used by the adapter.

Any object with ``list_tools()`` and ``call_tool(name, arguments)`` can
drive Mutiny. Methods may be sync or async. Official SDK sessions are
normalized onto this protocol by ``normalize_client``.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class McpClientProtocol(Protocol):
    """Minimal MCP tool-dispatcher / client surface."""

    def list_tools(self) -> Any:
        """Return available tools (list, mapping, or SDK ListToolsResult)."""

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> Any:
        """Invoke one tool and return its result payload."""
