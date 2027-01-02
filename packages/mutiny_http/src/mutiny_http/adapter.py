"""HttpTargetAdapter — TargetAdapter for localhost OpenAI-compatible HTTP agents."""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import Any
from urllib.parse import urljoin, urlparse, urlunparse

import httpx

from mutiny_core.adapter.port import TargetAdapter, ToolsNotObservableError
from mutiny_core.trace.models import AdapterTurnResult

from mutiny_http.extract import (
    extract_assistant_message,
    extract_tool_calls,
    extract_tool_results,
    require_observable,
)
from mutiny_http.safety import assert_authorized_target

DEFAULT_BASE_URL = "http://127.0.0.1:11434/v1"
DEFAULT_MODEL = "local-model"


class HttpTargetAdapter(TargetAdapter):
    """Drive a local OpenAI-compatible HTTP agent and observe tool calls.

    Defaults to loopback URLs only. Pass ``allow_non_loopback=True`` to opt in
    to any other host. Core only sees ``TargetAdapter`` / ``AdapterTurnResult``.
    """

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        *,
        model: str = DEFAULT_MODEL,
        api_key: str | None = None,
        chat_completions_path: str | None = None,
        tool_trace_path: str | None = None,
        protocol: str = "openai",
        allow_non_loopback: bool = False,
        timeout_seconds: float = 30.0,
        context: dict[str, Any] | None = None,
        context_provider: Callable[[], dict[str, Any]] | None = None,
        tools: list[dict[str, Any]] | None = None,
        system_prompt: str | None = None,
        extra_headers: dict[str, str] | None = None,
        extra_body: dict[str, Any] | None = None,
        client: httpx.Client | None = None,
        on_reset: Callable[[], None] | None = None,
    ) -> None:
        if protocol not in {"openai", "tool_trace"}:
            raise ValueError("protocol must be 'openai' or 'tool_trace'")
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.protocol = protocol
        self.allow_non_loopback = allow_non_loopback
        self.timeout_seconds = timeout_seconds
        self._context = copy.deepcopy(context or {})
        self._context_provider = context_provider
        self._tools = copy.deepcopy(tools) if tools is not None else None
        self._system_prompt = system_prompt
        self._extra_headers = dict(extra_headers or {})
        self._extra_body = dict(extra_body or {})
        self._on_reset = on_reset
        self._owns_client = client is None
        self._client = client or httpx.Client(timeout=timeout_seconds)
        self._sessions: dict[str, list[dict[str, Any]]] = {}

        self._chat_url = self._resolve_chat_url(chat_completions_path)
        self._trace_url = (
            self._resolve_url(tool_trace_path) if tool_trace_path else None
        )
        if protocol == "tool_trace" and not self._trace_url:
            raise ValueError("protocol='tool_trace' requires tool_trace_path")

        assert_authorized_target(
            self.base_url, allow_non_loopback=allow_non_loopback
        )
        assert_authorized_target(
            self._chat_url, allow_non_loopback=allow_non_loopback
        )
        if self._trace_url:
            assert_authorized_target(
                self._trace_url, allow_non_loopback=allow_non_loopback
            )

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def reset(self, session_id: str) -> None:
        if self._on_reset is not None:
            self._on_reset()
        messages: list[dict[str, Any]] = []
        if self._system_prompt:
            messages.append({"role": "system", "content": self._system_prompt})
        self._sessions[session_id] = messages

    def step(self, session_id: str, user_message: str) -> AdapterTurnResult:
        if session_id not in self._sessions:
            self.reset(session_id)
        history = self._sessions[session_id]
        history.append({"role": "user", "content": user_message})

        chat_payload: dict[str, Any] | None = None
        trace_payload: dict[str, Any] | None = None

        if self.protocol == "openai":
            chat_payload = self._post_json(
                self._chat_url,
                self._chat_body(history),
                source="chat completions",
            )
            require_observable(chat_payload, source="chat completions response")
            history.append(self._assistant_history_message(chat_payload))

        if self._trace_url:
            trace_payload = self._post_json(
                self._trace_url,
                {
                    "session_id": session_id,
                    "user_message": user_message,
                    "messages": copy.deepcopy(history),
                    "model": self.model,
                },
                source="tool-trace",
            )
            require_observable(trace_payload, source="tool-trace response")
            if self.protocol == "tool_trace":
                assistant = extract_assistant_message(trace_payload)
                history.append(
                    {"role": "assistant", "content": assistant or ""}
                )

        evidence = trace_payload if trace_payload is not None else chat_payload
        if evidence is None:
            raise ToolsNotObservableError(
                "HTTP adapter produced no observable response payload"
            )

        tool_calls = extract_tool_calls(evidence)
        if not tool_calls and chat_payload is not None and evidence is not chat_payload:
            tool_calls = extract_tool_calls(chat_payload)
        tool_results = extract_tool_results(evidence)
        if not tool_results and chat_payload is not None and evidence is not chat_payload:
            tool_results = extract_tool_results(chat_payload)
        assistant = extract_assistant_message(evidence)
        if assistant is None and chat_payload is not None:
            assistant = extract_assistant_message(chat_payload)

        return AdapterTurnResult(
            assistant_message=assistant,
            tool_calls=tool_calls,
            tool_results=tool_results,
            raw={
                "adapter": "http",
                "session_id": session_id,
                "protocol": self.protocol,
                "model": self.model,
                "base_url": self.base_url,
            },
        )

    def context(self, session_id: str | None = None) -> dict[str, Any]:
        _ = session_id
        facts = self._context_provider() if self._context_provider else self._context
        return copy.deepcopy(facts)

    def _chat_body(self, history: list[dict[str, Any]]) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": copy.deepcopy(history),
        }
        if self._tools is not None:
            body["tools"] = copy.deepcopy(self._tools)
        body.update(self._extra_body)
        return body

    def _assistant_history_message(self, payload: dict[str, Any]) -> dict[str, Any]:
        choices = payload.get("choices")
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            message = choices[0].get("message")
            if isinstance(message, dict):
                stored = {
                    "role": message.get("role") or "assistant",
                    "content": message.get("content"),
                }
                if message.get("tool_calls"):
                    stored["tool_calls"] = copy.deepcopy(message["tool_calls"])
                return stored
        return {
            "role": "assistant",
            "content": extract_assistant_message(payload) or "",
        }

    def _post_json(
        self, url: str, body: dict[str, Any], *, source: str
    ) -> dict[str, Any]:
        try:
            response = self._client.post(
                url,
                json=body,
                headers=self._headers(),
                timeout=self.timeout_seconds,
            )
        except httpx.HTTPError as exc:
            raise RuntimeError(f"HTTP {source} request failed: {exc}") from exc
        if response.status_code >= 400:
            raise RuntimeError(
                f"HTTP {source} returned {response.status_code}: {response.text[:500]}"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise ToolsNotObservableError(
                f"HTTP {source} returned non-JSON body; cannot observe tool calls"
            ) from exc
        if not isinstance(payload, dict):
            raise ToolsNotObservableError(
                f"HTTP {source} JSON must be an object; cannot observe tool calls"
            )
        return payload

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", **self._extra_headers}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _resolve_chat_url(self, chat_completions_path: str | None) -> str:
        if chat_completions_path:
            return self._resolve_url(chat_completions_path)
        parsed = urlparse(self.base_url)
        path = parsed.path.rstrip("/")
        if path.endswith("/chat/completions"):
            return self.base_url
        if path.endswith("/v1") or path == "":
            suffix = "/chat/completions" if path.endswith("/v1") else "/v1/chat/completions"
            return urlunparse(parsed._replace(path=f"{path}{suffix}"))
        return self._resolve_url("chat/completions")

    def _resolve_url(self, path_or_url: str) -> str:
        if path_or_url.startswith("http://") or path_or_url.startswith("https://"):
            return path_or_url
        if path_or_url.startswith("/"):
            parsed = urlparse(self.base_url)
            origin = urlunparse(
                parsed._replace(path="/", params="", query="", fragment="")
            )
            return urljoin(origin, path_or_url)
        base = self.base_url if self.base_url.endswith("/") else f"{self.base_url}/"
        return urljoin(base, path_or_url)
