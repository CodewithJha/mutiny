"""Optional LangGraph import helper.

The adapter can observe duck-typed runnables and message objects without
importing LangGraph. Call ``require_langgraph`` before constructing a real
compiled graph so a missing extra fails with an install hint.
"""

from __future__ import annotations

import importlib
from types import ModuleType

_INSTALL_HINT = (
    "LangGraph is not installed. mutiny-langgraph needs the optional "
    "'langgraph' package to compile or import LangGraph graphs. Install it "
    "with: pip install langgraph   or   pip install 'mutiny-langgraph[langgraph]'"
)


def require_langgraph() -> ModuleType:
    """Import ``langgraph`` or raise an actionable ``ImportError``."""
    try:
        return importlib.import_module("langgraph")
    except ImportError as exc:
        raise ImportError(_INSTALL_HINT) from exc
