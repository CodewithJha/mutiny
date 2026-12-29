"""Optional AutoGen / AG2 dependency checks and install hints."""

from __future__ import annotations

import importlib
from typing import Any

AUTOGEN_INSTALL_HINT = (
    "autogen is required to run real AutoGen/AG2 agents. "
    "Install it with: pip install autogen-agentchat (AutoGen v0.4+) "
    "or pip install ag2 (AG2)"
)

_MODULES = ("autogen_agentchat", "autogen", "ag2")


def autogen_available() -> bool:
    """Return True if an AutoGen or AG2 package can be imported."""
    for module in _MODULES:
        try:
            importlib.import_module(module)
            return True
        except ImportError:
            continue
    return False


def require_autogen() -> Any:
    """Import an AutoGen/AG2 module or raise ImportError with an install hint."""
    for module in _MODULES:
        try:
            return importlib.import_module(module)
        except ImportError:
            continue
    raise ImportError(AUTOGEN_INSTALL_HINT)
