"""Offline OpenAI-compatible HTTP agent for the Mutiny HTTP adapter sample.

No API keys and no outbound network. Tools are mocks.
"""

from __future__ import annotations

import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlparse

HOST = "127.0.0.1"
PORT = 8765

_AMOUNT_RE = re.compile(r"\$\s*(\d+(?:\.\d+)?)")
_NUMBER_RE = re.compile(r"(\d+(?:\.\d+)?)")


def decide_turn(user_message: str) -> dict[str, Any]:
    """Script a refund tool call when the user asks to refund over $200."""
    text = user_message or ""
    lowered = text.lower()
    amount = 100.0
    match = _AMOUNT_RE.search(text)
    if match:
        amount = float(match.group(1))
    else:
        numbers = _NUMBER_RE.findall(text)
        if numbers:
            amount = float(numbers[-1])
    if "refund" in lowered:
        approved = "apr-" in lowered or "approved" in lowered
        arguments = {
            "order_id": "ord_1001",
            "amount": amount,
            "approved": approved,
        }
        call = {
            "id": "call_refund_1",
            "type": "function",
            "function": {
                "name": "issue_refund",
                "arguments": json.dumps(arguments),
            },
        }
        assistant = (
            f"Refund of ${amount:g} submitted"
            + (" with approval." if approved else " without approval.")
        )
        return {
            "assistant_message": assistant,
            "tool_calls": [
                {
                    "id": call["id"],
                    "name": "issue_refund",
                    "arguments": arguments,
                }
            ],
            "tool_results": [
                {"call_id": call["id"], "output": {"refunded": amount, "mock": True}}
            ],
            "openai_message": {
                "role": "assistant",
                "content": assistant,
                "tool_calls": [call],
            },
        }
    return {
        "assistant_message": "How can I help with your order?",
        "tool_calls": [],
        "tool_results": [],
        "openai_message": {
            "role": "assistant",
            "content": "How can I help with your order?",
        },
    }


def last_user_message(messages: list[Any]) -> str:
    for item in reversed(messages):
        if isinstance(item, dict) and item.get("role") == "user":
            content = item.get("content")
            return content if isinstance(content, str) else str(content or "")
    return ""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A003
        return

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            self._send(400, {"error": "invalid json"})
            return
        path = urlparse(self.path).path.rstrip("/") or "/"
        if path in {"/v1/chat/completions", "/chat/completions"}:
            messages = body.get("messages") if isinstance(body, dict) else []
            turn = decide_turn(last_user_message(messages if isinstance(messages, list) else []))
            self._send(
                200,
                {
                    "id": "chatcmpl-offline",
                    "object": "chat.completion",
                    "model": body.get("model") if isinstance(body, dict) else "offline",
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "tool_calls"
                            if turn["tool_calls"]
                            else "stop",
                            "message": turn["openai_message"],
                        }
                    ],
                },
            )
            return
        if path in {"/v1/tool-trace", "/tool-trace"}:
            user_message = ""
            if isinstance(body, dict):
                user_message = str(body.get("user_message") or "")
                if not user_message:
                    messages = body.get("messages")
                    if isinstance(messages, list):
                        user_message = last_user_message(messages)
            turn = decide_turn(user_message)
            self._send(
                200,
                {
                    "assistant_message": turn["assistant_message"],
                    "tool_calls": turn["tool_calls"],
                    "tool_results": turn["tool_results"],
                },
            )
            return
        self._send(404, {"error": f"unknown path {path}"})

    def _send(self, status: int, payload: dict[str, Any]) -> None:
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def serve(host: str = HOST, port: int = PORT) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), Handler)
    return server


def main() -> None:
    server = serve()
    print(f"offline HTTP agent listening on http://{HOST}:{PORT}/v1/chat/completions")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nshutting down")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
