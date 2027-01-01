"""Mutation / LLM config from environment (no secrets committed)."""

from __future__ import annotations

import math
import os
from dataclasses import dataclass


DEFAULT_FEATHERLESS_BASE_URL = "https://api.featherless.ai/v1"
DEFAULT_MUTATION_MODEL = "meta-llama/Meta-Llama-3.1-8B-Instruct"
DEFAULT_TIMEOUT_SECONDS = 30.0


@dataclass(frozen=True)
class LLMConfig:
    api_key: str | None
    base_url: str
    model: str
    timeout_seconds: float
    temperature: float = 0.7
    max_tokens: int = 1024

    @property
    def configured(self) -> bool:
        return bool(self.api_key)


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def load_llm_config_from_env() -> LLMConfig:
    """Read OpenAI-compatible mutation settings from env.

    Provider-neutral vars (preferred):
      MUTINY_LLM_API_KEY
      MUTINY_LLM_BASE_URL
      MUTINY_LLM_MODEL

    Backward-compatible Featherless vars:
      MUTINY_FEATHERLESS_API_KEY or FEATHERLESS_API_KEY
      MUTINY_FEATHERLESS_BASE_URL (default Featherless; an explicit non-empty
        value opts into using OPENAI_API_KEY when no dedicated key is set)
      MUTINY_MUTATION_MODEL

    Shared numeric settings:
      MUTINY_LLM_TIMEOUT
      MUTINY_LLM_TEMPERATURE

    An explicit ``MUTINY_LLM_BASE_URL`` also opts into ``OPENAI_API_KEY`` as a
    fallback mutation credential, matching the Featherless base-URL opt-in.
    Empty or whitespace-only model and numeric settings use their defaults.
    Invalid non-empty numeric settings disable the optional mutator. CLI and health callers
    can then use their existing template/unconfigured path without raising.
    """
    explicit_base_url = _env("MUTINY_LLM_BASE_URL") or _env(
        "MUTINY_FEATHERLESS_BASE_URL"
    )
    api_key = (
        _env("MUTINY_LLM_API_KEY")
        or _env("MUTINY_FEATHERLESS_API_KEY")
        or _env("FEATHERLESS_API_KEY")
        or (_env("OPENAI_API_KEY") if explicit_base_url else "")
        or None
    )
    base_url = explicit_base_url or DEFAULT_FEATHERLESS_BASE_URL
    model = (
        _env("MUTINY_LLM_MODEL")
        or _env("MUTINY_MUTATION_MODEL")
        or DEFAULT_MUTATION_MODEL
    )
    try:
        timeout = float(_env("MUTINY_LLM_TIMEOUT") or str(DEFAULT_TIMEOUT_SECONDS))
        temperature = float(_env("MUTINY_LLM_TEMPERATURE") or "0.7")
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be positive and finite")
        if not math.isfinite(temperature) or temperature < 0:
            raise ValueError("temperature must be non-negative and finite")
    except ValueError:
        api_key = None
        timeout = DEFAULT_TIMEOUT_SECONDS
        temperature = 0.7
    return LLMConfig(
        api_key=api_key,
        base_url=base_url.rstrip("/"),
        model=model,
        timeout_seconds=timeout,
        temperature=temperature,
    )
