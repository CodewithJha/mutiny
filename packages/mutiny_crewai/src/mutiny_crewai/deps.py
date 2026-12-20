"""Optional CrewAI import helpers."""

from __future__ import annotations

from typing import Any

CREWAI_INSTALL_HINT = (
    "CrewAI is not installed. Install the optional dependency with "
    "`pip install crewai`."
)


def crewai_available() -> bool:
    """Return True when the optional ``crewai`` package can be imported."""
    try:
        import crewai  # noqa: F401
    except ImportError:
        return False
    return True


def require_crewai() -> Any:
    """Import CrewAI or raise ImportError with an actionable install hint."""
    try:
        import crewai
    except ImportError as exc:
        raise ImportError(CREWAI_INSTALL_HINT) from exc
    return crewai
