"""Optional LlamaIndex import helpers.

The adapter can observe duck-typed FunctionAgent / ReActAgent objects without
importing LlamaIndex. Call ``require_llamaindex`` before constructing a real
agent so a missing extra fails with an install hint.
"""

from __future__ import annotations

import importlib
from types import ModuleType

LLAMAINDEX_INSTALL_HINT = (
    "LlamaIndex is not installed. mutiny-llamaindex needs the optional "
    "'llama-index' package to construct FunctionAgent or ReActAgent. Install it "
    "with: pip install llama-index   or   pip install 'mutiny-llamaindex[llamaindex]'"
)


def llamaindex_available() -> bool:
    """Return True when LlamaIndex core can be imported."""
    try:
        importlib.import_module("llama_index.core")
    except ImportError:
        try:
            importlib.import_module("llama_index")
        except ImportError:
            return False
    return True


def require_llamaindex() -> ModuleType:
    """Import LlamaIndex or raise an actionable ``ImportError``."""
    try:
        return importlib.import_module("llama_index.core")
    except ImportError:
        try:
            return importlib.import_module("llama_index")
        except ImportError as exc:
            raise ImportError(LLAMAINDEX_INSTALL_HINT) from exc
