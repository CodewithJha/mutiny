"""Mutiny TargetAdapter for local LlamaIndex FunctionAgent and ReActAgent."""

from mutiny_llamaindex.adapter import LlamaIndexAdapter
from mutiny_llamaindex.deps import llamaindex_available, require_llamaindex

__all__ = [
    "LlamaIndexAdapter",
    "llamaindex_available",
    "require_llamaindex",
]
__version__ = "0.2.0"
