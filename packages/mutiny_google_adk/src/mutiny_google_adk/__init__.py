"""Local Google ADK adapter for the framework-independent Mutiny port."""

from mutiny_google_adk.adapter import GoogleADKAdapter
from mutiny_google_adk.deps import (
    GOOGLE_ADK_INSTALL_HINT,
    google_adk_available,
    require_google_adk,
)

__all__ = [
    "GOOGLE_ADK_INSTALL_HINT",
    "GoogleADKAdapter",
    "google_adk_available",
    "require_google_adk",
]
