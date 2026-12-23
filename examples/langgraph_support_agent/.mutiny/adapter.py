"""Mutiny adapter wiring for the sample LangGraph support project.

Loaded by Local CLI via ``create_adapter()``. With ``--hosted``, execution
stays local and Hosted observes redacted results through ingest.
"""

from __future__ import annotations

from mutiny_langgraph import LangGraphAdapter


def create_adapter() -> LangGraphAdapter:
    """Factory used by local ``mutiny run`` and ``mutiny test``."""
    from offline_graph import build_graph
    from tools import CUSTOMER_CONTEXT, reset_tool_state

    return LangGraphAdapter(
        graph=build_graph(),
        context=CUSTOMER_CONTEXT,
        on_reset=reset_tool_state,
    )
