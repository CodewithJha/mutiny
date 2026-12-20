"""Optional LlamaIndex dependency checks and install hints."""

from __future__ import annotations

import importlib
from typing import Any

LLAMAINDEX_INSTALL_HINT = (
    "llama-index-core is required to run real LlamaIndex agents. "
    "Install it with: pip install llama-index-core"
)


def llamaindex_available() -> bool:
    """Return True if ``llama_index.core`` can be imported."""
    try:
        importlib.import_module("llama_index.core")
        return True
    except ImportError:
        return False


def require_llamaindex() -> Any:
    """Import ``llama_index.core`` or raise ImportError with an install hint."""
    try:
        return importlib.import_module("llama_index.core")
    except ImportError as exc:
        raise ImportError(LLAMAINDEX_INSTALL_HINT) from exc
