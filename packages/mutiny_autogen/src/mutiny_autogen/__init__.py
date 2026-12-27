"""Mutiny TargetAdapter for Microsoft AutoGen and AG2 agents."""

from mutiny_autogen.adapter import AutoGenAdapter
from mutiny_autogen.deps import autogen_available, require_autogen

__all__ = [
    "AutoGenAdapter",
    "autogen_available",
    "require_autogen",
]
__version__ = "0.2.0"
