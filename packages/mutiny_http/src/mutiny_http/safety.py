"""Authorized-target checks for HTTP agents (loopback by default)."""

from __future__ import annotations

from urllib.parse import urlparse

# Literal hosts treated as local without DNS. Matches Mutiny's authorized-testing
# posture: localhost / 127.0.0.1 / ::1 only unless the caller opts in.
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class UnauthorizedTargetError(ValueError):
    """Raised when an HTTP target is not an authorized loopback URL."""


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
    """Fail closed unless the URL is loopback or the caller opted in.

    Only ``http`` / ``https`` URLs are accepted. Hostnames other than
    ``localhost`` are not resolved, so a name that happens to point at
    loopback is treated as non-loopback.
    """
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise UnauthorizedTargetError(
            f"HTTP adapter requires an http(s) URL, got {url!r}"
        )
    host = normalize_target_host(parsed.hostname)
    if not host:
        raise UnauthorizedTargetError(f"HTTP adapter URL is missing a host: {url!r}")
    if host in _LOOPBACK_HOSTS:
        return
    if allow_non_loopback:
        return
    raise UnauthorizedTargetError(
        f"refusing non-loopback HTTP target {url!r}; "
        "allowed hosts are localhost, 127.0.0.1, and ::1 "
        "(pass allow_non_loopback=True to opt in)"
    )
