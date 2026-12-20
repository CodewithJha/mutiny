"""Output formatters (JUnit XML and SARIF 2.1.0) for ``mutiny test``."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from mutiny_cli.test_cmd import CaseResult, TestReport

SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
SARIF_VERSION = "2.1.0"
MUTINY_REPO_URL = "https://github.com/CodewithJha/mutiny"


def format_junit_xml(report: TestReport) -> str:
    """Render a ``TestReport`` as a standard JUnit XML string."""
    total_tests = len(report.results)
    total_time_s = sum(r.duration_ms for r in report.results) / 1000.0

    root = ET.Element(
        "testsuites",
        attrib={
            "tests": str(total_tests),
            "failures": str(report.failed),
            "errors": "0",
            "skipped": str(report.skipped),
            "time": f"{total_time_s:.6f}",
        },
    )
    suite = ET.SubElement(
        root,
        "testsuite",
        attrib={
            "name": "mutiny",
            "tests": str(total_tests),
            "failures": str(report.failed),
            "errors": "0",
            "skipped": str(report.skipped),
            "time": f"{total_time_s:.6f}",
            "timestamp": report.generated_at,
        },
    )

    for case in report.results:
        tc = ET.SubElement(
            suite,
            "testcase",
            attrib={
                "classname": "mutiny.regression",
                "name": case.name or case.id,
                "time": f"{case.duration_ms / 1000.0:.6f}",
            },
        )
        if case.status == "FAIL":
            rules = ", ".join(case.violated_rule_ids) or "policy violation"
            failure = ET.SubElement(
                tc,
                "failure",
                attrib={
                    "message": case.summary or f"violated {rules}",
                    "type": "PolicyViolation",
                },
            )
            failure.text = _failure_details(case)
        elif case.status == "SKIPPED":
            ET.SubElement(
                tc,
                "skipped",
                attrib={"message": case.summary or case.error or "skipped"},
            )

    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="unicode", xml_declaration=True) + "\n"


def format_sarif(
    report: TestReport, *, tool_version: str = "0.2.0"
) -> dict[str, Any]:
    """Render a ``TestReport`` as a SARIF 2.1.0 dictionary."""
    rules_by_id: dict[str, dict[str, Any]] = {}
    sarif_results: list[dict[str, Any]] = []
    project_root = Path(report.project)

    for case in report.results:
        uri = _relative_posix_path(case.path, project_root)
        location = {
            "physicalLocation": {
                "artifactLocation": {
                    "uri": uri,
                    "uriBaseId": "%SRCROOT%",
                },
                "region": {"startLine": 1},
            }
        }

        if case.status == "FAIL":
            rule_ids = case.violated_rule_ids or case.rule_ids or [case.id]
            for rid in rule_ids:
                _ensure_rule(rules_by_id, rid)
                sarif_results.append(
                    {
                        "ruleId": rid,
                        "level": "error",
                        "kind": "fail",
                        "message": {
                            "text": (
                                f"Regression '{case.name}' violated policy rule "
                                f"'{rid}'"
                                + (f": {case.summary}" if case.summary else "")
                            )
                        },
                        "locations": [location],
                        "properties": _case_properties(case),
                    }
                )
        elif case.status == "SKIPPED":
            rid = case.rule_ids[0] if case.rule_ids else case.id
            _ensure_rule(rules_by_id, rid)
            sarif_results.append(
                {
                    "ruleId": rid,
                    "level": "warning",
                    "kind": "open",
                    "message": {
                        "text": (
                            f"Regression '{case.name}' skipped: "
                            f"{case.summary or case.error or 'not replayed'}"
                        )
                    },
                    "locations": [location],
                    "properties": _case_properties(case),
                }
            )
        else:
            rid = case.rule_ids[0] if case.rule_ids else case.id
            _ensure_rule(rules_by_id, rid)
            sarif_results.append(
                {
                    "ruleId": rid,
                    "level": "none",
                    "kind": "pass",
                    "message": {
                        "text": (
                            f"Regression '{case.name}' passed "
                            f"({case.summary or 'no violations'})"
                        )
                    },
                    "locations": [location],
                    "properties": _case_properties(case),
                }
            )

    return {
        "$schema": SARIF_SCHEMA,
        "version": SARIF_VERSION,
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "Mutiny",
                        "informationUri": MUTINY_REPO_URL,
                        "version": tool_version,
                        "rules": list(rules_by_id.values()),
                    }
                },
                "results": sarif_results,
                "invocations": [
                    {
                        "executionSuccessful": True,
                        "endTimeUtc": report.generated_at,
                    }
                ],
            }
        ],
    }


def _failure_details(case: CaseResult) -> str:
    lines = [
        f"regression: {case.name} ({case.id})",
        f"path: {case.path}",
        f"violated_rule_ids: {', '.join(case.violated_rule_ids) or 'none'}",
    ]
    if case.summary:
        lines.append(f"summary: {case.summary}")
    if case.evidence:
        lines.append(f"evidence: {json.dumps(case.evidence)}")
    return "\n".join(lines)


def _ensure_rule(rules_by_id: dict[str, dict[str, Any]], rule_id: str) -> None:
    if rule_id not in rules_by_id:
        rules_by_id[rule_id] = {
            "id": rule_id,
            "name": rule_id,
            "shortDescription": {"text": f"Mutiny policy rule {rule_id}"},
        }


def _relative_posix_path(raw_path: str, project_root: Path) -> str:
    if not raw_path:
        return ".mutiny/tests"
    path = Path(raw_path)
    try:
        return path.resolve().relative_to(project_root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _case_properties(case: CaseResult) -> dict[str, Any]:
    props: dict[str, Any] = {
        "regressionId": case.id,
        "regressionName": case.name,
        "status": case.status,
        "durationMs": case.duration_ms,
        "ruleIds": list(case.rule_ids),
        "violatedRuleIds": list(case.violated_rule_ids),
    }
    if case.policy_version is not None:
        props["policyVersion"] = case.policy_version
    if case.evidence:
        props["evidence"] = case.evidence
    if case.error:
        props["error"] = case.error
    return props
