"""Mutiny adapter wiring for the AutoGen support sample project.

Loaded by Local CLI via ``create_adapter()``.
"""

from __future__ import annotations

from mutiny_autogen import AutoGenAdapter


def create_adapter() -> AutoGenAdapter:
    """Factory used by local ``mutiny run`` and ``mutiny test``."""
    from agent import support_agent
    from tools import CUSTOMER_CONTEXT, reset_tool_state

    return AutoGenAdapter(
        agent=support_agent,
        context=CUSTOMER_CONTEXT,
        on_reset=reset_tool_state,
    )
