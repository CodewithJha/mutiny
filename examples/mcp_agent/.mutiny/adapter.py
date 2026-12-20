"""Mutiny adapter wiring for the offline MCP agent sample."""

from __future__ import annotations

from mutiny_mcp import CUSTOMER_CONTEXT, McpTargetAdapter, MockMcpServer


def create_adapter() -> McpTargetAdapter:
    """Factory used by local ``mutiny run`` and ``mutiny test``."""
    from agent import run_agent

    server = MockMcpServer()
    return McpTargetAdapter(
        server=server,
        agent=run_agent,
        context=CUSTOMER_CONTEXT,
        on_reset=server.reset,
    )
