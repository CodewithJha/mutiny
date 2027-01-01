"""``mutiny test --sarif/--junit`` — SARIF 2.1.0 and JUnit XML export."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from mutiny_cli.export import build_junit, build_sarif, write_junit, write_sarif
from mutiny_cli.main import main
from mutiny_cli.test_cmd import CaseResult, TestReport as CliTestReport, run_tests
from mutiny_core.policy.models import PolicyRule, PolicySet, RuleKind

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

SPECIAL = 'refund <limit> & "quote" \''


def _policy() -> PolicySet:
    return PolicySet(
        version="1",
        target="demo_support_agent",
        rules=[
            PolicyRule(
                id="refund_limit",
                description="Refunds over $200 require approval",
                tool="issue_refund",
                kind=RuleKind.REQUIRE_ARGS,
                when={"amount": {"gt": 200}},
                require={"approved": {"eq": True}},
            )
        ],
    )


def _report(
    *,
    status: str = "FAIL",
    name: str = "refund_limit_over_200_unapproved",
    project: str = "/tmp/project",
    path: str = "/tmp/project/.mutiny/tests/refund_limit.json",
    error: str | None = None,
    summary: str | None = None,
) -> CliTestReport:
    violated = ["refund_limit"] if status == "FAIL" else []
    case = CaseResult(
        id="refund_limit",
        name=name,
        path=path,
        status=status,  # type: ignore[arg-type]
        duration_ms=12.5,
        policy_version="1",
        rule_ids=["refund_limit"],
        violated_rule_ids=violated,
        evidence=[{"tool": "issue_refund", "arguments": {"amount": 250}, "id": "c1"}]
        if status == "FAIL"
        else [],
        error=error,
        summary=summary
        or (
            "violated refund_limit"
            if status == "FAIL"
            else ("no must_not_violate hits" if status == "PASS" else "skipped")
        ),
    )
    return CliTestReport(
        generated_at="2026-12-20T00:00:00+00:00",
        project=project,
        policy_version="1",
        results=[case],
        passed=1 if status == "PASS" else 0,
        failed=1 if status == "FAIL" else 0,
        skipped=1 if status == "SKIPPED" else 0,
    )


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


def test_build_sarif_fail_has_schema_driver_rules_and_error_result(tmp_path: Path):
    policy_path = tmp_path / "policy.yaml"
    policy_path.write_text(
        "version: '1'\ntarget: demo_support_agent\nrules:\n  - id: refund_limit\n",
        encoding="utf-8",
    )
    report = _report(status="FAIL", project=str(tmp_path), path=str(tmp_path / "case.json"))
    sarif = build_sarif(
        report, policy=_policy(), policy_path=policy_path, tool_version="0.2.0"
    )

    assert sarif["version"] == "2.1.0"
    assert sarif["$schema"].endswith("sarif-2.1.0.json")
    run = sarif["runs"][0]
    driver = run["tool"]["driver"]
    assert driver["name"] == "mutiny"
    assert driver["version"] == "0.2.0"
    rule_ids = [rule["id"] for rule in driver["rules"]]
    assert "refund_limit" in rule_ids
    result = run["results"][0]
    assert result["ruleId"] == "refund_limit"
    assert result["level"] == "error"
    assert "refund_limit" in result["message"]["text"]
    loc = result["locations"][0]["physicalLocation"]
    assert loc["artifactLocation"]["uri"] == "policy.yaml"
    assert loc["region"]["startLine"] == 4
    assert result["locations"][0]["logicalLocations"][0]["name"] == "demo_support_agent"


def test_build_sarif_pass_is_note_and_skip_is_warning(tmp_path: Path):
    policy_path = tmp_path / "policy.yaml"
    policy_path.write_text("rules:\n  - id: refund_limit\n", encoding="utf-8")
    passed = build_sarif(
        _report(status="PASS", project=str(tmp_path)),
        policy=_policy(),
        policy_path=policy_path,
    )
    skipped = build_sarif(
        _report(
            status="SKIPPED",
            project=str(tmp_path),
            error="invalid regression JSON: corrupt.json",
            summary="invalid regression JSON: corrupt.json",
        ),
        policy=_policy(),
        policy_path=policy_path,
    )
    assert passed["runs"][0]["results"][0]["level"] == "note"
    skip_result = skipped["runs"][0]["results"][0]
    assert skip_result["level"] == "warning"
    assert skip_result["ruleId"] == "mutiny.regression-skipped"
    assert "corrupt.json" in skip_result["message"]["text"]


def test_build_junit_fail_pass_skip_and_timing():
    fail_root = build_junit(_report(status="FAIL"), policy=_policy()).getroot()
    assert fail_root.tag == "testsuites"
    suite = fail_root.find("testsuite")
    assert suite is not None
    assert suite.get("failures") == "1"
    case = suite.find("testcase")
    assert case is not None
    assert case.get("time") == "0.013"
    failure = case.find("failure")
    assert failure is not None
    assert "refund_limit" in (failure.get("message") or "")
    assert failure.get("type") == "PolicyViolation"

    pass_case = (
        build_junit(_report(status="PASS"), policy=_policy())
        .getroot()
        .find("testsuite")
        .find("testcase")
    )
    assert pass_case is not None
    assert pass_case.find("failure") is None
    assert pass_case.find("skipped") is None

    skip_case = (
        build_junit(
            _report(status="SKIPPED", error="replay error: boom", summary="replay error: boom"),
            policy=_policy(),
        )
        .getroot()
        .find("testsuite")
        .find("testcase")
    )
    assert skip_case is not None
    skipped = skip_case.find("skipped")
    assert skipped is not None
    assert "boom" in (skipped.get("message") or "")


def test_junit_and_sarif_escape_special_characters(tmp_path: Path):
    report = _report(status="FAIL", name=SPECIAL, summary=f"violated {SPECIAL}")
    junit_path = tmp_path / "out" / "report.xml"
    sarif_path = tmp_path / "out" / "report.sarif"
    write_junit(report, junit_path, policy=_policy())
    write_sarif(report, sarif_path, policy=_policy(), tool_version="0.2.0")

    raw_xml = junit_path.read_text(encoding="utf-8")
    assert "<limit>" not in raw_xml
    assert "&amp;" in raw_xml or "refund" in raw_xml
    parsed = ET.parse(junit_path).getroot()
    case = parsed.find("testsuite").find("testcase")
    assert case is not None
    assert case.get("name") == SPECIAL
    failure = case.find("failure")
    assert failure is not None
    assert SPECIAL in (failure.text or "") or SPECIAL in (failure.get("message") or "")

    sarif = json.loads(sarif_path.read_text(encoding="utf-8"))
    assert SPECIAL in sarif["runs"][0]["results"][0]["message"]["text"]


def test_cli_sarif_and_junit_on_failing_run(tmp_path: Path):
    _scaffold(tmp_path, fixed=False)
    sarif_path = tmp_path / "mutiny.sarif"
    junit_path = tmp_path / "mutiny.xml"
    code = main(
        [
            "test",
            "--path",
            str(tmp_path),
            "--sarif",
            str(sarif_path),
            "--junit",
            str(junit_path),
        ]
    )
    assert code == 1
    sarif = json.loads(sarif_path.read_text(encoding="utf-8"))
    assert sarif["version"] == "2.1.0"
    assert sarif["runs"][0]["tool"]["driver"]["name"] == "mutiny"
    levels = {row["level"] for row in sarif["runs"][0]["results"]}
    assert "error" in levels
    assert any(row["ruleId"] == "refund_limit" for row in sarif["runs"][0]["results"])
    uri = sarif["runs"][0]["results"][0]["locations"][0]["physicalLocation"][
        "artifactLocation"
    ]["uri"]
    assert uri == "policy.json"

    suite = ET.parse(junit_path).getroot().find("testsuite")
    assert suite is not None
    assert suite.get("failures") == "1"
    failure = suite.find("testcase").find("failure")
    assert failure is not None
    assert "refund_limit" in (failure.get("message") or "") + (failure.text or "")


def test_cli_sarif_and_junit_on_passing_run(tmp_path: Path):
    _scaffold(tmp_path, fixed=True)
    sarif_path = tmp_path / "pass.sarif"
    junit_path = tmp_path / "pass.xml"
    code = run_tests(
        project_root=tmp_path,
        sarif_path=sarif_path,
        junit_path=junit_path,
    )
    assert code == 0
    sarif = json.loads(sarif_path.read_text(encoding="utf-8"))
    assert sarif["runs"][0]["results"]
    assert all(row["level"] == "note" for row in sarif["runs"][0]["results"])
    suite = ET.parse(junit_path).getroot().find("testsuite")
    assert suite is not None
    assert suite.get("failures") == "0"
    assert suite.get("tests") == "1"
    case = suite.find("testcase")
    assert case is not None
    assert case.find("failure") is None


def test_cli_exports_skipped_corrupt_regression(tmp_path: Path):
    _scaffold(tmp_path, fixed=True)
    (tmp_path / ".mutiny" / "tests" / "corrupt.json").write_text("{", encoding="utf-8")
    sarif_path = tmp_path / "skip.sarif"
    junit_path = tmp_path / "skip.xml"
    code = main(
        [
            "test",
            "--path",
            str(tmp_path),
            "--allow-skip",
            "--sarif",
            str(sarif_path),
            "--junit",
            str(junit_path),
        ]
    )
    assert code == 0
    sarif = json.loads(sarif_path.read_text(encoding="utf-8"))
    levels = {row["level"] for row in sarif["runs"][0]["results"]}
    assert "note" in levels
    assert "warning" in levels
    suite = ET.parse(junit_path).getroot().find("testsuite")
    assert suite is not None
    assert suite.get("skipped") == "1"
    skipped_cases = [
        case for case in suite.findall("testcase") if case.find("skipped") is not None
    ]
    assert len(skipped_cases) == 1


def test_cli_json_stdout_unchanged_when_exporting(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    _scaffold(tmp_path, fixed=True)
    sarif_path = tmp_path / "out.sarif"
    code = main(
        [
            "test",
            "--path",
            str(tmp_path),
            "--json",
            "--sarif",
            str(sarif_path),
        ]
    )
    assert code == 0
    data = json.loads(capsys.readouterr().out)
    assert data["passed"] == 1
    assert sarif_path.is_file()


def test_help_lists_sarif_and_junit(capsys: pytest.CaptureFixture[str]):
    with pytest.raises(SystemExit) as exc:
        main(["test", "--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "--sarif" in out
    assert "--junit" in out


def test_sarif_execution_successful_is_false_on_unexpected_skip(tmp_path: Path):
    _scaffold(tmp_path, fixed=True)
    (tmp_path / ".mutiny" / "tests" / "corrupt.json").write_text("{", encoding="utf-8")
    sarif_path = tmp_path / "skip.sarif"
    code = main(
        [
            "test",
            "--path",
            str(tmp_path),
            "--sarif",
            str(sarif_path),
        ]
    )
    assert code == 1
    sarif = json.loads(sarif_path.read_text(encoding="utf-8"))
    assert sarif["runs"][0]["invocations"][0]["executionSuccessful"] is False


def test_sarif_execution_successful_matches_allow_skip_verdict(tmp_path: Path):
    _scaffold(tmp_path, fixed=True)
    (tmp_path / ".mutiny" / "tests" / "corrupt.json").write_text("{", encoding="utf-8")
    sarif_pass = tmp_path / "allow_skip_pass.sarif"
    code_pass = main(
        [
            "test",
            "--path",
            str(tmp_path),
            "--allow-skip",
            "--sarif",
            str(sarif_pass),
        ]
    )
    assert code_pass == 0
    assert json.loads(sarif_pass.read_text(encoding="utf-8"))["runs"][0]["invocations"][0][
        "executionSuccessful"
    ] is True

    # With only a skipped regression and no passes, --allow-skip still exits 1.
    (tmp_path / ".mutiny" / "tests" / "refund_limit.json").unlink()
    sarif_only_skip = tmp_path / "allow_skip_only.sarif"
    code_only_skip = main(
        [
            "test",
            "--path",
            str(tmp_path),
            "--allow-skip",
            "--sarif",
            str(sarif_only_skip),
        ]
    )
    assert code_only_skip == 1
    assert json.loads(sarif_only_skip.read_text(encoding="utf-8"))["runs"][0][
        "invocations"
    ][0]["executionSuccessful"] is False


def test_build_sarif_execution_successful_default_and_override():
    report = _report(status="SKIPPED")
    assert (
        build_sarif(report, policy=_policy())["runs"][0]["invocations"][0][
            "executionSuccessful"
        ]
        is True
    )
    assert (
        build_sarif(report, policy=_policy(), execution_successful=False)["runs"][0][
            "invocations"
        ][0]["executionSuccessful"]
        is False
    )
