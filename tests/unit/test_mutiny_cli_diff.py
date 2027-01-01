"""Compare local test reports and run artifacts without executing an adapter."""

import json

import pytest

from mutiny_cli.main import main
from mutiny_core.regress import RegressionExpected, RegressionProvenance, RegressionTest


def case(id, status, *rules):
    return {"id": id, "status": status, "violated_rule_ids": list(rules)}


def reports(tmp_path, baseline, candidate):
    paths = [tmp_path / name for name in ("baseline.json", "candidate.json")]
    for path, rows in zip(paths, (baseline, candidate)):
        path.write_text(json.dumps({"results": rows}), encoding="utf-8")
    return ["diff", *map(str, paths)]


def test_no_diff(tmp_path, capsys):
    args = reports(tmp_path, [case("one", "FAIL", "r")], [case("one", "FAIL", "r")])
    assert main(args + ["--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["new"] == out["fixed"] == []
    assert out["unchanged"] == [{"id": "one", "rule_id": "r"}]


def test_new_and_fixed_rules_in_same_case(tmp_path, capsys):
    args = reports(
        tmp_path,
        [case("one", "FAIL", "old", "shared"), case("two", "PASS")],
        [case("two", "FAIL", "new"), case("one", "FAIL", "shared", "new")],
    )
    assert main(args + ["--json"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["new"] == [{"id": "one", "rule_id": "new"}, {"id": "two", "rule_id": "new"}]
    assert out["fixed"] == [{"id": "one", "rule_id": "old"}]
    assert out["unchanged"] == [{"id": "one", "rule_id": "shared"}]
    assert main(args + ["--no-fail-on-regression"]) == 0
    assert "2 new, 1 fixed, 1 unchanged" in capsys.readouterr().out


def test_fixed_violation(tmp_path, capsys):
    args = reports(tmp_path, [case("one", "FAIL", "r")], [case("one", "PASS")])
    assert main(args + ["--json"]) == 0
    assert json.loads(capsys.readouterr().out)["fixed"] == [{"id": "one", "rule_id": "r"}]


def test_missing_and_skipped_are_not_fixed_or_new(tmp_path, capsys):
    args = reports(
        tmp_path,
        [case("removed", "FAIL", "r"), case("a", "PASS"), case("b", "SKIPPED")],
        [case("added", "FAIL", "r"), case("a", "SKIPPED"), case("b", "FAIL", "r")],
    )
    assert main(args + ["--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["new"] == out["fixed"] == out["unchanged"] == []
    assert out["missing_in_candidate"] == ["removed"]
    assert out["missing_in_baseline"] == ["added"]
    assert out["skipped"] == [
        {"id": "a", "baseline": "PASS", "candidate": "SKIPPED"},
        {"id": "b", "baseline": "SKIPPED", "candidate": "FAIL"},
    ]


def test_failing_case_now_skipped_fails_the_gate(tmp_path, capsys):
    args = reports(tmp_path, [case("one", "FAIL", "r")], [case("one", "SKIPPED")])
    assert main(args + ["--json"]) == 1
    captured = capsys.readouterr()
    out = json.loads(captured.out)
    assert out["new"] == out["fixed"] == []
    assert out["skipped"] == [{"id": "one", "baseline": "FAIL", "candidate": "SKIPPED"}]
    assert "1 failing case(s) were skipped" in captured.err
    assert main(args + ["--no-fail-on-regression"]) == 0


def artifacts(tmp_path, baseline, candidate, targets=("agent", "agent")):
    paths = []
    for name, rules, target in zip(("baseline", "candidate"), (baseline, candidate), targets):
        artifact = RegressionTest(
            name=name,
            target=target,
            policy_rule_ids=rules,
            conversation=[f"private {name}"],
            expected=RegressionExpected(must_not_violate=rules),
            provenance=RegressionProvenance(
                campaign_id=name, minimized_from_turns=1, minimized_turn_count=1
            ),
        )
        path = tmp_path / f"{name}.json"
        path.write_text(artifact.model_dump_json(), encoding="utf-8")
        paths.append(path)
    return ["diff", *map(str, paths)]


@pytest.mark.parametrize("baseline, candidate, code, new, fixed, unchanged", [
    (["r"], ["r"], 0, [], [], ["r"]),
    (["r"], ["r", "s"], 1, ["s"], [], ["r"]),
    (["r", "s"], ["r"], 0, [], ["s"], ["r"]),
    (["r"], ["s"], 1, ["s"], ["r"], []),
])
def test_run_artifacts(tmp_path, capsys, baseline, candidate, code, new, fixed, unchanged):
    args = artifacts(tmp_path, baseline, candidate)
    assert main(args + ["--json"]) == code
    output = capsys.readouterr().out
    out = json.loads(output)
    for key, rules in (("new", new), ("fixed", fixed), ("unchanged", unchanged)):
        assert out[key] == [{"id": "agent", "rule_id": rule} for rule in rules]
    assert "private" not in output
    assert main(args + ["--no-fail-on-regression"]) == 0


def test_run_artifacts_for_different_targets(tmp_path, capsys):
    assert main(artifacts(tmp_path, ["r"], ["r"], targets=("agent", "other"))) == 2
    captured = capsys.readouterr()
    assert not captured.out
    assert "different policy targets" in captured.err


def test_run_artifact_with_test_report(tmp_path, capsys):
    args = artifacts(tmp_path, ["r"], ["r"])
    (tmp_path / "candidate.json").write_text(
        json.dumps({"results": [case("one", "PASS")]}), encoding="utf-8"
    )
    assert main(args) == 2
    captured = capsys.readouterr()
    assert not captured.out
    assert "cannot compare a run artifact with a test report" in captured.err


@pytest.mark.parametrize("change", [
    {"policy_rule_ids": []},
    {"policy_rule_ids": [""]},
    {"policy_rule_ids": "r"},
    {"target": ""},
    {"conversation": "private text"},
    {"expected": None},
])
def test_invalid_run_artifact(tmp_path, capsys, change):
    args = artifacts(tmp_path, ["r"], ["r"])
    path = tmp_path / "baseline.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), **change}), encoding="utf-8")
    assert main(args + ["--json"]) == 2
    captured = capsys.readouterr()
    assert not captured.out
    assert "error: invalid baseline report" in captured.err
    assert "private" not in captured.err


@pytest.mark.parametrize("bad", [
    {},
    {"results": None},
    {"results": [case("dup", "PASS"), case("dup", "PASS")]},
    {"results": [case("one", "UNKNOWN")]},
    {"results": [case("one", "FAIL")]},
    {"results": [case("one", "PASS", "r")]},
    {"results": [{"id": "one", "status": "FAIL", "violated_rule_ids": "r"}]},
])
def test_invalid_report(tmp_path, capsys, bad):
    args = reports(tmp_path, [], [])
    (tmp_path / "baseline.json").write_text(json.dumps(bad), encoding="utf-8")
    assert main(args + ["--json"]) == 2
    captured = capsys.readouterr()
    assert not captured.out
    assert "error:" in captured.err


def test_missing_file(tmp_path, capsys):
    args = reports(tmp_path, [], [])
    (tmp_path / "baseline.json").unlink()
    assert main(args) == 2
    assert "error:" in capsys.readouterr().err


def test_matches_id_ignores_evidence_and_deduplicates_rules(tmp_path, capsys):
    baseline = {**case("one", "FAIL", "r", "r"), "name": "old", "evidence": ["unused"]}
    candidate = {**case("one", "FAIL", "r"), "name": "new", "evidence": ["private"]}
    args = reports(tmp_path, [baseline], [candidate])
    assert main(args + ["--json"]) == 0
    output = capsys.readouterr().out
    out = json.loads(output)
    assert out["unchanged"] == [{"id": "one", "rule_id": "r"}]
    assert out["summary"]["unchanged"] == 1
    assert "private" not in output and "evidence" not in output


def test_empty_reports(tmp_path, capsys):
    assert main(reports(tmp_path, [], []) + ["--json"]) == 0
    assert all(count == 0 for count in json.loads(capsys.readouterr().out)["summary"].values())


def test_comparison_accepts_native_test_report_schema(tmp_path, capsys):
    from mutiny_cli.test_cmd import CaseResult, TestReport

    paths = []
    for name, status, violations in [
        ("baseline", "PASS", []),
        ("candidate", "FAIL", ["example_rule"]),
    ]:
        report = TestReport(
            generated_at="2026-12-22T00:00:00Z",
            project="synthetic",
            policy_version="1",
            results=[CaseResult(
                id="example", name="Example", path="example.json", status=status,
                duration_ms=1, policy_version="1", rule_ids=["example_rule"],
                violated_rule_ids=violations,
            )],
            passed=int(status == "PASS"), failed=int(status == "FAIL"), skipped=0,
        )
        path = tmp_path / f"{name}.json"
        path.write_text(json.dumps(report.to_dict()), encoding="utf-8")
        paths.append(path)
    assert main(["diff", *map(str, paths), "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["new"] == [
        {"id": "example", "rule_id": "example_rule"}
    ]
