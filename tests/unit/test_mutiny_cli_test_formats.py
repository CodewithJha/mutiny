"""Unit tests for JUnit XML and SARIF 2.1.0 export on ``mutiny test``."""

from __future__ import annotations

import json
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from mutiny_cli.main import main
from mutiny_cli.test_cmd import CaseResult, TestReport, run_tests
from mutiny_cli.test_formats import SARIF_SCHEMA, format_junit_xml, format_sarif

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


def _sample_report(project_root: Path) -> TestReport:
    return TestReport(
        generated_at="2026-12-20T00:00:00+00:00",
        project=str(project_root),
        policy_version="1",
        passed=1,
        failed=1,
        skipped=1,
        results=[
            CaseResult(
                id="pass_case",
                name="pass_case_name",
                path=str(project_root / ".mutiny" / "tests" / "pass_case.json"),
                status="PASS",
                duration_ms=12.5,
                policy_version="1",
                rule_ids=["refund_limit"],
                summary="no must_not_violate hits",
            ),
            CaseResult(
                id="fail_case",
                name="fail_case_name",
                path=str(project_root / ".mutiny" / "tests" / "fail_case.json"),
                status="FAIL",
                duration_ms=25.0,
                policy_version="1",
                rule_ids=["refund_limit"],
                violated_rule_ids=["refund_limit"],
                evidence=[{"tool": "issue_refund", "arguments": {"amount": 500}, "id": "c1"}],
                summary="violated refund_limit",
            ),
            CaseResult(
                id="skip_case",
                name="skip_case_name",
                path=str(project_root / ".mutiny" / "tests" / "skip_case.json"),
                status="SKIPPED",
                duration_ms=0.0,
                policy_version="1",
                error="invalid regression JSON: skip_case.json",
                summary="invalid regression JSON: skip_case.json",
            ),
        ],
    )


def test_format_junit_xml_pass_fail_skipped(tmp_path: Path) -> None:
    report = _sample_report(tmp_path)
    xml_text = format_junit_xml(report)

    root = ET.fromstring(xml_text)
    assert root.tag == "testsuites"
    assert root.attrib["tests"] == "3"
    assert root.attrib["failures"] == "1"
    assert root.attrib["errors"] == "0"
    assert root.attrib["skipped"] == "1"

    suite = root.find("testsuite")
    assert suite is not None
    assert suite.attrib["name"] == "mutiny"
    assert suite.attrib["tests"] == "3"

    cases = {tc.attrib["name"]: tc for tc in suite.findall("testcase")}
    assert set(cases) == {"pass_case_name", "fail_case_name", "skip_case_name"}

    assert cases["pass_case_name"].find("failure") is None
    assert cases["pass_case_name"].find("skipped") is None

    failure = cases["fail_case_name"].find("failure")
    assert failure is not None
    assert failure.attrib["type"] == "PolicyViolation"
    assert "refund_limit" in failure.attrib["message"]
    assert "issue_refund" in (failure.text or "")

    skipped = cases["skip_case_name"].find("skipped")
    assert skipped is not None
    assert "invalid regression JSON" in skipped.attrib["message"]


def test_format_sarif_pass_fail_skipped(tmp_path: Path) -> None:
    report = _sample_report(tmp_path)
    sarif = format_sarif(report, tool_version="0.2.0")

    assert sarif["$schema"] == SARIF_SCHEMA
    assert sarif["version"] == "2.1.0"
    assert len(sarif["runs"]) == 1

    run = sarif["runs"][0]
    driver = run["tool"]["driver"]
    assert driver["name"] == "Mutiny"
    assert driver["version"] == "0.2.0"

    defined_rule_ids = {r["id"] for r in driver["rules"]}
    results = run["results"]
    assert len(results) == 3

    by_status = {r["properties"]["status"]: r for r in results}
    assert by_status["PASS"]["kind"] == "pass"
    assert by_status["PASS"]["level"] == "none"

    assert by_status["FAIL"]["kind"] == "fail"
    assert by_status["FAIL"]["level"] == "error"
    assert by_status["FAIL"]["ruleId"] == "refund_limit"
    loc = by_status["FAIL"]["locations"][0]["physicalLocation"]
    assert loc["artifactLocation"]["uri"] == ".mutiny/tests/fail_case.json"
    assert loc["artifactLocation"]["uriBaseId"] == "%SRCROOT%"

    assert by_status["SKIPPED"]["kind"] == "open"
    assert by_status["SKIPPED"]["level"] == "warning"

    for res in results:
        assert res["ruleId"] in defined_rule_ids


def test_cli_junit_stdout_on_fail_and_skipped(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _scaffold(tmp_path, fixed=False)
    (tmp_path / ".mutiny" / "tests" / "corrupt.json").write_text("{", encoding="utf-8")

    code = main(["test", "--path", str(tmp_path), "--format", "junit"])
    assert code == 1

    out = capsys.readouterr().out
    root = ET.fromstring(out)
    assert root.attrib["tests"] == "2"
    assert root.attrib["failures"] == "1"
    assert root.attrib["skipped"] == "1"


def test_cli_sarif_output_file_and_console_summary(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _scaffold(tmp_path, fixed=True)
    sarif_path = tmp_path / "reports" / "mutiny.sarif"

    code = main(
        ["test", "--path", str(tmp_path), "--format", "sarif", "--output", str(sarif_path)]
    )
    assert code == 0
    assert sarif_path.is_file()

    out = capsys.readouterr().out
    assert "Summary: 1 passed, 0 failed, 0 skipped" in out

    sarif = json.loads(sarif_path.read_text(encoding="utf-8"))
    assert sarif["version"] == "2.1.0"
    assert sarif["runs"][0]["results"][0]["kind"] == "pass"


def test_cli_empty_regressions_sarif(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / ".mutiny").mkdir()
    shutil.copy(DEMO_POLICY, tmp_path / "policy.json")
    (tmp_path / ".mutiny" / "adapter.py").write_text(ADAPTER_SRC, encoding="utf-8")

    code = main(["test", "--path", str(tmp_path), "--format", "sarif"])
    assert code == 0

    sarif = json.loads(capsys.readouterr().out)
    assert sarif["version"] == "2.1.0"
    assert sarif["runs"][0]["results"] == []


def test_cli_json_conflicts_with_non_json_format(tmp_path: Path) -> None:
    _scaffold(tmp_path, fixed=True)
    with pytest.raises(SystemExit) as exc_info:
        main(["test", "--path", str(tmp_path), "--json", "--format", "sarif"])
    assert exc_info.value.code == 2
    assert run_tests(project_root=tmp_path, json_out=True, output_format="junit") == 2
