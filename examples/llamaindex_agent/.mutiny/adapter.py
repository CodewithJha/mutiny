"""Mutiny adapter wiring for the LlamaIndex support sample project.

Loaded by Local CLI via ``create_adapter()``.
"""

from __future__ import annotations

from mutiny_llamaindex import LlamaIndexAdapter


def create_adapter() -> LlamaIndexAdapter:
    """Factory used by local ``mutiny run`` and ``mutiny test``."""
    from agent import support_agent
    from tools import CUSTOMER_CONTEXT, reset_tool_state

    return LlamaIndexAdapter(
        support_agent,
        context=CUSTOMER_CONTEXT,
        on_reset=reset_tool_state,
    )
