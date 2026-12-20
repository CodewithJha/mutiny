"""regressions.project_id migration, persistence, and list filtering."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from mutiny_api.db import SCHEMA_VERSION, connect
from mutiny_api.repository import Repository


def _artifact(name: str) -> dict:
    return {
        "version": "1",
        "name": name,
        "target": "in_process_demo",
        "policy_rule_ids": ["refund_limit"],
        "conversation": ["hi"],
        "expected": {"must_not_violate": ["refund_limit"]},
        "provenance": {
            "minimized_from_turns": 1,
            "minimized_turn_count": 1,
            "rule_ids": ["refund_limit"],
        },
    }


def test_save_regression_sets_project_id_from_campaign(tmp_path: Path) -> None:
    conn = connect(tmp_path / "reg-project.sqlite")
    repo = Repository(conn)
    project = repo.create_project(
        name="proj", path="local_key:proj", adapter="openai_agents"
    )
    repo.create_campaign("camp-1", {"n": 1}, project_id=project["id"])
    row = repo.save_regression(
        "reg-1",
        campaign_id="camp-1",
        candidate_id="cand-1",
        path=None,
        artifact=_artifact("reg-1"),
    )
    assert row["project_id"] == project["id"]
    listed = repo.list_regressions(project_id=project["id"])
    assert [r["id"] for r in listed] == ["reg-1"]
    conn.close()


def test_list_regressions_includes_rows_without_campaign(tmp_path: Path) -> None:
    conn = connect(tmp_path / "reg-orphan.sqlite")
    repo = Repository(conn)
    project = repo.create_project(
        name="proj", path="local_key:orphan", adapter="openai_agents"
    )
    repo.save_regression(
        "reg-orphan",
        campaign_id=None,
        candidate_id=None,
        path=None,
        artifact=_artifact("orphan"),
        project_id=project["id"],
    )
    listed = repo.list_regressions(project_id=project["id"])
    assert [r["id"] for r in listed] == ["reg-orphan"]
    conn.close()


def test_migrate_adds_and_backfills_regressions_project_id(tmp_path: Path) -> None:
    db = tmp_path / "legacy-regressions.sqlite"
    raw = sqlite3.connect(db)
    raw.executescript(
        """
        CREATE TABLE projects (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            path TEXT NOT NULL UNIQUE,
            adapter TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE campaigns (
            id TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            config_json TEXT NOT NULL,
            metrics_json TEXT,
            created_at TEXT NOT NULL,
            completed_at TEXT,
            project_id TEXT
        );
        CREATE TABLE regressions (
            id TEXT PRIMARY KEY,
            campaign_id TEXT,
            candidate_id TEXT,
            path TEXT,
            artifact_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        INSERT INTO projects (id, name, path, adapter, created_at, updated_at)
        VALUES ('proj-legacy', 'legacy', 'local_key:legacy', 'openai_agents',
                '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00');
        INSERT INTO campaigns (id, status, config_json, created_at, project_id)
        VALUES ('camp-legacy', 'completed', '{}', '2026-01-01T00:00:00+00:00',
                'proj-legacy');
        INSERT INTO regressions (
            id, campaign_id, candidate_id, path, artifact_json, created_at
        ) VALUES (
            'reg-legacy', 'camp-legacy', 'cand-legacy', NULL, '{"name":"legacy"}',
            '2026-01-01T00:00:00+00:00'
        );
        """
    )
    raw.commit()
    raw.close()

    conn = connect(db)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(regressions)").fetchall()}
    assert "project_id" in cols
    version = conn.execute(
        "SELECT value FROM schema_meta WHERE key = 'version'"
    ).fetchone()[0]
    assert version == SCHEMA_VERSION
    repo = Repository(conn)
    row = repo.get_regression("reg-legacy")
    assert row is not None
    assert row["project_id"] == "proj-legacy"
    listed = repo.list_regressions(project_id="proj-legacy")
    assert [r["id"] for r in listed] == ["reg-legacy"]
    conn.close()

    # migrate() is idempotent on reconnect.
    conn2 = connect(db)
    cols2 = {r[1] for r in conn2.execute("PRAGMA table_info(regressions)").fetchall()}
    assert "project_id" in cols2
    conn2.close()
