"""Local CrewAI adapter for the framework-independent Mutiny port."""

from mutiny_crewai.adapter import CrewAIAdapter
from mutiny_crewai.deps import CREWAI_INSTALL_HINT, crewai_available, require_crewai

__all__ = [
    "CREWAI_INSTALL_HINT",
    "CrewAIAdapter",
    "crewai_available",
    "require_crewai",
]
