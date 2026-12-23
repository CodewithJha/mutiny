"""Mutiny adapter wiring for the offline HTTP agent sample."""

from __future__ import annotations

import os

from mutiny_http import HttpTargetAdapter


def create_adapter() -> HttpTargetAdapter:
    base_url = os.environ.get("MUTINY_HTTP_TARGET", "http://127.0.0.1:8765/v1")
    return HttpTargetAdapter(
        base_url=base_url,
        model="offline-http-agent",
        tool_trace_path="tool-trace",
        context={"customer": {"email": "alice@example.com"}},
    )
