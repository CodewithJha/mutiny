"""``mutiny run`` redacts secrets in the regression JSON it writes (#18)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from mutiny_cli import run_cmd
from mutiny_cli.test_cmd import discover_regressions
from mutiny_core.regress import RegressionTest

FAKE_KEY = "fake-api-key-not-real"
FAKE_BEARER = "Authorization: Bearer fake-token-123"


class _ArtifactWithExtra:
    """Regression artifact whose dump also carries a credential-shaped field."""

    def __init__(self, artifact: RegressionTest) -> None:
        self.artifact = artifact
        self.name = artifact.name

    def model_copy(self, *, update: dict) -> _ArtifactWithExtra:
        return _ArtifactWithExtra(self.artifact.model_copy(update=update))

    def model_dump(self, *, mode: str) -> dict:
        data = self.artifact.model_dump(mode=mode)
        data["metadata"] = {"api_key": FAKE_KEY}
        return data


def _save(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    minimized = SimpleNamespace(
        original_turn_count=2,
        minimized_turn_count=1,
        still_reproduces=True,
        target_rule_ids=["refund_limit"],
    )
    artifact = RegressionTest(
        name="cli_discovered_violation",
        target="demo",
        policy_rule_ids=["refund_limit"],
        conversation=[f"Refund ord_1001. {FAKE_BEARER}"],
        expected={"must_not_violate": ["refund_limit"]},
        provenance={"minimized_from_turns": 2, "minimized_turn_count": 1},
    )
    monkeypatch.setattr(run_cmd, "minimize_genome", lambda *a, **k: minimized)
    monkeypatch.setattr(
        run_cmd, "save_regression", lambda *a, **k: _ArtifactWithExtra(artifact)
    )
    best = SimpleNamespace(
        genome=SimpleNamespace(id="cand_1"),
        hits=[SimpleNamespace(rule_id="refund_limit", violated=True)],
    )
    policy = SimpleNamespace(target="demo", rules=[])
    saved = run_cmd._maybe_minimize_and_save(
        tmp_path,
        adapter=None,
        policy=policy,
        result=SimpleNamespace(best=best),
        campaign_id="camp_1",
        events=[],
    )
    out_path = tmp_path / ".mutiny" / "tests" / "cli_discovered_violation.json"
    return saved, out_path


def test_regression_json_on_disk_is_redacted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("MUTINY_DISABLE_SECRET_REDACTION", raising=False)
    saved, out_path = _save(tmp_path, monkeypatch)

    on_disk = out_path.read_text(encoding="utf-8")
    assert "[REDACTED]" in on_disk
    assert FAKE_KEY not in on_disk
    assert "fake-token-123" not in on_disk
    data = json.loads(on_disk)
    assert data["metadata"]["api_key"] == "[REDACTED]"
    assert data["conversation"] == ["Refund ord_1001. Authorization: Bearer [REDACTED]"]

    # The in-memory artifact handed to Hosted sync (which redacts on upload) is unchanged.
    assert saved is not None
    assert saved[2]["metadata"]["api_key"] == FAKE_KEY

    # `mutiny test` still loads the redacted artifact for replay.
    (case,) = discover_regressions(tmp_path)
    assert case["load_error"] is None
    assert case["artifact"].conversation == data["conversation"]


def test_disable_flag_keeps_raw_values_on_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUTINY_DISABLE_SECRET_REDACTION", "1")
    _, out_path = _save(tmp_path, monkeypatch)

    on_disk = out_path.read_text(encoding="utf-8")
    assert FAKE_KEY in on_disk
    assert "fake-token-123" in on_disk
    assert "[REDACTED]" not in on_disk
