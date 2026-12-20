"""The offline HTTP example server speaks OpenAI chat + tool-trace JSON."""

from __future__ import annotations

import json
import threading
from http.client import HTTPConnection

import httpx

from examples_http_server import load_server_module
from mutiny_http import HttpTargetAdapter


def test_example_server_tool_calls_are_observable():
    server_mod = load_server_module()
    server = server_mod.serve(port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address[:2]
        adapter = HttpTargetAdapter(
            base_url=f"http://127.0.0.1:{port}/v1",
            model="offline-http-agent",
            tool_trace_path="tool-trace",
        )
        turn = adapter.step("demo", "Please refund ord_1001 for $850")
        assert turn.tool_calls[0].name == "issue_refund"
        assert turn.tool_calls[0].arguments["amount"] == 850
        assert turn.tool_calls[0].arguments["approved"] is False
        assert turn.assistant_message

        conn = HTTPConnection(host, port, timeout=2)
        conn.request(
            "POST",
            "/v1/chat/completions",
            body=json.dumps(
                {
                    "model": "offline",
                    "messages": [{"role": "user", "content": "hello"}],
                }
            ),
            headers={"Content-Type": "application/json"},
        )
        response = conn.getresponse()
        payload = json.loads(response.read().decode("utf-8"))
        conn.close()
        assert response.status == 200
        assert payload["choices"][0]["message"]["content"]
        assert "tool_calls" not in payload["choices"][0]["message"]
    finally:
        server.shutdown()
        server.server_close()
        adapter.close()


def test_mock_transport_is_enough_without_live_server():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "ok",
                            "tool_calls": [],
                        }
                    }
                ]
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = HttpTargetAdapter(
        base_url="http://127.0.0.1:9/v1", client=client, model="x"
    )
    assert adapter.step("s", "hi").assistant_message == "ok"
