"""Unit tests for ``mutiny test --hosted`` test-run ingest sync (#298)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml

from mutiny_cli import hosted_sync, test_cmd
from mutiny_cli.hosted_sync import SYNC_FAILED_EXIT, HostedSyncError
from mutiny_cli.main import main

ROOT = Path(__file__).resolve().parents[2]
DEMO_POLICY = ROOT / "examples" / "policies" / "demo_support.json"
REGRESSION = ROOT / "examples" / "regressions" / "refund_limit_m5.json"

ADAPTER_TPL = '''\
from demo_agent import DemoSupportAgent, InProcessDemoAdapter

def create_adapter():
    return InProcessDemoAdapter(agent=DemoSupportAgent(enforce_refund_policy={fixed}))
'''


def _scaffold_test_project(
    tmp: Path,
    *,
    fixed: bool = True,
    api_url: str | None = "http://127.0.0.1:8000",
    add_corrupt_case: bool = False,
) -> Path:
    (tmp / ".mutiny" / "tests").mkdir(parents=True)
    shutil.copy(DEMO_POLICY, tmp / "policy.json")
    (tmp / ".mutiny" / "adapter.py").write_text(
        ADAPTER_TPL.format(fixed=fixed), encoding="utf-8"
    )
    shutil.copy(REGRESSION, tmp / ".mutiny" / "tests" / "refund_limit.json")
    if add_corrupt_case:
        (tmp / ".mutiny" / "tests" / "corrupt_case.json").write_text(
            "{not valid json", encoding="utf-8"
        )
    if api_url is not None:
        (tmp / "mutiny.yaml").write_text(
            yaml.safe_dump({"hosted": {"api_url": api_url}}), encoding="utf-8"
        )
    return tmp


def test_mutiny_test_without_hosted_flag_never_uploads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _scaffold_test_project(tmp_path, fixed=True)
    called = []
    monkeypatch.setattr(
        test_cmd, "sync_local_test_runs", lambda *a, **k: called.append(1)
    )
    assert main(["test", "--path", str(tmp_path)]) == 0
    assert called == []
    assert (tmp_path / ".mutiny" / "test-report.json").is_file()


def test_mutiny_test_hosted_uploads_pass_and_skips_skipped_cases(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _scaffold_test_project(tmp_path, fixed=True, add_corrupt_case=True)
    posted: list[dict[str, Any]] = []

    class FakeClient:
        def __init__(self, api_url: str, *, headers=None, allow_remote_hosted=False, **kw):
            self.api_url = api_url
            self.headers = headers or {}
            self.allow_remote_hosted = allow_remote_hosted

        def post_test_run(self, payload: dict[str, Any]) -> dict[str, Any]:
            posted.append(payload)
            return {"created": True}

    monkeypatch.setenv("MUTINY_API_TOKEN", "tok-298-secret")
    monkeypatch.setattr(hosted_sync, "HostedIngestClient", FakeClient)

    code = main(["test", "--path", str(tmp_path), "--allow-skip", "--hosted", "--json"])
    assert code == 0
    captured = capsys.readouterr()
    # --json stdout remains pure parseable JSON
    report = json.loads(captured.out)
    assert report["passed"] == 1
    assert report["skipped"] == 1
    assert len(posted) == 1
    assert posted[0]["regression_id"] == "refund_limit"
    assert posted[0]["status"] == "PASS"
    assert posted[0]["redaction"]["applied"] is True
    assert "tok-298-secret" not in captured.out + captured.err


def test_mutiny_test_hosted_sync_failure_returns_3_when_local_passes_and_1_when_local_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class FailingClient:
        def __init__(self, *a: Any, **k: Any) -> None:
            pass

        def post_test_run(self, payload: dict[str, Any]) -> dict[str, Any]:
            raise HostedSyncError(
                "Hosted test-run ingest failed (HTTP 503)",
                error_code="hosted_unavailable",
                http_status=503,
            )

    monkeypatch.setattr(hosted_sync, "HostedIngestClient", FailingClient)

    pass_dir = tmp_path / "pass_proj"
    _scaffold_test_project(pass_dir, fixed=True)
    assert main(["test", "--path", str(pass_dir), "--hosted"]) == SYNC_FAILED_EXIT
    assert "authoritative" in capsys.readouterr().err.lower()

    fail_dir = tmp_path / "fail_proj"
    _scaffold_test_project(fail_dir, fixed=False)
    # Local regression failure (exit 1) takes precedence over sync failure (exit 3)
    assert main(["test", "--path", str(fail_dir), "--hosted"]) == 1


def test_mutiny_test_hosted_enforces_loopback_and_flag_validation_before_replay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _scaffold_test_project(tmp_path, fixed=True, api_url="https://remote.example")
    monkeypatch.setattr(
        test_cmd,
        "load_adapter_factory",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("adapter should not load")),
    )

    assert main(["test", "--path", str(tmp_path), "--hosted"]) == 2
    assert "--allow-remote-hosted" in capsys.readouterr().err

    assert main(["test", "--path", str(tmp_path), "--allow-remote-hosted"]) == 2
    assert "requires --hosted" in capsys.readouterr().err

    assert main(["test", "--path", str(tmp_path), "--hosted", "--no-hosted"]) == 2
    assert "conflicts" in capsys.readouterr().err
