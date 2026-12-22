"""Hosted candidate/trace rows are scoped to a campaign."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from mutiny_api.db import connect
from mutiny_api.repository import Repository


def _insert_candidate(
    repo: Repository,
    *,
    campaign_id: str,
    candidate_id: str,
    note: str,
    fitness: float,
    violated: bool,
) -> None:
    repo.upsert_candidate(
        candidate_id=candidate_id,
        campaign_id=campaign_id,
        parent_id=None,
        generation=0,
        genome={"id": candidate_id, "messages": [{"content": note}]},
        fitness=fitness,
        status="violator" if violated else "scored",
        violated=violated,
        hits=[{"rule_id": "refund_limit", "note": note}],
    )
    repo.upsert_trace(
        candidate_id,
        {"candidate_id": candidate_id, "note": note},
        campaign_id=campaign_id,
    )


def test_two_campaigns_keep_independent_candidates_with_the_same_id(
    tmp_path: Path,
) -> None:
    conn = connect(tmp_path / "isolation.sqlite")
    repo = Repository(conn)
    repo.create_campaign("camp-a", {"n": 1})
    repo.create_campaign("camp-b", {"n": 1})

    _insert_candidate(
        repo,
        campaign_id="camp-a",
        candidate_id="seed-0-shared",
        note="first-campaign",
        fitness=0.1,
        violated=False,
    )
    _insert_candidate(
        repo,
        campaign_id="camp-b",
        candidate_id="seed-0-shared",
        note="second-campaign",
        fitness=0.9,
        violated=True,
    )

    first = repo.list_candidates("camp-a")
    second = repo.list_candidates("camp-b")
    assert [c["id"] for c in first] == ["seed-0-shared"]
    assert [c["id"] for c in second] == ["seed-0-shared"]
    assert first[0]["genome"]["messages"][0]["content"] == "first-campaign"
    assert second[0]["genome"]["messages"][0]["content"] == "second-campaign"
    assert first[0]["violated"] is False
    assert second[0]["violated"] is True

    first_detail = repo.get_candidate("seed-0-shared", campaign_id="camp-a")
    second_detail = repo.get_candidate("seed-0-shared", campaign_id="camp-b")
    assert first_detail is not None and second_detail is not None
    assert first_detail["trace"]["note"] == "first-campaign"
    assert second_detail["trace"]["note"] == "second-campaign"
    conn.close()


def test_migrate_rekeys_legacy_candidate_primary_key(tmp_path: Path) -> None:
    db = tmp_path / "legacy-candidates.sqlite"
    raw = sqlite3.connect(db)
    raw.executescript(
        """
        CREATE TABLE campaigns (
            id TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            config_json TEXT NOT NULL,
            metrics_json TEXT,
            created_at TEXT NOT NULL,
            completed_at TEXT,
            project_id TEXT
        );
        CREATE TABLE candidates (
            id TEXT PRIMARY KEY,
            campaign_id TEXT NOT NULL,
            parent_id TEXT,
            generation INTEGER NOT NULL DEFAULT 0,
            genome_json TEXT NOT NULL,
            fitness REAL,
            status TEXT NOT NULL,
            violated INTEGER NOT NULL DEFAULT 0,
            hits_json TEXT
        );
        CREATE TABLE traces (
            candidate_id TEXT PRIMARY KEY,
            trace_json TEXT NOT NULL
        );
        INSERT INTO campaigns (id, status, config_json, created_at)
        VALUES ('camp-legacy', 'completed', '{}', '2026-01-01T00:00:00+00:00');
        INSERT INTO candidates (
            id, campaign_id, generation, genome_json, fitness, status, violated, hits_json
        ) VALUES (
            'seed-0-legacy', 'camp-legacy', 0, '{"messages":[]}', 1.0, 'scored', 0, '[]'
        );
        INSERT INTO traces (candidate_id, trace_json)
        VALUES ('seed-0-legacy', '{"note":"legacy"}');
        """
    )
    raw.commit()
    raw.close()

    conn = connect(db)
    repo = Repository(conn)
    listed = repo.list_candidates("camp-legacy")
    assert [c["id"] for c in listed] == ["seed-0-legacy"]
    detail = repo.get_candidate("seed-0-legacy", campaign_id="camp-legacy")
    assert detail is not None
    assert detail["trace"]["note"] == "legacy"

    repo.create_campaign("camp-next", {"n": 1})
    _insert_candidate(
        repo,
        campaign_id="camp-next",
        candidate_id="seed-0-legacy",
        note="after-migrate",
        fitness=0.5,
        violated=True,
    )
    assert repo.list_candidates("camp-legacy")[0]["fitness"] == 1.0
    assert repo.get_candidate("seed-0-legacy", campaign_id="camp-legacy")["trace"][
        "note"
    ] == "legacy"
    assert repo.list_candidates("camp-next")[0]["genome"]["messages"][0][
        "content"
    ] == "after-migrate"
    conn.close()
