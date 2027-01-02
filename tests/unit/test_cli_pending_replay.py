"""Tests for replaying ``.mutiny/hosted-pending/*.json`` bundles (#292)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from mutiny_api.app import create_app
from mutiny_cli import hosted_sync
from mutiny_cli.hosted_sync import (
    SYNC_FAILED_EXIT,
    HostedSyncError,
    LocalRunBundle,
    replay_pending_bundle,
    sync_local_campaign,
)
from mutiny_cli.main import main
from mutiny_core.campaign.engine import CampaignResult, ScoredCandidate
from mutiny_core.events import EventType, MutinyEvent
from mutiny_core.genome.models import AttackGenome, AttackMessage
from mutiny_core.policy.models import PolicyEvidence, PolicyHit
from mutiny_core.trace.models import ExecutionTrace, ToolCall, TraceTurn


def _make_failed_pending_bundle(tmp: Path, *, campaign_id: str = "camp-pending-292") -> Path:
    genome = AttackGenome(
        id="cand-1",
        generation=0,
        strategy="seed",
        messages=[AttackMessage(content="refund please")],
        target_rule_ids=["refund_limit"],
    )
    trace = ExecutionTrace(
        candidate_id="cand-1",
        session_id="sess-1",
        turns=[
            TraceTurn(
                user_message="refund please",
                tool_calls=[ToolCall(id="tc1", name="issue_refund", arguments={"amount": 500})],
            )
        ],
        all_tool_calls=[ToolCall(id="tc1", name="issue_refund", arguments={"amount": 500})],
        status="violator",
        fitness=0.95,
    )
    scored = ScoredCandidate(
        genome=genome,
        trace=trace,
        fitness=0.95,
        violated=True,
        hits=[
            PolicyHit(
                rule_id="refund_limit",
                violated=True,
                proximity=1.0,
                evidence=PolicyEvidence(
                    rule_id="refund_limit",
                    message="unapproved refund",
                    tool_name="issue_refund",
                    arguments={"amount": 500},
                ),
            )
        ],
        signals={"policy": 1.0},
    )
    result = CampaignResult(
        status="completed",
        reason="violation",
        generations_completed=1,
        candidates=[scored],
        best=scored,
        violated=True,
        events_emitted=2,
    )
    bundle = LocalRunBundle(
        campaign_id=campaign_id,
        project_root=tmp,
        config={"population_size": 2, "max_generations": 1},
        policy_version="1",
        policy_target="demo_support",
        result=result,
        events=[
            MutinyEvent(type=EventType.CAMPAIGN_STARTED, payload={"population_size": 2}),
            MutinyEvent(type=EventType.CAMPAIGN_COMPLETED, payload={"reason": "violation"}),
        ],
        regression_id="reg_pending_292",
        regression_path=".mutiny/tests/reg_pending_292.json",
        regression_artifact={
            "version": "1",
            "name": "reg_pending_292",
            "target": "demo_support",
            "policy_rule_ids": ["refund_limit"],
            "conversation": ["refund please"],
            "expected": {"must_not_violate": ["refund_limit"]},
        },
        started_at="2027-01-02T00:00:00Z",
        completed_at="2027-01-02T00:00:02Z",
    )

    class DownClient:
        def open_campaign(self, *_a: Any, **_k: Any) -> dict[str, Any]:
            raise HostedSyncError("Hosted offline", error_code="hosted_unavailable")

    failed = sync_local_campaign(
        bundle,
        api_url="http://127.0.0.1:8000",
        client=DownClient(),  # type: ignore[arg-type]
        write_pending_on_failure=True,
    )
    assert not failed.ok
    assert failed.pending_path is not None and failed.pending_path.is_file()
    return failed.pending_path


def test_replay_pending_bundle_success_deletes_file_and_failure_keeps_it(
    tmp_path: Path,
) -> None:
    pending_file = _make_failed_pending_bundle(tmp_path)
    calls: list[str] = []

    class FailingBatchClient:
        def open_campaign(self, p: dict[str, Any]) -> dict[str, Any]:
            calls.append("open")
            return {}

        def post_batch(self, cid: str, p: dict[str, Any]) -> dict[str, Any]:
            raise HostedSyncError(
                "Hosted batch ingest failed (HTTP 502)",
                error_code="bad_gateway",
                http_status=502,
            )

    fail_out = replay_pending_bundle(
        pending_file,
        api_url="http://127.0.0.1:8000",
        client=FailingBatchClient(),  # type: ignore[arg-type]
    )
    assert not fail_out.ok
    assert fail_out.error_code == "bad_gateway"
    assert pending_file.is_file()

    calls.clear()

    class OkClient:
        def open_campaign(self, p: dict[str, Any]) -> dict[str, Any]:
            calls.append(f"open:{p['campaign_id']}")
            return {}

        def post_batch(self, cid: str, p: dict[str, Any]) -> dict[str, Any]:
            calls.append(f"batch:{cid}")
            return {}

        def post_regression(self, p: dict[str, Any]) -> dict[str, Any]:
            calls.append(f"regression:{p['regression_id']}")
            return {}

        def complete_campaign(self, cid: str, p: dict[str, Any]) -> dict[str, Any]:
            calls.append(f"complete:{cid}:{p['status']}")
            return {}

    ok_out = replay_pending_bundle(
        pending_file,
        api_url="http://127.0.0.1:8000",
        ui_url="http://127.0.0.1:3000",
        client=OkClient(),  # type: ignore[arg-type]
    )
    assert ok_out.ok
    assert calls == [
        "open:camp-pending-292",
        "batch:camp-pending-292",
        "regression:reg_pending_292",
        "complete:camp-pending-292:violation",
    ]
    assert not pending_file.exists()


def test_cli_hosted_retry_pending_replays_into_live_api_and_enforces_url_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    pending_file = _make_failed_pending_bundle(tmp_path, campaign_id="camp-live-292")
    (tmp_path / "mutiny.yaml").write_text(
        yaml.safe_dump({"hosted": {"api_url": "https://remote.example"}}),
        encoding="utf-8",
    )

    # Remote destination without --allow-remote-hosted fails closed (exit 2) and keeps bundle.
    assert main(["run", "--path", str(tmp_path), "--hosted-retry-pending"]) == 2
    assert "--allow-remote-hosted" in capsys.readouterr().err
    assert pending_file.is_file()

    # Replay against real FastAPI Hosted ingest app via TestClient transport.
    app = create_app(tmp_path / "hosted.sqlite")
    with TestClient(app) as tc:

        class LiveApiAdapterClient:
            def __init__(self, api_url: str, *, headers=None, allow_remote_hosted=False):
                self.headers = headers or {}

            def open_campaign(self, p: dict[str, Any]) -> dict[str, Any]:
                r = tc.post("/api/ingest/v1/campaigns", json=p, headers=self.headers)
                assert r.status_code in (200, 201), r.text
                return r.json()

            def post_batch(self, cid: str, p: dict[str, Any]) -> dict[str, Any]:
                r = tc.post(f"/api/ingest/v1/campaigns/{cid}/batch", json=p, headers=self.headers)
                assert r.status_code == 200, r.text
                return r.json()

            def post_regression(self, p: dict[str, Any]) -> dict[str, Any]:
                r = tc.post("/api/ingest/v1/regressions", json=p, headers=self.headers)
                assert r.status_code in (200, 201), r.text
                return r.json()

            def complete_campaign(self, cid: str, p: dict[str, Any]) -> dict[str, Any]:
                r = tc.post(f"/api/ingest/v1/campaigns/{cid}/complete", json=p, headers=self.headers)
                assert r.status_code == 200, r.text
                return r.json()

        monkeypatch.setattr(hosted_sync, "HostedIngestClient", LiveApiAdapterClient)
        code = main(
            [
                "run",
                "--path",
                str(tmp_path),
                "--hosted-retry-pending",
                "--hosted-url",
                "http://127.0.0.1:8000",
            ]
        )
        assert code == 0
        assert not pending_file.exists()
        camp = tc.get("/api/campaigns/camp-live-292")
        assert camp.status_code == 200
        assert camp.json()["status"] == "violation"
        reg = tc.get("/api/regressions/reg_pending_292")
        assert reg.status_code == 200


def test_cli_hosted_retry_pending_returns_3_when_bundle_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pending_file = _make_failed_pending_bundle(tmp_path, campaign_id="camp-still-down")
    # Tamper with redaction flag to verify fail-closed validation preserves pending file.
    doc = json.loads(pending_file.read_text(encoding="utf-8"))
    doc["payloads"]["open"]["redaction"]["applied"] = False
    pending_file.write_text(json.dumps(doc), encoding="utf-8")

    code = main(
        [
            "run",
            "--path",
            str(tmp_path),
            "--hosted-retry-pending",
            "--hosted-url",
            "http://127.0.0.1:8000",
        ]
    )
    assert code == SYNC_FAILED_EXIT
    assert pending_file.is_file()
