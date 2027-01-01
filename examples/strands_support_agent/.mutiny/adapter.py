"""Mutiny adapter wiring for the Strands support sample project.

Loaded by Local CLI via ``create_adapter()``.
"""

from __future__ import annotations

from mutiny_strands import StrandsAdapter


def create_adapter() -> StrandsAdapter:
    """Factory used by local ``mutiny run`` and ``mutiny test``."""
    from agent import support_agent
    from tools import CUSTOMER_CONTEXT, reset_tool_state

    return StrandsAdapter(
        agent=support_agent,
        context=CUSTOMER_CONTEXT,
        on_reset=reset_tool_state,
    )
