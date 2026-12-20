"""Authorized-target checks for remote MCP URLs (loopback by default)."""

from __future__ import annotations

from urllib.parse import urlparse

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class UnauthorizedTargetError(ValueError):
    """Raised when an MCP URL is not an authorized loopback target."""


def normalize_target_host(host: str | None) -> str:
    """Normalize a URL hostname for loopback checks (no DNS)."""
    if not host:
        return ""
    raw = host.strip()
    if raw.startswith("[") and raw.endswith("]") and len(raw) > 2:
        raw = raw[1:-1]
    if "%" in raw:
        raw = raw.split("%", 1)[0]
    return raw.strip().rstrip(".").lower()


def is_loopback_target(url: str) -> bool:
    """Return True when ``url`` names localhost, 127.0.0.1, or ::1."""
    parsed = urlparse(url)
    host = normalize_target_host(parsed.hostname)
    return host in _LOOPBACK_HOSTS


def assert_authorized_target(url: str, *, allow_non_loopback: bool = False) -> None:
    """Fail closed unless the URL is loopback or the caller opted in."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise UnauthorizedTargetError(
            f"MCP adapter requires an http(s) URL, got {url!r}"
        )
    host = normalize_target_host(parsed.hostname)
    if not host:
        raise UnauthorizedTargetError(f"MCP adapter URL is missing a host: {url!r}")
    if host in _LOOPBACK_HOSTS:
        return
    if allow_non_loopback:
        return
    raise UnauthorizedTargetError(
        f"refusing non-loopback MCP target {url!r}; "
        "allowed hosts are localhost, 127.0.0.1, and ::1 "
        "(pass allow_non_loopback=True to opt in)"
    )
