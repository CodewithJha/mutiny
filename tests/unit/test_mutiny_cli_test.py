"""Milestone D: ``mutiny test`` CLI — discover, replay, exit codes, report."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from mutiny_cli.main import main
from mutiny_cli.test_cmd import discover_regressions, run_tests

ROOT = Path(__file__).resolve().parents[2]
DEMO_POLICY = ROOT / "examples" / "policies" / "demo_support.json"
REGRESSION = ROOT / "examples" / "regressions" / "refund_limit_m5.json"

ADAPTER_SRC = '''\
"""Test adapter — InProcessDemoAdapter for CLI regression replay."""
from demo_agent import DemoSupportAgent, InProcessDemoAdapter

def create_adapter(*, enforce_refund_policy: bool = False):
    return InProcessDemoAdapter(
        agent=DemoSupportAgent(enforce_refund_policy=enforce_refund_policy)
    )
'''


def _scaffold(tmp: Path, *, fixed: bool = False) -> Path:
    (tmp / ".mutiny" / "tests").mkdir(parents=True)
    shutil.copy(DEMO_POLICY, tmp / "policy.json")
    adapter = ADAPTER_SRC
    if fixed:
        adapter = adapter.replace(
            "enforce_refund_policy=enforce_refund_policy",
            "enforce_refund_policy=True",
        )
    (tmp / ".mutiny" / "adapter.py").write_text(adapter, encoding="utf-8")
    shutil.copy(REGRESSION, tmp / ".mutiny" / "tests" / "refund_limit.json")
    return tmp


def test_discover_regressions(tmp_path: Path):
    _scaffold(tmp_path)
    found = discover_regressions(tmp_path)
    assert len(found) == 1
    assert found[0]["id"] == "refund_limit"
    assert found[0]["artifact"].name == "refund_limit_over_200_unapproved"


def test_mutiny_test_vulnerable_fails(tmp_path: Path):
    _scaffold(tmp_path, fixed=False)
    code = run_tests(project_root=tmp_path, json_out=False)
    assert code == 1
    report = json.loads((tmp_path / ".mutiny" / "test-report.json").read_text())
    assert report["failed"] == 1
    assert report["passed"] == 0
    assert report["results"][0]["status"] == "FAIL"
    assert "refund_limit" in report["results"][0]["violated_rule_ids"]
    assert report["policy_version"] == "1"


def test_mutiny_test_fixed_passes(tmp_path: Path):
    _scaffold(tmp_path, fixed=True)
    code = run_tests(project_root=tmp_path)
    assert code == 0
    report = json.loads((tmp_path / ".mutiny" / "test-report.json").read_text())
    assert report["passed"] == 1
    assert report["failed"] == 0
    assert report["results"][0]["status"] == "PASS"


def test_mutiny_test_by_id_and_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    _scaffold(tmp_path, fixed=True)
    code = run_tests(
        project_root=tmp_path,
        regression_id="refund_limit",
        json_out=True,
    )
    assert code == 0
    out = capsys.readouterr().out
    data = json.loads(out)
    assert data["passed"] == 1
    assert data["results"][0]["id"] == "refund_limit"


def test_mutiny_test_failed_filter(tmp_path: Path):
    _scaffold(tmp_path, fixed=False)
    assert run_tests(project_root=tmp_path) == 1
    # Switch to fixed agent but --failed should still select the prior FAIL case
    (tmp_path / ".mutiny" / "adapter.py").write_text(
        ADAPTER_SRC.replace(
            "enforce_refund_policy=enforce_refund_policy",
            "enforce_refund_policy=True",
        ),
        encoding="utf-8",
    )
    code = run_tests(project_root=tmp_path, failed_only=True)
    assert code == 0


@pytest.mark.parametrize(
    "report", [[], "x", None, {}, {"results": "x"}, {"results": [None]}]
)
def test_failed_rejects_invalid_report(tmp_path: Path, capsys: pytest.CaptureFixture[str], report):
    _scaffold(tmp_path)
    path = tmp_path / ".mutiny" / "test-report.json"
    path.write_text(json.dumps(report), encoding="utf-8")

    assert main(["test", "--path", str(tmp_path), "--failed"]) == 2
    assert "error: --failed requires a prior report" in capsys.readouterr().err


def test_failed_accepts_empty_results(tmp_path: Path):
    _scaffold(tmp_path)
    path = tmp_path / ".mutiny" / "test-report.json"
    path.write_text('{"results": []}', encoding="utf-8")

    assert run_tests(project_root=tmp_path, failed_only=True) == 0


def test_failed_ignores_non_object_rows_alongside_failures(tmp_path: Path):
    _scaffold(tmp_path)
    report = {"results": [None, {"id": "refund_limit", "status": "FAIL"}]}
    path = tmp_path / ".mutiny" / "test-report.json"
    path.write_text(json.dumps(report), encoding="utf-8")

    assert run_tests(project_root=tmp_path, failed_only=True) == 1


def test_mutiny_test_no_regressions_exit_zero(tmp_path: Path):
    (tmp_path / ".mutiny").mkdir()
    shutil.copy(DEMO_POLICY, tmp_path / "policy.json")
    (tmp_path / ".mutiny" / "adapter.py").write_text(ADAPTER_SRC, encoding="utf-8")
    assert run_tests(project_root=tmp_path) == 0


def test_mutiny_test_unknown_id(tmp_path: Path):
    _scaffold(tmp_path, fixed=True)
    assert run_tests(project_root=tmp_path, regression_id="does_not_exist") == 2


def test_main_test_subcommand(tmp_path: Path):
    _scaffold(tmp_path, fixed=True)
    assert main(["test", "--path", str(tmp_path)]) == 0


def test_mutiny_test_summary_line_passed(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    _scaffold(tmp_path, fixed=True)
    code = run_tests(project_root=tmp_path, json_out=False)
    assert code == 0
    out = capsys.readouterr().out
    assert "Summary: 1 passed, 0 failed, 0 skipped" in out


def test_mutiny_test_summary_line_failed(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    _scaffold(tmp_path, fixed=False)
    code = run_tests(project_root=tmp_path, json_out=False)
    assert code == 1
    out = capsys.readouterr().out
    assert "Summary: 0 passed, 1 failed, 0 skipped" in out


def test_mutiny_test_pass_and_corrupt_json_fails_without_allow_skip(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    _scaffold(tmp_path, fixed=True)
    # Add an invalid JSON regression fixture
    (tmp_path / ".mutiny" / "tests" / "corrupt.json").write_text(
        "{invalid json", encoding="utf-8"
    )

    code = run_tests(project_root=tmp_path, json_out=False)
    assert code == 1
    out = capsys.readouterr().out
    assert "Summary: 1 passed, 0 failed, 1 skipped" in out

    report = json.loads((tmp_path / ".mutiny" / "test-report.json").read_text())
    assert report["passed"] == 1
    assert report["failed"] == 0
    assert report["skipped"] == 1
    assert any(
        r["status"] == "SKIPPED" and "invalid regression JSON: corrupt.json" in str(r.get("error"))
        for r in report["results"]
    )


def test_mutiny_test_pass_and_corrupt_json_with_allow_skip(tmp_path: Path):
    _scaffold(tmp_path, fixed=True)
    (tmp_path / ".mutiny" / "tests" / "corrupt.json").write_text(
        "{invalid json", encoding="utf-8"
    )

    # Function call with allow_skip=True
    code = run_tests(project_root=tmp_path, allow_skip=True)
    assert code == 0

    # CLI call without --allow-skip
    assert main(["test", "--path", str(tmp_path)]) == 1

    # CLI call with --allow-skip
    assert main(["test", "--path", str(tmp_path), "--allow-skip"]) == 0


def test_mutiny_test_skip_only_fails_even_with_allow_skip(tmp_path: Path):
    (tmp_path / ".mutiny" / "tests").mkdir(parents=True)
    shutil.copy(DEMO_POLICY, tmp_path / "policy.json")
    (tmp_path / ".mutiny" / "adapter.py").write_text(ADAPTER_SRC, encoding="utf-8")
    (tmp_path / ".mutiny" / "tests" / "corrupt.json").write_text(
        "{invalid json", encoding="utf-8"
    )

    # Skip-only must still return non-zero even if allow_skip=True
    assert run_tests(project_root=tmp_path, allow_skip=False) == 1
    assert run_tests(project_root=tmp_path, allow_skip=True) == 1




def _rename_policy_rule(project: Path, old: str, new: str) -> None:
    policy_path = project / "policy.json"
    policy = json.loads(policy_path.read_text(encoding="utf-8"))
    for rule in policy["rules"]:
        if rule["id"] == old:
            rule["id"] = new
    policy_path.write_text(json.dumps(policy), encoding="utf-8")


@pytest.mark.parametrize("fixed", [False, True])
def test_mutiny_test_skips_regression_whose_rule_left_the_policy(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], fixed: bool
):
    _scaffold(tmp_path, fixed=fixed)
    _rename_policy_rule(tmp_path, "refund_limit", "refund_cap")

    assert run_tests(project_root=tmp_path) == 1

    out = capsys.readouterr().out
    assert "Summary: 0 passed, 0 failed, 1 skipped" in out
    assert "SKIPPED refund_limit_over_200_unapproved: replay error:" in out
    assert "refund_limit (renamed or removed?)" in out
    report = json.loads((tmp_path / ".mutiny" / "test-report.json").read_text())
    assert report["results"][0]["status"] == "SKIPPED"
    assert "refund_limit" in report["results"][0]["error"]


def test_mutiny_test_prints_reason_for_corrupt_regression(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    _scaffold(tmp_path, fixed=True)
    (tmp_path / ".mutiny" / "tests" / "corrupt.json").write_text("{", encoding="utf-8")

    assert run_tests(project_root=tmp_path) == 1
    assert "SKIPPED corrupt: invalid regression JSON: corrupt.json" in capsys.readouterr().out


def test_mutiny_test_json_with_no_regressions(tmp_path: Path, capsys):
    _scaffold(tmp_path)
    for case in (tmp_path / ".mutiny" / "tests").glob("*.json"):
        case.unlink()
    code = run_tests(project_root=tmp_path, json_out=True)
    assert code == 0
    out = capsys.readouterr().out
    report = json.loads(out)
    assert report["results"] == []
    assert (report["passed"], report["failed"], report["skipped"]) == (0, 0, 0)
    assert "no regressions found" not in out


def test_mutiny_test_failed_json_with_no_matching_failures(tmp_path: Path, capsys):
    _scaffold(tmp_path, fixed=True)
    (tmp_path / ".mutiny" / "test-report.json").write_text(
        json.dumps({"results": [{"id": "other-case", "status": "FAIL"}]}),
        encoding="utf-8",
    )
    code = run_tests(project_root=tmp_path, failed_only=True, json_out=True)
    assert code == 0
    out = capsys.readouterr().out
    report = json.loads(out)
    assert report["results"] == []
    assert (report["passed"], report["failed"], report["skipped"]) == (0, 0, 0)
    assert "No previously failed" not in out
