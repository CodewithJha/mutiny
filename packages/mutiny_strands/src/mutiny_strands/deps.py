"""Optional Strands Agents dependency checks and install hints."""

from __future__ import annotations

import importlib
from typing import Any

STRANDS_INSTALL_HINT = (
    "strands-agents is required to run real Strands agents. "
    "Install it with: pip install 'mutiny-strands[strands]' "
    "or pip install strands-agents"
)


def strands_available() -> bool:
    """Return True if the optional ``strands`` package can be imported."""
    try:
        importlib.import_module("strands")
        return True
    except ImportError:
        return False


def require_strands() -> Any:
    """Import ``strands`` or raise ImportError with an install hint."""
    try:
        return importlib.import_module("strands")
    except ImportError as exc:
        raise ImportError(STRANDS_INSTALL_HINT) from exc
