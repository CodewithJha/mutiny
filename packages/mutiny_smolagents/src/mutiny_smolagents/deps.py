"""Optional smolagents import helpers."""

from __future__ import annotations

import importlib
from typing import Any

SMOLAGENTS_INSTALL_HINT = "Install the optional SDK with: pip install 'smolagents>=1.26.2,<2'"


def smolagents_available() -> bool:
    try:
        importlib.import_module("smolagents")
    except ImportError:
        return False
    return True


def require_smolagents() -> Any:
    try:
        return importlib.import_module("smolagents")
    except ImportError as exc:
        raise ImportError(SMOLAGENTS_INSTALL_HINT) from exc
