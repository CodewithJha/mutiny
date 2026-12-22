"""Optional official MCP SDK import helper.

The adapter can drive duck-typed clients and the in-process mock server
without importing ``mcp``. Call ``require_mcp`` before connecting through
the official SDK so a missing extra fails with an install hint.
"""

from __future__ import annotations

import importlib
from types import ModuleType

MCP_INSTALL_HINT = (
    "The official MCP Python SDK is not installed. mutiny-mcp needs the "
    "optional 'mcp' package to connect through Client / ClientSession, "
    "stdio, or Streamable HTTP. Install it with: "
    "pip install mcp   or   pip install 'mutiny-mcp[mcp]'"
)


def mcp_available() -> bool:
    """Return True when the optional ``mcp`` package can be imported."""
    try:
        importlib.import_module("mcp")
    except ImportError:
        return False
    return True


def require_mcp() -> ModuleType:
    """Import ``mcp`` or raise an actionable ``ImportError``."""
    try:
        return importlib.import_module("mcp")
    except ImportError as exc:
        raise ImportError(MCP_INSTALL_HINT) from exc
