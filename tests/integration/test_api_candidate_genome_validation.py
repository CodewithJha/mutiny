"""Ensure minimize/regression return 400 invalid_candidate_genome on malformed genomes (#266)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from mutiny_api.app import create_app


def test_minimize_and_regression_return_400_on_malformed_ingested_genome(
    tmp_path: Path,
) -> None:
    app = create_app(tmp_path / "bad_genome.sqlite")
    with TestClient(app) as client:
        cid = "camp-bad-genome"
        opened = client.post(
            "/api/ingest/v1/campaigns",
            json={
                "schema_version": 1,
                "redaction": {"applied": True},
                "campaign_id": cid,
                "local_project_key": "proj-bad",
                "attestation": True,
                "config": {},
            },
        )
        assert opened.status_code == 201, opened.text

        batched = client.post(
            f"/api/ingest/v1/campaigns/{cid}/batch",
            json={
                "schema_version": 1,
                "redaction": {"applied": True},
                "campaign_id": cid,
                "artifacts": [
                    {
                        "kind": "candidate",
                        "id": "cand-malformed",
                        "body": {
                            "genome": {"bogus": 1},
                            "hits": [{"rule_id": "refund_limit", "violated": True}],
                        },
                    }
                ],
            },
        )
        assert batched.status_code == 200, batched.text

        r_min = client.post(
            "/api/candidates/cand-malformed/minimize",
            json={"target_rule_ids": ["refund_limit"]},
        )
        assert r_min.status_code == 400, r_min.text
        assert r_min.json()["error"]["code"] == "invalid_candidate_genome"

        r_reg = client.post(
            "/api/candidates/cand-malformed/regression",
            json={"name": "bad_reg", "target_rule_ids": ["refund_limit"]},
        )
        assert r_reg.status_code == 400, r_reg.text
        assert r_reg.json()["error"]["code"] == "invalid_candidate_genome"
