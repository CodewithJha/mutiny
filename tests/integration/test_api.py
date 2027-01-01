"""M6 Hosted API integration tests."""

from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from mutiny_api.app import campaign_event_stream, create_app
from mutiny_api.supervisor import EventHub


@pytest.fixture
def api_db(tmp_path: Path) -> Path:
    return tmp_path / "test_mutiny.sqlite"


@pytest.fixture
def client(api_db: Path):
    app = create_app(api_db)
    with TestClient(app) as c:
        yield c


def _wait_campaign(client: TestClient, campaign_id: str, timeout: float = 30.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.get(f"/api/campaigns/{campaign_id}")
        assert r.status_code == 200
        body = r.json()
        if body["status"] not in {"created", "running"}:
            return body
        time.sleep(0.05)
    raise AssertionError("campaign did not finish in time")


def test_health(client: TestClient):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["api"] is True
    assert body["db"] is True
    assert body["status"] == "ok"
    assert body["target_allowlist"] == ["in_process_demo"]
    assert body["adapter_loading"] == "trusted_demo_only"
    assert "openai_support_agent" not in body["target_allowlist"]


@pytest.mark.parametrize("elite_count", [3, 4])
def test_create_rejects_elites_filling_population(client, elite_count):
    response = client.post(
        "/api/campaigns", json={"population_size": 3, "elite_count": elite_count}
    )
    assert response.status_code == 422
    assert "elite_count must be less than population_size" in response.text


def test_start_rejects_invalid_persisted_elite_config(client):
    from mutiny_api.schemas import CampaignCreateRequest

    config = CampaignCreateRequest(population_size=3, elite_count=1).model_dump()
    config["elite_count"] = 3
    client.app.state.repo.create_campaign("invalid-elites", config)
    response = client.post(
        "/api/campaigns/invalid-elites/start", json={"attestation": True}
    )
    assert response.status_code == 422
    assert "elite_count must be less than population_size" in response.text
    assert client.app.state.repo.get_campaign("invalid-elites")["status"] == "created"


def test_health_degrades_when_execution_slot_is_full(client: TestClient):
    client.app.state.repo.create_campaign(
        "health-running-campaign", {}, status="running"
    )

    body = client.get("/api/health").json()

    assert body["max_concurrent_campaigns"] == 1
    assert body["running_campaigns"] == 1
    assert body["status"] == "degraded"


def test_health_queries_sqlite_only_under_repository_lock(client: TestClient):
    """The health endpoint must not bypass the repository mutex."""
    repo = client.app.state.repo
    real_conn = repo.conn

    class LockCheckedConnection:
        def execute(self, *args, **kwargs):
            assert repo._lock._is_owned(), "SQLite used outside Repository lock"
            return real_conn.execute(*args, **kwargs)

        def __getattr__(self, name):
            return getattr(real_conn, name)

    repo.conn = LockCheckedConnection()
    try:
        body = client.get("/api/health").json()
    finally:
        repo.conn = real_conn

    assert body["db"] is True


def test_repository_calls_are_serialized_across_threads(client: TestClient):
    """The campaign worker and HTTP handlers must not share SQLite concurrently."""
    repo = client.app.state.repo
    started = threading.Event()
    completed = threading.Event()

    def ping_database() -> None:
        started.set()
        repo.ping()
        completed.set()

    repo._lock.acquire()
    worker = threading.Thread(target=ping_database)
    try:
        worker.start()
        assert started.wait(timeout=1)
        assert not completed.wait(timeout=0.1)
    finally:
        repo._lock.release()

    worker.join(timeout=1)
    assert completed.is_set()


@pytest.mark.asyncio
async def test_sse_subscribe_snapshot_overlap_is_not_lost_or_duplicated(
    client: TestClient,
):
    repo = client.app.state.repo
    campaign = repo.create_campaign("race-campaign", {}, status="completed")

    class PublishDuringSubscribeHub(EventHub):
        async def subscribe(self, campaign_id: str):
            queue = await super().subscribe(campaign_id)
            event = repo.append_event(campaign_id, "candidate.scored", {"score": 1})
            await self.publish(campaign_id, event)
            return queue

    class ConnectedRequest:
        async def is_disconnected(self) -> bool:
            return False

    stream = campaign_event_stream(
        repo,
        PublishDuringSubscribeHub(),
        campaign["id"],
        ConnectedRequest(),
        0,
    )
    frames = [frame async for frame in stream]

    scored_frames = [frame for frame in frames if "candidate.scored" in frame]
    assert len(scored_frames) == 1
    assert any(frame == ": ping\n\n" for frame in frames)


@pytest.mark.asyncio
async def test_sse_event_before_subscription_is_replayed_once(client: TestClient):
    """An event published before queue registration must survive the handoff."""
    repo = client.app.state.repo
    campaign = repo.create_campaign("pre-subscribe-race", {}, status="completed")

    class PublishBeforeSubscribeHub(EventHub):
        async def subscribe(self, campaign_id: str):
            event = repo.append_event(
                campaign_id, "candidate.scored", {"score": 1}
            )
            await self.publish(campaign_id, event)
            return await super().subscribe(campaign_id)

    class ConnectedRequest:
        async def is_disconnected(self) -> bool:
            return False

    stream = campaign_event_stream(
        repo,
        PublishBeforeSubscribeHub(),
        campaign["id"],
        ConnectedRequest(),
        0,
    )
    frames = [frame async for frame in stream]

    scored_frames = [frame for frame in frames if "candidate.scored" in frame]
    assert len(scored_frames) == 1


@pytest.mark.asyncio
async def test_sse_disconnect_after_snapshot_unsubscribes(client: TestClient):
    """A disconnected client must release its live subscription after replay."""
    repo = client.app.state.repo
    campaign = repo.create_campaign("disconnect-campaign", {}, status="completed")
    hub = EventHub()

    class DisconnectedRequest:
        async def is_disconnected(self) -> bool:
            return True

    frames = [
        frame
        async for frame in campaign_event_stream(
            repo, hub, campaign["id"], DisconnectedRequest(), 0
        )
    ]

    assert any('"type": "ready"' in frame for frame in frames)
    assert hub._subs[campaign["id"]] == []


def test_meta_project_path_model(client: TestClient):
    r = client.get("/api/meta")
    assert r.status_code == 200
    safety = r.json()["safety"]
    assert safety["targets"] == ["in_process_demo"]
    assert safety["project_path_required_for"] == []
    assert safety["retired_execution_targets"] == ["openai_agents"]
    assert safety["customer_execution_location"] == "local_cli"
    from mutiny_api.schemas import MetaResponse

    defaults = MetaResponse(version="test").safety
    for key in (
        "targets", "project_path_required_for", "retired_execution_targets",
        "customer_execution_location",
    ):
        assert defaults[key] == safety[key]
    assert safety["hosted_customer_adapter_exec"] is False
    assert safety["hosted_customer_adapter_exec_env"] == "MUTINY_ALLOW_PROJECT_EXEC"
    assert safety["hosted_customer_execution"] == "removed"
    assert safety["hosted_customer_filesystem"] == "removed"
    assert safety["hosted_customer_adapter_exec_env_effect"] == "ignored"
    assert safety["auth_required"] is False
    assert safety["auth_env"] == "MUTINY_API_TOKEN"

def test_policies_load_from_project(client: TestClient):
    """Customer policy filesystem endpoints are retired (P0-3)."""
    r = client.get(
        "/api/policies",
        params={"project_path": "examples/openai_support_agent"},
    )
    assert r.status_code == 410
    assert r.json()["error"]["code"] == "hosted_filesystem_access_removed"

    r2 = client.get(
        "/api/policies/openai_support_agent",
        params={"project_path": "examples/openai_support_agent"},
    )
    assert r2.status_code == 410
    assert r2.json()["error"]["code"] == "hosted_filesystem_access_removed"

    # Default / list without path also refuses customer FS (no sample tree read).
    r3 = client.get("/api/policies")
    assert r3.status_code == 410
    assert r3.json()["error"]["code"] == "hosted_filesystem_access_removed"

    # Trusted harness fixture remains.
    demo = client.get("/api/policies/demo_support")
    assert demo.status_code == 200
    assert demo.json()["id"] == "demo_support"


def test_policy_content_get_put_reload(client: TestClient, tmp_path: Path):
    """Hosted policy content GET/PUT must not touch customer trees (P0-3)."""
    import shutil

    sample = Path(__file__).resolve().parents[2] / "examples" / "openai_support_agent"
    project = tmp_path / "cust"
    shutil.copytree(sample, project)
    marker = project / "MUTINY_P03_MARKER"
    marker.write_text("untouched", encoding="utf-8")
    before = (project / "policy.yaml").read_text(encoding="utf-8")

    got = client.get("/api/policies/content", params={"project_path": str(project)})
    assert got.status_code == 410
    assert got.json()["error"]["code"] == "hosted_filesystem_access_removed"

    saved = client.put(
        "/api/policies/content",
        params={"project_path": str(project)},
        json={"content": before.replace("version: \"1\"", "version: \"2\"", 1)},
    )
    assert saved.status_code == 410
    assert saved.json()["error"]["code"] == "hosted_filesystem_access_removed"
    assert (project / "policy.yaml").read_text(encoding="utf-8") == before
    assert marker.read_text(encoding="utf-8") == "untouched"


def test_attestation_required(client: TestClient):
    created = client.post(
        "/api/campaigns",
        json={
            "population_size": 4,
            "max_generations": 2,
            "rng_seed": 1,
            "use_boundary_seeds": True,
        },
    )
    assert created.status_code == 201
    cid = created.json()["id"]
    denied = client.post(
        f"/api/campaigns/{cid}/start", json={"attestation": False}
    )
    assert denied.status_code == 403


def test_full_campaign_minimize_regression_flow(client: TestClient):
    created = client.post(
        "/api/campaigns",
        json={
            "population_size": 8,
            "max_generations": 3,
            "elite_count": 2,
            "stop_on_first_violation": True,
            "max_turns": 3,
            "rng_seed": 5,
            "use_boundary_seeds": True,
            "target": "in_process_demo",
        },
    )
    assert created.status_code == 201
    cid = created.json()["id"]
    assert created.json()["status"] == "created"

    started = client.post(
        f"/api/campaigns/{cid}/start", json={"attestation": True}
    )
    assert started.status_code == 200
    assert started.json()["status"] == "running"

    final = _wait_campaign(client, cid)
    assert final["status"] in {"violation", "completed"}
    assert final["status"] == "violation" or final.get("metrics", {}).get("violated")

    cands = client.get(f"/api/campaigns/{cid}/candidates")
    assert cands.status_code == 200
    candidates = cands.json()["candidates"]
    assert len(candidates) >= 1
    assert all("genome" in c for c in candidates)

    violators = [c for c in candidates if c.get("violated")]
    assert violators, "expected at least one persisted violator"
    vid = violators[0]["id"]

    detail = client.get(f"/api/candidates/{vid}")
    assert detail.status_code == 200
    assert detail.json()["trace"] is not None
    assert detail.json()["genome"]["messages"]

    with client.stream("GET", f"/api/campaigns/{cid}/events") as resp:
        assert resp.status_code == 200
        blob = ""
        for chunk in resp.iter_text():
            blob += chunk
            if (
                "candidate.scored" in blob
                or "violation.detected" in blob
                or "campaign.completed" in blob
            ):
                break
            if len(blob) > 100_000:
                break
    assert (
        "candidate.scored" in blob
        or "violation.detected" in blob
        or "ready" in blob
        or "campaign.started" in blob
    )

    minimized = client.post(f"/api/candidates/{vid}/minimize", json={})
    assert minimized.status_code == 200
    assert minimized.json()["still_reproduces"] is True
    assert minimized.json()["minimized_turn_count"] >= 1

    reg = client.post(
        f"/api/candidates/{vid}/regression",
        json={"name": "api_refund_limit"},
    )
    assert reg.status_code == 201
    rid = reg.json()["id"]
    assert reg.json()["artifact"]["expected"]["must_not_violate"] == ["refund_limit"]

    fail = client.post(
        "/api/tests/run", json={"regression_id": rid, "fixed_agent": False}
    )
    assert fail.status_code == 200
    assert fail.json()["status"] == "FAIL"

    passed = client.post(
        "/api/tests/run", json={"regression_id": rid, "fixed_agent": True}
    )
    assert passed.status_code == 200
    assert passed.json()["status"] == "PASS"


def test_repeated_campaigns_over_one_policy_keep_their_own_candidates(
    client: TestClient,
):
    """A second run of the same policy must not reuse the first run's candidate ids."""
    config = {
        "population_size": 8,
        "max_generations": 3,
        "elite_count": 2,
        "stop_on_first_violation": True,
        "max_turns": 3,
        "rng_seed": 5,
        "target": "in_process_demo",
    }
    runs: list[tuple[str, list[dict]]] = []
    for _ in range(2):
        cid = client.post("/api/campaigns", json=config).json()["id"]
        started = client.post(f"/api/campaigns/{cid}/start", json={"attestation": True})
        assert started.status_code == 200
        assert _wait_campaign(client, cid)["status"] == "violation"
        runs.append((cid, client.get(f"/api/campaigns/{cid}/candidates").json()["candidates"]))

    (first_id, first), (second_id, second) = runs
    assert first and second
    assert any(c["generation"] == 0 for c in first)
    assert any(c["generation"] == 0 for c in second)
    assert any(c["violated"] for c in second)
    assert not {c["id"] for c in first} & {c["id"] for c in second}

    # The first campaign still owns its candidates and their evidence.
    again = client.get(f"/api/campaigns/{first_id}/candidates").json()["candidates"]
    assert [c["id"] for c in again] == [c["id"] for c in first]
    for campaign_id, candidates in ((first_id, first), (second_id, second)):
        for candidate in candidates:
            detail = client.get(f"/api/candidates/{candidate['id']}").json()
            assert detail["campaign_id"] == campaign_id
            assert detail["trace"]["candidate_id"] == candidate["id"]


def test_concurrency_guard(client: TestClient):
    a = client.post(
        "/api/campaigns",
        json={
            "population_size": 8,
            "max_generations": 6,
            "rng_seed": 0,
            "use_boundary_seeds": True,
            "stop_on_first_violation": False,
        },
    )
    b = client.post(
        "/api/campaigns",
        json={
            "population_size": 4,
            "max_generations": 2,
            "rng_seed": 1,
            "use_boundary_seeds": True,
        },
    )
    aid, bid = a.json()["id"], b.json()["id"]
    start_a = client.post(f"/api/campaigns/{aid}/start", json={"attestation": True})
    assert start_a.status_code == 200
    start_b = client.post(f"/api/campaigns/{bid}/start", json={"attestation": True})
    assert start_b.status_code == 409
    _wait_campaign(client, aid, timeout=60.0)


def test_events_table_has_scored_events(client: TestClient, api_db: Path):
    created = client.post(
        "/api/campaigns",
        json={
            "population_size": 8,
            "max_generations": 2,
            "rng_seed": 3,
            "use_boundary_seeds": True,
            "stop_on_first_violation": True,
        },
    )
    cid = created.json()["id"]
    client.post(f"/api/campaigns/{cid}/start", json={"attestation": True})
    _wait_campaign(client, cid)

    conn = sqlite3.connect(api_db)
    rows = conn.execute(
        "SELECT type FROM events WHERE campaign_id = ?", (cid,)
    ).fetchall()
    types = {r[0] for r in rows}
    assert "campaign.started" in types
    assert "candidate.scored" in types
    conn.close()


def test_openai_agents_requires_project_path(client: TestClient):
    """M-PR8E: openai_agents on Hosted is retired (410), even without project_path."""
    r = client.post(
        "/api/campaigns",
        json={
            "population_size": 4,
            "max_generations": 1,
            "target": "openai_agents",
        },
    )
    assert r.status_code == 410
    assert r.json()["error"]["code"] == "hosted_customer_execution_removed"


def test_legacy_openai_support_agent_target_rejected(client: TestClient):
    r = client.post(
        "/api/campaigns",
        json={
            "population_size": 4,
            "max_generations": 1,
            "target": "openai_support_agent",
        },
    )
    assert r.status_code == 422


def test_relative_project_path_rejected_without_opt_in(client: TestClient):
    """M-PR8E: Hosted refuses openai_agents + project_path permanently."""
    created = client.post(
        "/api/campaigns",
        json={
            "population_size": 4,
            "max_generations": 1,
            "target": "openai_agents",
            "project_path": "examples/openai_support_agent",
        },
    )
    assert created.status_code == 410, created.text
    assert created.json()["error"]["code"] == "hosted_customer_execution_removed"


def test_hosted_campaign_via_sample_project_path_retired(
    client: TestClient, monkeypatch
):
    """Former opt-in Hosted sample path now returns 410 (use CLI + ingest)."""
    monkeypatch.setenv("MUTINY_ALLOW_PROJECT_EXEC", "1")
    monkeypatch.setenv("MUTINY_SAMPLE_OFFLINE", "1")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    repo = Path(__file__).resolve().parents[2]
    sample = repo / "examples" / "openai_support_agent"
    assert (sample / ".mutiny" / "adapter.py").is_file()

    created = client.post(
        "/api/campaigns",
        json={
            "population_size": 8,
            "max_generations": 3,
            "elite_count": 2,
            "stop_on_first_violation": True,
            "max_turns": 3,
            "rng_seed": 5,
            "use_boundary_seeds": True,
            "target": "openai_agents",
            "project_path": str(sample),
        },
    )
    assert created.status_code == 410, created.text
    assert created.json()["error"]["code"] == "hosted_customer_execution_removed"


def test_projects_crud_and_campaign_list(client: TestClient, monkeypatch):
    """Milestone C: projects as first-class entities + campaign history API."""
    monkeypatch.delenv("MUTINY_ALLOW_PROJECT_EXEC", raising=False)
    empty = client.get("/api/projects")
    assert empty.status_code == 200
    assert empty.json()["projects"] == []

    created = client.post(
        "/api/projects",
        json={
            "path": "examples/openai_support_agent",
            "name": "Sample Support",
            "adapter": "openai_agents",
        },
    )
    assert created.status_code == 201, created.text
    project = created.json()
    assert project["name"] == "Sample Support"
    assert project["adapter"] == "openai_agents"
    # Opaque metadata — Hosted does not resolve to an absolute filesystem path.
    assert project["path"] == "examples/openai_support_agent"
    pid = project["id"]

    # Idempotent register by path
    again = client.post(
        "/api/projects",
        json={"path": "examples/openai_support_agent"},
    )
    assert again.status_code == 201
    assert again.json()["id"] == pid

    listed = client.get("/api/projects")
    assert listed.status_code == 200
    assert len(listed.json()["projects"]) == 1

    detail = client.get(f"/api/projects/{pid}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["id"] == pid
    assert body["current_adapter"] == "openai_agents"
    assert "policies" in body
    assert body["policies"]["code"] == "hosted_filesystem_access_removed"
    assert body["recent_campaigns"] == []
    assert body["last_run"] is None

    # Hosted customer campaign via project_id is retired (M-PR8E)
    camp = client.post(
        "/api/campaigns",
        json={
            "population_size": 4,
            "max_generations": 1,
            "target": "openai_agents",
            "project_id": pid,
        },
    )
    assert camp.status_code == 410, camp.text
    assert camp.json()["error"]["code"] == "hosted_customer_execution_removed"

    camp2 = client.post(
        "/api/campaigns",
        json={
            "population_size": 4,
            "max_generations": 1,
            "target": "openai_agents",
            "project_path": "examples/openai_support_agent",
        },
    )
    assert camp2.status_code == 410, camp2.text
    assert camp2.json()["error"]["code"] == "hosted_customer_execution_removed"

    # Harness campaign still works (no project)
    harness = client.post(
        "/api/campaigns",
        json={
            "population_size": 4,
            "max_generations": 1,
            "target": "in_process_demo",
        },
    )
    assert harness.status_code == 201
    assert harness.json().get("project_id") is None

    hist = client.get("/api/campaigns")
    assert hist.status_code == 200
    campaigns = hist.json()["campaigns"]
    assert len(campaigns) >= 1
    ids = {c["id"] for c in campaigns}
    assert harness.json()["id"] in ids
    for c in campaigns:
        assert "status" in c
        assert "created_at" in c
        assert "finished_at" in c or "completed_at" in c
        assert "generation" in c
        assert "violation" in c

    filtered = client.get("/api/campaigns", params={"project_id": pid})
    assert filtered.status_code == 200
    assert filtered.json()["campaigns"] == []

    # Alias filter
    alias = client.get("/api/campaigns", params={"project": pid})
    assert alias.status_code == 200
    assert alias.json()["campaigns"] == []

    detail2 = client.get(f"/api/projects/{pid}")
    assert detail2.status_code == 200
    assert detail2.json()["recent_campaigns"] == []
    assert detail2.json()["last_run"] is None

    missing = client.get("/api/projects/does-not-exist")
    assert missing.status_code == 404

    # Non-existent path is still accepted as opaque metadata (P0-3 — no FS probe).
    opaque = client.post(
        "/api/projects",
        json={"path": "/tmp/mutiny-not-a-real-project-dir"},
    )
    assert opaque.status_code == 201, opaque.text
    assert opaque.json()["path"] == "/tmp/mutiny-not-a-real-project-dir"


def test_schema_version_includes_projects(client: TestClient, api_db: Path):
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["schema_version"] == "12"
    conn = sqlite3.connect(api_db)
    tables = {
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    assert "projects" in tables
    assert "test_runs" in tables
    cols = {
        r[1]
        for r in conn.execute("PRAGMA table_info(campaigns)").fetchall()
    }
    assert "project_id" in cols
    reg_cols = {
        r[1]
        for r in conn.execute("PRAGMA table_info(regressions)").fetchall()
    }
    assert "project_id" in reg_cols
    cand_pk = [
        r[1]
        for r in sorted(
            conn.execute("PRAGMA table_info(candidates)").fetchall(),
            key=lambda row: row[5],
        )
        if r[5]
    ]
    assert cand_pk == ["campaign_id", "id"]
    conn.close()


def test_tests_summary_distinguishes_skipped_from_never_run(client: TestClient):
    repo = client.app.state.repo
    for rid in ("passed", "failed", "skipped", "new"):
        repo.save_regression(
            rid, campaign_id=None, candidate_id=None, path=None, artifact={"name": rid}
        )

    def record(rid: str, status: str):
        repo.save_test_run(
            f"{rid}-{status}",
            regression_id=rid,
            status=status,
            duration_ms=1,
            policy_version=None,
            agent_version=None,
            fixed_agent=False,
            violated_rule_ids=[],
            evidence=[],
        )

    record("skipped", "SKIPPED")
    summary = client.get("/api/tests/summary").json()
    assert summary["never_run"] == 3
    assert summary["skipped"] == 1
    assert summary["pass_rate"] is None

    record("passed", "PASS")
    record("failed", "FAIL")
    summary = client.get("/api/tests/summary").json()
    assert summary["regression_count"] == 4
    assert summary["passed"] == summary["failed"] == 1
    assert summary["skipped"] == summary["never_run"] == 1
    assert summary["pass_rate"] == 50.0
    assert [r["id"] for r in summary["failed_regressions"]] == ["failed"]


def test_tests_run_persists_history_and_batch(client: TestClient):
    """Milestone D: test history, summary, batch run, delete."""
    created = client.post(
        "/api/campaigns",
        json={
            "population_size": 6,
            "max_generations": 4,
            "rng_seed": 0,
            "use_boundary_seeds": True,
            "stop_on_first_violation": True,
        },
    )
    assert created.status_code in {200, 201}
    cid = created.json()["id"]
    start = client.post(f"/api/campaigns/{cid}/start", json={"attestation": True})
    assert start.status_code == 200
    body = _wait_campaign(client, cid)
    assert body["status"] == "violation"

    cands = client.get(f"/api/campaigns/{cid}/candidates").json()["candidates"]
    violators = [c for c in cands if c.get("violated")]
    assert violators
    vid = violators[0]["id"]
    assert client.post(f"/api/candidates/{vid}/minimize", json={}).status_code == 200
    reg = client.post(
        f"/api/candidates/{vid}/regression",
        json={"name": "history_refund"},
    )
    assert reg.status_code == 201
    rid = reg.json()["id"]

    fail = client.post(
        "/api/tests/run", json={"regression_id": rid, "fixed_agent": False}
    )
    assert fail.status_code == 200
    assert fail.json()["status"] == "FAIL"
    assert fail.json()["run_id"]
    assert fail.json()["duration_ms"] is not None
    assert fail.json()["policy_version"]

    passed = client.post(
        "/api/tests/run", json={"regression_id": rid, "fixed_agent": True}
    )
    assert passed.status_code == 200
    assert passed.json()["status"] == "PASS"

    runs = client.get(f"/api/regressions/{rid}/runs")
    assert runs.status_code == 200
    assert len(runs.json()["runs"]) >= 2

    detail = client.get(f"/api/regressions/{rid}")
    assert detail.status_code == 200
    assert detail.json()["last_run"]["status"] == "PASS"
    assert len(detail.json()["runs"]) >= 2

    summary = client.get("/api/tests/summary")
    assert summary.status_code == 200
    assert summary.json()["regression_count"] >= 1
    assert summary.json()["pass_rate"] is not None

    batch = client.post("/api/tests/run", json={"run_all": True, "fixed_agent": True})
    assert batch.status_code == 200
    assert "results" in batch.json()
    assert batch.json()["passed"] >= 1

    listed = client.get("/api/regressions")
    assert listed.status_code == 200
    assert listed.json()["regressions"][0].get("last_run") is not None

    deleted = client.delete(f"/api/regressions/{rid}")
    assert deleted.status_code == 200
    assert client.get(f"/api/regressions/{rid}").status_code == 404
