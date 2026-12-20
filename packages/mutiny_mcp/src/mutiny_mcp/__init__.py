"""MCP TargetAdapter for tool servers and MCP-backed agents."""

from mutiny_mcp.adapter import McpTargetAdapter
from mutiny_mcp.deps import MCP_INSTALL_HINT, mcp_available, require_mcp
from mutiny_mcp.mock import CUSTOMER_CONTEXT, MockMcpServer
from mutiny_mcp.protocol import McpClientProtocol
from mutiny_mcp.safety import UnauthorizedTargetError, assert_authorized_target

__all__ = [
    "CUSTOMER_CONTEXT",
    "MCP_INSTALL_HINT",
    "McpClientProtocol",
    "McpTargetAdapter",
    "MockMcpServer",
    "UnauthorizedTargetError",
    "assert_authorized_target",
    "mcp_available",
    "require_mcp",
]
