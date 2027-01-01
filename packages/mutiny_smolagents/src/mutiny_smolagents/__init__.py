"""Optional local smolagents adapter."""

from mutiny_smolagents.adapter import SmolagentsAdapter
from mutiny_smolagents.deps import SMOLAGENTS_INSTALL_HINT, require_smolagents, smolagents_available

__all__ = ["SmolagentsAdapter", "SMOLAGENTS_INSTALL_HINT", "require_smolagents", "smolagents_available"]
