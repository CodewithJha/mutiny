"""Deprecated Featherless names for the OpenAI-compatible mutator.

Prefer ``OpenAICompatibleClient`` / ``try_openai_compatible_from_env``.
These aliases keep existing imports, health labels, and tests working.
"""

from __future__ import annotations

from mutiny_core.llm.config import LLMConfig
from mutiny_core.llm.openai_compatible import (
    OpenAICompatibleClient,
    try_openai_compatible_from_env,
)
from mutiny_core.llm.port import LLMError


class FeatherlessClient(OpenAICompatibleClient):
    """Backward-compatible alias of :class:`OpenAICompatibleClient`."""

    def __init__(self, config: LLMConfig | None = None) -> None:
        try:
            super().__init__(config)
        except LLMError as exc:
            message = str(exc)
            if "API key not configured" in message:
                raise LLMError(
                    "Featherless API key not configured "
                    "(set MUTINY_FEATHERLESS_API_KEY)"
                ) from exc
            if "openai package required" in message:
                raise LLMError(
                    "openai package required for FeatherlessClient; "
                    "install mutiny-core[llm] or pip install openai"
                ) from exc
            raise


def try_featherless_from_env() -> FeatherlessClient | None:
    """Return a client if API key is present; otherwise None (template-only)."""
    client = try_openai_compatible_from_env()
    if client is None:
        return None
    try:
        return FeatherlessClient(client.config)
    except LLMError:
        return None
