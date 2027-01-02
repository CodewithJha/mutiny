"""Ensure campaign SSE stream emits id: lines and honors Last-Event-ID on reconnect (#283)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from mutiny_api.app import create_app


def test_sse_emits_id_lines_and_resumes_from_last_event_id_header(
    tmp_path: Path,
) -> None:
    app = create_app(tmp_path / "sse_resume.sqlite")
    with TestClient(app) as client:
        cid = "camp-sse-resume"
        assert (
            client.post(
                "/api/ingest/v1/campaigns",
                json={
                    "schema_version": 1,
                    "redaction": {"applied": True},
                    "campaign_id": cid,
                    "local_project_key": "proj-sse-resume",
                    "attestation": True,
                    "config": {},
                },
            ).status_code
            == 201
        )
        assert (
            client.post(
                f"/api/ingest/v1/campaigns/{cid}/batch",
                json={
                    "schema_version": 1,
                    "redaction": {"applied": True},
                    "campaign_id": cid,
                    "events": [
                        {"event_id": "e1", "type": "campaign.started", "payload": {}},
                        {"event_id": "e2", "type": "generation.started", "payload": {"generation": 0}},
                    ],
                },
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/api/ingest/v1/campaigns/{cid}/complete",
                json={
                    "schema_version": 1,
                    "redaction": {"applied": True},
                    "status": "completed",
                    "metrics": {"violated": False},
                },
            ).status_code
            == 200
        )

        # Initial stream from after_id=0 includes id: lines for both persisted events.
        full_text = client.get(f"/api/campaigns/{cid}/events?after_id=0").text
        id_lines = [line for line in full_text.splitlines() if line.startswith("id: ")]
        assert len(id_lines) == 2
        first_id = int(id_lines[0].split(": ", 1)[1])
        second_id = int(id_lines[1].split(": ", 1)[1])
        assert second_id > first_id

        # Browser EventSource reconnect hits original ?after_id=0 URL with Last-Event-ID header.
        resumed = client.get(
            f"/api/campaigns/{cid}/events?after_id=0",
            headers={"Last-Event-ID": str(first_id)},
        ).text
        resumed_ids = [int(line.split(": ", 1)[1]) for line in resumed.splitlines() if line.startswith("id: ")]
        assert resumed_ids == [second_id]
