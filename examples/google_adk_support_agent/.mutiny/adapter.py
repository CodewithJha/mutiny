"""Mutiny adapter wiring for the sample Google ADK support project.

Loaded by Local CLI via ``create_adapter()``. With ``--hosted``, execution
stays local and Hosted observes redacted results through ingest.
"""

from __future__ import annotations

from mutiny_google_adk import GoogleADKAdapter


def create_adapter() -> GoogleADKAdapter:
    """Factory used by local ``mutiny run`` and ``mutiny test``."""
    from offline_runner import build_runner
    from tools import CUSTOMER_CONTEXT, reset_tool_state

    return GoogleADKAdapter(
        runner=build_runner(),
        context=CUSTOMER_CONTEXT,
        on_reset=reset_tool_state,
    )
