"""Unit and middleware tests for API error envelopes, X-Request-Id, and JSON logging (#304)."""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from mutiny_api.app import create_app
from mutiny_api.errors import (
    _code_for_status,
    error_body,
    http_exception_handler,
    raise_api,
    unhandled_exception_handler,
)
from mutiny_api.logging_setup import JsonFormatter, configure_logging


def _fake_request(request_id: str | None = None):
    state = SimpleNamespace()
    if request_id is not None:
        state.request_id = request_id
    return SimpleNamespace(state=state)


def test_error_body_and_code_for_status() -> None:
    plain = error_body(code="not_found", message="missing", status=404)
    assert plain == {
        "error": {"code": "not_found", "message": "missing", "status": 404}
    }

    full = error_body(
        code="bad_request",
        message="bad",
        status=400,
        request_id="req-123",
        details={"field": "x"},
    )
    assert full["error"]["request_id"] == "req-123"
    assert full["error"]["details"] == {"field": "x"}

    assert _code_for_status(404) == "not_found"
    assert _code_for_status(422) == "validation_error"
    assert _code_for_status(429) == "rate_limit_exceeded"
    assert _code_for_status(500) == "internal_error"
    assert _code_for_status(418) == "error"


def test_http_and_unhandled_exception_handlers() -> None:
    req = _fake_request("req-abc")
    with pytest.raises(HTTPException) as exc_info:
        raise_api(409, "custom_conflict", "already exists", details={"id": "1"})

    resp = asyncio.run(http_exception_handler(req, exc_info.value))  # type: ignore[arg-type]
    assert resp.status_code == 409
    assert resp.headers["X-Request-Id"] == "req-abc"
    payload = json.loads(resp.body)
    assert payload["error"] == {
        "code": "custom_conflict",
        "message": "already exists",
        "status": 409,
        "request_id": "req-abc",
        "details": {"id": "1"},
    }

    # String-detail HTTPException without state.request_id uses fallback status mapping.
    resp_plain = asyncio.run(
        http_exception_handler(_fake_request(None), HTTPException(status_code=404, detail="Not Found"))  # type: ignore[arg-type]
    )
    assert resp_plain.status_code == 404
    assert "X-Request-Id" not in resp_plain.headers
    assert json.loads(resp_plain.body)["error"]["code"] == "not_found"

    # Unhandled exception hides message/stack trace and emits internal_error + type only.
    boom = RuntimeError("db-secret-connection-string")
    resp_500 = asyncio.run(unhandled_exception_handler(req, boom))  # type: ignore[arg-type]
    assert resp_500.status_code == 500
    assert resp_500.headers["X-Request-Id"] == "req-abc"
    body_500 = json.loads(resp_500.body)
    assert body_500["error"]["code"] == "internal_error"
    assert body_500["error"]["request_id"] == "req-abc"
    assert body_500["error"]["details"] == {"type": "RuntimeError"}
    assert "db-secret-connection-string" not in resp_500.body.decode("utf-8")


