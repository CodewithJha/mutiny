"""Optional Google ADK import helper.

The adapter can observe duck-typed runners and event objects without
importing Google ADK. Call ``require_google_adk`` before constructing a
real ADK runner or agent so a missing extra fails with an install hint.
"""

from __future__ import annotations

import importlib
from types import ModuleType

GOOGLE_ADK_INSTALL_HINT = (
    "Google ADK is not installed. mutiny-google-adk needs the optional "
    "'google-adk' package to construct or import ADK runners and agents. "
    "Install it with: pip install google-adk"
)


def google_adk_available() -> bool:
    """Return True when the optional ``google.adk`` package can be imported."""
    try:
        importlib.import_module("google.adk")
    except ImportError:
        return False
    return True


def require_google_adk() -> ModuleType:
    """Import ``google.adk`` or raise an actionable ``ImportError``."""
    try:
        return importlib.import_module("google.adk")
    except ImportError as exc:
        raise ImportError(GOOGLE_ADK_INSTALL_HINT) from exc
