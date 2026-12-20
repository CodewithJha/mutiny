"""PydanticAI import helper for the Mutiny adapter package.

``pydantic-ai-slim`` is a required dependency of ``mutiny-pydantic-ai``. Call
``require_pydantic_ai`` when constructing agents so a missing install fails
with an actionable ``ImportError``.
"""

from __future__ import annotations

import importlib
from types import ModuleType

PYDANTIC_AI_INSTALL_HINT = (
    "PydanticAI is not installed. mutiny-pydantic-ai needs pydantic-ai-slim. "
    "Install it with: pip install 'pydantic-ai-slim>=2.61.0,<3'   or   "
    "pip install mutiny-pydantic-ai"
)


def pydantic_ai_available() -> bool:
    """Return True when the PydanticAI SDK can be imported."""
    try:
        importlib.import_module("pydantic_ai")
    except ImportError:
        return False
    return True


def require_pydantic_ai() -> ModuleType:
    """Import ``pydantic_ai`` or raise an actionable ``ImportError``."""
    try:
        return importlib.import_module("pydantic_ai")
    except ImportError as exc:
        raise ImportError(PYDANTIC_AI_INSTALL_HINT) from exc