def test_request_id_middleware_echoes_and_generates_across_200_404_422_500(
    tmp_path: Path,
) -> None:
    app = create_app(tmp_path / "errors.sqlite")

    @app.get("/api/_test_boom")
    def _boom() -> dict[str, str]:
        raise ValueError("sensitive internal trace detail")

    with TestClient(app, raise_server_exceptions=False) as client:
        # Supplied X-Request-Id is echoed on success and error envelopes.
        ok = client.get("/api/health", headers={"X-Request-Id": "caller-req-1"})
        assert ok.status_code == 200
        assert ok.headers["X-Request-Id"] == "caller-req-1"

        not_found = client.get(
            "/api/campaigns/does-not-exist",
            headers={"X-Request-Id": "caller-req-404"},
        )
        assert not_found.status_code == 404
        assert not_found.headers["X-Request-Id"] == "caller-req-404"
        assert not_found.json()["error"]["request_id"] == "caller-req-404"
        assert not_found.json()["error"]["code"] == "campaign_not_found"

        # Missing X-Request-Id is generated and attached to 422 and 500 responses.
        invalid = client.get("/api/campaigns", params={"limit": 0})
        assert invalid.status_code == 422
        gen_422 = invalid.headers.get("X-Request-Id")
        assert gen_422
        assert invalid.json()["error"]["code"] == "validation_error"
        assert invalid.json()["error"]["request_id"] == gen_422

        err_500 = client.get("/api/_test_boom")
        assert err_500.status_code == 500
        gen_500 = err_500.headers.get("X-Request-Id")
        assert gen_500
        body_500 = err_500.json()
        assert body_500["error"]["code"] == "internal_error"
        assert body_500["error"]["request_id"] == gen_500
        assert body_500["error"]["details"] == {"type": "ValueError"}
        assert "sensitive internal trace detail" not in err_500.text
        assert "Traceback" not in err_500.text


def test_json_formatter_and_configure_logging_idempotence() -> None:
    formatter = JsonFormatter()
    try:
        raise KeyError("missing_key")
    except KeyError:
        exc_info = sys.exc_info()

    record = logging.LogRecord(
        name="mutiny_api",
        level=logging.ERROR,
        pathname=__file__,
        lineno=42,
        msg="http %s",
        args=("failed",),
        exc_info=exc_info,
    )
    record.request_id = "req-log-1"
    record.campaign_id = "camp-1"
    record.path = "/api/health"
    record.method = "GET"
    record.status = 500
    record.ms = 3.25

    formatted = json.loads(formatter.format(record))
    assert formatted["level"] == "ERROR"
    assert formatted["logger"] == "mutiny_api"
    assert formatted["msg"] == "http failed"
    assert formatted["request_id"] == "req-log-1"
    assert formatted["campaign_id"] == "camp-1"
    assert formatted["path"] == "/api/health"
    assert formatted["method"] == "GET"
    assert formatted["status"] == 500
    assert formatted["ms"] == 3.25
    assert "KeyError" in formatted["exc_info"]

    logger = logging.getLogger("mutiny_api")
    saved_handlers = list(logger.handlers)
    saved_level = logger.level
    saved_propagate = logger.propagate
    try:
        logger.handlers.clear()
        configure_logging()
        configure_logging()
        assert len(logger.handlers) == 1
        assert isinstance(logger.handlers[0].formatter, JsonFormatter)
        assert logger.propagate is False
    finally:
        logger.handlers.clear()
        logger.handlers.extend(saved_handlers)
        logger.setLevel(saved_level)
        logger.propagate = saved_propagate


def test_health_reports_degraded_when_sqlite_is_closed_or_query_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = create_app(tmp_path / "health_degraded.sqlite")
    with TestClient(app, raise_server_exceptions=False) as client:
        ok = client.get("/api/health")
        assert ok.status_code == 200
        assert ok.json()["status"] == "ok"
        assert ok.json()["db"] is True

        # Failure inside list_running_campaigns() even if ping() succeeded
        def _broken_running() -> list[dict[str, object]]:
            raise RuntimeError("corrupt campaigns index")

        monkeypatch.setattr(app.state.repo, "list_running_campaigns", _broken_running)
        degraded_query = client.get("/api/health")
        assert degraded_query.status_code == 200
        body_q = degraded_query.json()
        assert body_q["status"] == "degraded"
        assert body_q["db"] is False
        assert body_q["running_campaigns"] == 0
        assert body_q["db_latency_ms"] is None

        # Closed SQLite connection
        monkeypatch.undo()
        app.state.repo.conn.close()
        degraded_closed = client.get("/api/health")
        assert degraded_closed.status_code == 200
        body_c = degraded_closed.json()
        assert body_c["status"] == "degraded"
        assert body_c["db"] is False
        assert body_c["running_campaigns"] == 0
