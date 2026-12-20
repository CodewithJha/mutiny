"""Local LlamaIndex adapter for the framework-independent Mutiny port."""

from mutiny_llamaindex.adapter import LlamaIndexAdapter
from mutiny_llamaindex.deps import (
    LLAMAINDEX_INSTALL_HINT,
    llamaindex_available,
    require_llamaindex,
)

__all__ = [
    "LLAMAINDEX_INSTALL_HINT",
    "LlamaIndexAdapter",
    "llamaindex_available",
    "require_llamaindex",
]
