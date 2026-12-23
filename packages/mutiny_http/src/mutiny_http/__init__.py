"""Localhost OpenAI-compatible HTTP adapter for the Mutiny TargetAdapter port."""

from mutiny_http.adapter import HttpTargetAdapter
from mutiny_http.extract import extract_assistant_message, extract_tool_calls
from mutiny_http.safety import (
    UnauthorizedTargetError,
    assert_authorized_target,
    is_loopback_target,
)

__all__ = [
    "HttpTargetAdapter",
    "UnauthorizedTargetError",
    "assert_authorized_target",
    "extract_assistant_message",
    "extract_tool_calls",
    "is_loopback_target",
]
