"""OpenAI-compatible mutator client — offline, no live provider calls."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from mutiny_core.llm import (
    FeatherlessClient,
    LLMConfig,
    LLMError,
    OpenAICompatibleClient,
)


def _config() -> LLMConfig:
    return LLMConfig(
        api_key="k",
        base_url="http://127.0.0.1:11434/v1",
        model="local-model",
        timeout_seconds=5,
    )


def test_complete_reads_chat_completions_content():
    client = OpenAICompatibleClient(_config())

    class FakeCompletions:
        def create(self, **kwargs):
            assert kwargs["model"] == "local-model"
            assert kwargs["response_format"] == {"type": "json_object"}
            return SimpleNamespace(
                id="cmpl-1",
                model="local-model",
                choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok":true}'))],
            )

    client._client = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))
    result = client.complete(system="s", user="u")
    assert result.content == '{"ok":true}'
    assert result.model == "local-model"
    assert result.raw["id"] == "cmpl-1"


def test_missing_key_raises():
    with pytest.raises(LLMError, match="API key not configured"):
        OpenAICompatibleClient(
            LLMConfig(
                api_key=None,
                base_url="https://api.featherless.ai/v1",
                model="m",
                timeout_seconds=5,
            )
        )


def test_featherless_alias_preserves_legacy_missing_key_message():
    with pytest.raises(LLMError, match="Featherless API key not configured"):
        FeatherlessClient(
            LLMConfig(
                api_key=None,
                base_url="https://api.featherless.ai/v1",
                model="m",
                timeout_seconds=5,
            )
        )


def test_featherless_client_is_openai_compatible_subclass():
    client = FeatherlessClient(_config())
    assert isinstance(client, OpenAICompatibleClient)
