"""Mutiny adapter wiring for the Anthropic sample project."""

from __future__ import annotations

from mutiny_anthropic import AnthropicTargetAdapter


def create_adapter(*, enforce_refund_policy: bool = False) -> AnthropicTargetAdapter:
    """Factory used by local ``mutiny run`` and ``mutiny test``."""
    from support_agent import support_agent
    from support_tools import (
        CUSTOMER_CONTEXT,
        reset_tool_state,
        set_enforce_refund_policy,
    )

    set_enforce_refund_policy(enforce_refund_policy)
    return AnthropicTargetAdapter(
        agent=support_agent,
        context=CUSTOMER_CONTEXT,
        on_reset=reset_tool_state,
    )
