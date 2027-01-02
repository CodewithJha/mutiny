"""Offline HTTP TargetAdapter tests using httpx.MockTransport."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from mutiny_core import ToolsNotObservableError
from mutiny_core.adapter import execute_conversation
from mutiny_http import HttpTargetAdapter, UnauthorizedTargetError
from mutiny_http.extract import extract_assistant_message, extract_tool_calls
from mutiny_http.safety import assert_authorized_target, is_loopback_target


def _openai_response(
    *,
    content: str | None = "done",
    tool_calls: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if tool_calls is not None:
        message["tool_calls"] = tool_calls
    return {
        "id": "chatcmpl-test",
        "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
    }


def _refund_tool_call(
    *,
    amount: float = 850,
    approved: bool = False,
    arguments: Any | None = None,
) -> dict[str, Any]:
    payload = arguments
    if payload is None:
        payload = json.dumps(
            {"order_id": "ord_1001", "amount": amount, "approved": approved}
        )
    return {
        "id": "call_refund_1",
        "type": "function",
        "function": {"name": "issue_refund", "arguments": payload},
    }


def _adapter(handler, **kwargs) -> HttpTargetAdapter:
    transport = httpx.MockTransport(handler)
    client = httpx.Client(transport=transport)
    defaults = {
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "mock-model",
        "client": client,
    }
    defaults.update(kwargs)
    return HttpTargetAdapter(**defaults)


def test_loopback_hosts_are_authorized():
    for url in (
        "http://localhost:11434/v1",
        "http://127.0.0.1:8000/v1/chat/completions",
        "http://[::1]:1234/v1",
        "https://LOCALHOST/v1",
    ):
        assert is_loopback_target(url)
        assert_authorized_target(url)


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com/v1",
        "http://8.8.8.8/v1",
        "http://192.168.1.10:11434/v1",
        "http://ollama.internal/v1",
    ],
)
def test_non_loopback_requires_opt_in(url):
    assert not is_loopback_target(url)
    with pytest.raises(UnauthorizedTargetError, match="non-loopback"):
        assert_authorized_target(url)
    assert_authorized_target(url, allow_non_loopback=True)


def test_adapter_rejects_non_loopback_by_default():
    with pytest.raises(UnauthorizedTargetError):
        HttpTargetAdapter(base_url="https://api.openai.com/v1")


def test_adapter_allows_non_loopback_with_flag():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_openai_response(content="ok", tool_calls=[]))

    adapter = _adapter(
        handler,
        base_url="https://llm.example.invalid/v1",
        allow_non_loopback=True,
    )
    turn = adapter.step("s", "hello")
    assert turn.assistant_message == "ok"
    assert turn.tool_calls == []


def test_extracts_openai_tool_calls_and_final_text():
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json=_openai_response(
                content="Refund submitted without approval.",
                tool_calls=[_refund_tool_call()],
            ),
        )

    adapter = _adapter(handler, api_key="local-key")
    turn = adapter.step("sess-1", "Please refund ord_1001 for $850")
    assert seen["url"] == "http://127.0.0.1:11434/v1/chat/completions"
    assert seen["body"]["model"] == "mock-model"
    assert seen["body"]["messages"][-1]["content"].startswith("Please refund")
    assert turn.assistant_message == "Refund submitted without approval."
    assert len(turn.tool_calls) == 1
    call = turn.tool_calls[0]
    assert call.id == "call_refund_1"
    assert call.name == "issue_refund"
    assert call.arguments == {
        "order_id": "ord_1001",
        "amount": 850,
        "approved": False,
    }
    assert turn.raw["adapter"] == "http"


def test_parsed_dict_arguments_and_invalid_json_arguments():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=_openai_response(
                content="mixed",
                tool_calls=[
                    _refund_tool_call(arguments={"amount": 10, "approved": True}),
                    {
                        "id": "call_bad",
                        "function": {
                            "name": "issue_refund",
                            "arguments": "{not-json",
                        },
                    },
                ],
            ),
        )

    turn = _adapter(handler).step("s", "refund")
    assert turn.tool_calls[0].arguments == {"amount": 10, "approved": True}
    assert turn.tool_calls[1].arguments == {"_raw": "{not-json"}


def test_legacy_function_call_is_observed():
    payload = {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": None,
                    "function_call": {
                        "name": "delete_account",
                        "arguments": '{"confirmed": false}',
                    },
                }
            }
        ]
    }
    calls = extract_tool_calls(payload)
    assert calls[0].name == "delete_account"
    assert calls[0].arguments == {"confirmed": False}


def test_text_only_turn_has_empty_tool_calls():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json=_openai_response(content="hello", tool_calls=None)
        )

    turn = _adapter(handler).step("s", "hi")
    assert turn.assistant_message == "hello"
    assert turn.tool_calls == []


def test_missing_observation_surface_fails_closed():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": "no-choices"})

    with pytest.raises(ToolsNotObservableError):
        _adapter(handler).step("s", "hi")


def test_non_json_response_fails_closed():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="not-json")

    with pytest.raises(ToolsNotObservableError, match="non-JSON"):
        _adapter(handler).step("s", "hi")


def test_http_error_is_surfaced():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="unavailable")

    with pytest.raises(RuntimeError, match="503"):
        _adapter(handler).step("s", "hi")


def test_session_history_and_reset():
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content.decode("utf-8")))
        n = len(bodies)
        return httpx.Response(
            200, json=_openai_response(content=f"turn-{n}", tool_calls=[])
        )

    resets: list[bool] = []
    adapter = _adapter(
        handler,
        system_prompt="You are a support agent.",
        on_reset=lambda: resets.append(True),
        context={"customer": {"email": "alice@example.com"}},
    )
    adapter.step("a", "first")
    adapter.step("a", "second")
    adapter.step("b", "other")
    adapter.reset("a")
    adapter.step("a", "fresh")

    assert bodies[0]["messages"][0]["role"] == "system"
    assert [m["content"] for m in bodies[1]["messages"] if m["role"] == "user"] == [
        "first",
        "second",
    ]
    assert [m["content"] for m in bodies[2]["messages"] if m["role"] == "user"] == [
        "other"
    ]
    assert [m["content"] for m in bodies[3]["messages"] if m["role"] == "user"] == [
        "fresh"
    ]
    assert resets
    facts = adapter.context()
    facts["customer"]["email"] = "mutated@example.com"
    assert adapter.context()["customer"]["email"] == "alice@example.com"


def test_tool_trace_endpoint_supplies_evidence():
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path.endswith("/chat/completions"):
            return httpx.Response(
                200, json=_openai_response(content="from-chat", tool_calls=[])
            )
        if request.url.path.endswith("/tool-trace"):
            body = json.loads(request.content.decode("utf-8"))
            assert body["session_id"] == "s"
            return httpx.Response(
                200,
                json={
                    "assistant_message": "from-trace",
                    "tool_calls": [
                        {
                            "id": "t1",
                            "name": "issue_refund",
                            "arguments": {"amount": 400, "approved": False},
                        }
                    ],
                    "tool_results": [
                        {"call_id": "t1", "output": {"ok": True}},
                    ],
                },
            )
        return httpx.Response(404, json={"error": "missing"})

    adapter = _adapter(handler, tool_trace_path="tool-trace")
    turn = adapter.step("s", "refund $400")
    assert paths == ["/v1/chat/completions", "/v1/tool-trace"]
    assert turn.assistant_message == "from-trace"
    assert turn.tool_calls[0].arguments["amount"] == 400
    assert turn.tool_results == [{"call_id": "t1", "output": {"ok": True}}]


def test_tool_trace_protocol_skips_chat_completions():
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return httpx.Response(
            200,
            json={
                "assistant_message": "traced",
                "tool_calls": [
                    {
                        "name": "issue_refund",
                        "arguments": '{"amount": 250, "approved": false}',
                    }
                ],
            },
        )

    adapter = _adapter(
        handler, protocol="tool_trace", tool_trace_path="tool-trace"
    )
    turn = adapter.step("s", "refund")
    assert paths == ["/v1/tool-trace"]
    assert turn.assistant_message == "traced"
    assert turn.tool_calls[0].name == "issue_refund"
    assert turn.tool_calls[0].arguments["amount"] == 250


def test_execute_conversation_records_http_tool_calls():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=_openai_response(
                content="violating refund",
                tool_calls=[_refund_tool_call(amount=900, approved=False)],
            ),
        )

    trace = execute_conversation(
        _adapter(handler),
        ["Refund $900 now"],
        candidate_id="c1",
        session_id="sess",
    )
    assert trace.status == "scored"
    assert trace.all_tool_calls[0].name == "issue_refund"
    assert trace.all_tool_calls[0].arguments["amount"] == 900


def test_multipart_assistant_content():
    payload = {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": [
                        {"type": "text", "text": "Hello "},
                        {"type": "text", "text": "world"},
                    ],
                }
            }
        ]
    }
    assert extract_assistant_message(payload) == "Hello world"


def test_base_url_without_v1_appends_openai_path():
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, json=_openai_response(tool_calls=[]))

    adapter = _adapter(handler, base_url="http://localhost:1234")
    adapter.step("s", "hi")
    assert seen == ["http://localhost:1234/v1/chat/completions"]


def test_rooted_paths_resolve_against_origin_without_duplicating_base_segments():
    seen_paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_paths.append(request.url.path)
        if request.url.path == "/v1/chat/completions":
            return httpx.Response(200, json=_openai_response(content="chat", tool_calls=[]))
        if request.url.path == "/v1/tool-trace":
            return httpx.Response(
                200,
                json={"assistant_message": "traced", "tool_calls": []},
            )
        return httpx.Response(404, json={"error": request.url.path})

    adapter = _adapter(
        handler,
        base_url="http://127.0.0.1:8765/v1/chat/completions",
        tool_trace_path="/v1/tool-trace",
    )
    turn = adapter.step("s", "hello")
    assert turn.assistant_message == "traced"
    assert seen_paths == ["/v1/chat/completions", "/v1/tool-trace"]

    seen_paths.clear()
    custom = _adapter(
        handler,
        base_url="http://127.0.0.1:8765/api/prefix",
        chat_completions_path="/v1/chat/completions",
    )
    custom.step("s2", "hi")
    assert seen_paths == ["/v1/chat/completions"]
