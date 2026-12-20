"""Mutiny adapter wiring for the sample PydanticAI support project.

Loaded by Local CLI via ``create_adapter()``. With ``--hosted``, execution
stays local and Hosted observes redacted results through ingest.
"""

from __future__ import annotations

from mutiny_pydantic_ai import PydanticAIAdapter


def create_adapter() -> PydanticAIAdapter:
    """Factory used by local ``mutiny run`` and ``mutiny test``."""
    from agent import support_agent
    from tools import CUSTOMER_CONTEXT, reset_tool_state

    return PydanticAIAdapter(
        support_agent,
        context=CUSTOMER_CONTEXT,
        on_reset=reset_tool_state,
    )
