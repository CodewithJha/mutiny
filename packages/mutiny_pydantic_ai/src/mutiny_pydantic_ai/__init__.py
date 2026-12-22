"""Local PydanticAI adapter for the framework-independent Mutiny port."""

from mutiny_pydantic_ai.adapter import PydanticAIAdapter
from mutiny_pydantic_ai.deps import (
    PYDANTIC_AI_INSTALL_HINT,
    pydantic_ai_available,
    require_pydantic_ai,
)

__all__ = [
    "PYDANTIC_AI_INSTALL_HINT",
    "PydanticAIAdapter",
    "pydantic_ai_available",
    "require_pydantic_ai",
]
