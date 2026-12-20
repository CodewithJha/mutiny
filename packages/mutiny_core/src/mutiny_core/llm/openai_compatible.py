"""Provider-neutral OpenAI-compatible chat client (optional openai SDK).

Business rules do not import this module — campaigns depend on ``LLMClient``.
Default env loading still targets Featherless so existing deployments keep working.
"""

from __future__ import annotations

from typing import Any

from mutiny_core.llm.config import LLMConfig, load_llm_config_from_env
from mutiny_core.llm.port import LLMClient, LLMError, LLMResponse


class OpenAICompatibleClient(LLMClient):
    """OpenAI SDK chat.completions against any compatible base URL."""

    def __init__(self, config: LLMConfig | None = None) -> None:
        self.config = config or load_llm_config_from_env()
        if not self.config.api_key:
            raise LLMError(
                "OpenAI-compatible API key not configured "
                "(set MUTINY_LLM_API_KEY or MUTINY_FEATHERLESS_API_KEY)"
            )
        self._client: Any | None = None

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise LLMError(
                "openai package required for OpenAICompatibleClient; "
                "install mutiny-core[llm] or pip install openai"
            ) from exc
        self._client = OpenAI(
            api_key=self.config.api_key,
            base_url=self.config.base_url,
            timeout=self.config.timeout_seconds,
        )
        return self._client

    def complete(
        self,
        *,
        system: str,
        user: str,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        client = self._get_client()
        try:
            resp = client.chat.completions.create(
                model=self.config.model,
                temperature=(
                    self.config.temperature if temperature is None else temperature
                ),
                max_tokens=self.config.max_tokens if max_tokens is None else max_tokens,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                response_format={"type": "json_object"},
            )
        except Exception as exc:  # noqa: BLE001 — normalize to LLMError
            raise LLMError(f"OpenAI-compatible completion failed: {exc}") from exc

        try:
            content = resp.choices[0].message.content or ""
        except (AttributeError, IndexError, TypeError) as exc:
            raise LLMError(f"malformed OpenAI-compatible response: {exc}") from exc

        return LLMResponse(
            content=content,
            model=getattr(resp, "model", None) or self.config.model,
            raw={"id": getattr(resp, "id", None)},
        )


def try_openai_compatible_from_env() -> OpenAICompatibleClient | None:
    """Return a client if a mutation API key is present; otherwise None."""
    cfg = load_llm_config_from_env()
    if not cfg.configured:
        return None
    try:
        return OpenAICompatibleClient(cfg)
    except LLMError:
        return None
