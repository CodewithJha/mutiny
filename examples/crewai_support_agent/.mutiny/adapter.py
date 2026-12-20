"""Mutiny adapter wiring for the CrewAI support sample project.

Loaded by Local CLI via ``create_adapter()``.
"""

from __future__ import annotations

from mutiny_crewai import CrewAIAdapter


def create_adapter() -> CrewAIAdapter:
    """Factory used by local ``mutiny run`` and ``mutiny test``."""
    from agent import support_crew
    from tools import CUSTOMER_CONTEXT, reset_tool_state

    return CrewAIAdapter(
        crew=support_crew,
        context=CUSTOMER_CONTEXT,
        on_reset=reset_tool_state,
    )
