"""Ensure GET /api/campaigns?violation= agrees with derived violation field (#267)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from mutiny_api.app import create_app
from mutiny_api.db import connect
from mutiny_api.repository import Repository


def test_campaigns_violation_filter_matches_derived_violation_field(tmp_path: Path) -> None:
    db_path = tmp_path / "violation_filter.sqlite"
    app = create_app(db_path)
    with TestClient(app) as client:
        # 1. Ingested completed campaign with metrics.violated = true
        for cid, violated in (("ingested-violated", True), ("ingested-clean", False)):
            r_open = client.post(
                "/api/ingest/v1/campaigns",
                json={
                    "schema_version": 1,
                    "redaction": {"applied": True},
                    "campaign_id": cid,
                    "local_project_key": "proj-v",
                    "attestation": True,
                    "config": {},
                },
            )
            assert r_open.status_code == 201, r_open.text
            r_comp = client.post(
                f"/api/ingest/v1/campaigns/{cid}/complete",
                json={
                    "schema_version": 1,
                    "redaction": {"applied": True},
                    "status": "completed",
                    "metrics": {"violated": violated},
                },
            )
            assert r_comp.status_code == 200, r_comp.text

        # 2. Harness-style status='violation' campaign row
        conn = connect(db_path)
        try:
            repo = Repository(conn)
            repo.create_campaign("harness-violation", {"target": "in_process_demo"}, status="violation")
        finally:
            conn.close()

        all_camps = client.get("/api/campaigns").json()["campaigns"]
        expected_true = {c["id"] for c in all_camps if c["violation"] is True}
        expected_false = {c["id"] for c in all_camps if c["violation"] is False}
        assert expected_true == {"ingested-violated", "harness-violation"}
        assert expected_false == {"ingested-clean"}

        only_true = client.get("/api/campaigns", params={"violation": "true"}).json()["campaigns"]
        only_false = client.get("/api/campaigns", params={"violation": "false"}).json()["campaigns"]
        assert {c["id"] for c in only_true} == expected_true
        assert all(c["violation"] is True for c in only_true)
        assert {c["id"] for c in only_false} == expected_false
        assert all(c["violation"] is False for c in only_false)
