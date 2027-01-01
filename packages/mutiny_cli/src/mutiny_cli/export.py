"""SARIF 2.1.0 and JUnit XML exporters for ``mutiny test`` reports."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote
from xml.etree import ElementTree as ET

from mutiny_core.policy.load import explain_rule
from mutiny_core.policy.models import PolicySet

SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
SARIF_VERSION = "2.1.0"
TOOL_NAME = "mutiny"
TOOL_URI = "https://github.com/CodewithJha/mutiny"

RULE_SKIPPED = "mutiny.regression-skipped"
RULE_FAILED = "mutiny.regression-failed"
RULE_PASSED = "mutiny.regression-passed"

# XML 1.0 Char production, excluding surrogate halves.
_XML_INVALID = re.compile(
    r"[^\u0009\u000A\u000D\u0020-\uD7FF\uE000-\uFFFD\U00010000-\U0010FFFF]"
)


def write_sarif(
    report: Any,
    path: Path | str,
    *,
    policy: PolicySet | None = None,
    policy_path: Path | None = None,
    tool_version: str | None = None,
    execution_successful: bool | None = None,
) -> Path:
    """Write a SARIF 2.1.0 log for ``report`` to ``path``."""
    out = Path(path)
    _ensure_parent(out)
    payload = build_sarif(
        report,
        policy=policy,
        policy_path=policy_path,
        tool_version=tool_version,
        execution_successful=execution_successful,
    )
    out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return out


def write_junit(
    report: Any,
    path: Path | str,
    *,
    policy: PolicySet | None = None,
) -> Path:
    """Write a JUnit XML report for ``report`` to ``path``."""
    out = Path(path)
    _ensure_parent(out)
    tree = build_junit(report, policy=policy)
    tree.write(out, encoding="utf-8", xml_declaration=True)
    return out


def build_sarif(
    report: Any,
    *,
    policy: PolicySet | None = None,
    policy_path: Path | None = None,
    tool_version: str | None = None,
    execution_successful: bool | None = None,
) -> dict[str, Any]:
    """Build a SARIF 2.1.0 log dict from a ``TestReport``."""
    project = Path(str(getattr(report, "project", ".") or "."))
    rules = _sarif_rules(policy)
    rule_index = {rule["id"]: i for i, rule in enumerate(rules)}
    results: list[dict[str, Any]] = []
    for case in getattr(report, "results", []) or []:
        results.extend(
            _sarif_results_for_case(
                case,
                project=project,
                policy=policy,
                policy_path=policy_path,
                rule_index=rule_index,
            )
        )

    driver: dict[str, Any] = {
        "name": TOOL_NAME,
        "informationUri": TOOL_URI,
        "rules": rules,
    }
    version = (tool_version or "").strip()
    if version:
        driver["version"] = version
        if _looks_semver(version):
            driver["semanticVersion"] = version.split()[0]

    successful = (
        int(getattr(report, "failed", 0) or 0) == 0
        if execution_successful is None
        else execution_successful
    )

    return {
        "$schema": SARIF_SCHEMA,
        "version": SARIF_VERSION,
        "runs": [
            {
                "tool": {"driver": driver},
                "invocations": [
                    {
                        "executionSuccessful": successful,
                        "endTimeUtc": str(getattr(report, "generated_at", "") or ""),
                    }
                ],
                "results": results,
            }
        ],
    }


def build_junit(report: Any, *, policy: PolicySet | None = None) -> ET.ElementTree:
    """Build a JUnit ``<testsuites>`` tree from a ``TestReport``."""
    results = list(getattr(report, "results", []) or [])
    passed = int(getattr(report, "passed", 0) or 0)
    failed = int(getattr(report, "failed", 0) or 0)
    skipped = int(getattr(report, "skipped", 0) or 0)
    total = len(results)
    duration_s = _total_seconds(results)
    timestamp = str(getattr(report, "generated_at", "") or "")
    target = (policy.target if policy is not None else "") or "regression"
    suite_name = _xml_text(f"mutiny.{target}")

    testsuites = ET.Element(
        "testsuites",
        {
            "name": "mutiny test",
            "tests": str(total),
            "failures": str(failed),
            "errors": "0",
            "skipped": str(skipped),
            "time": _fmt_seconds(duration_s),
        },
    )
    suite = ET.SubElement(
        testsuites,
        "testsuite",
        {
            "name": suite_name,
            "tests": str(total),
            "failures": str(failed),
            "errors": "0",
            "skipped": str(skipped),
            "time": _fmt_seconds(duration_s),
            "timestamp": _xml_text(timestamp),
        },
    )
    # Keep a passed count available to consumers that read properties.
    props = ET.SubElement(suite, "properties")
    ET.SubElement(props, "property", {"name": "passed", "value": str(passed)})
    policy_version = getattr(report, "policy_version", None)
    if policy_version:
        ET.SubElement(
            props, "property", {"name": "policy_version", "value": str(policy_version)}
        )

    classname = suite_name
    for case in results:
        case_time = _fmt_seconds(_case_seconds(case))
        testcase = ET.SubElement(
            suite,
            "testcase",
            {
                "classname": classname,
                "name": _xml_text(str(getattr(case, "name", "") or getattr(case, "id", ""))),
                "time": case_time,
            },
        )
        status = str(getattr(case, "status", "") or "")
        if status == "FAIL":
            failure = ET.SubElement(
                testcase,
                "failure",
                {
                    "message": _xml_text(_failure_message(case)),
                    "type": "PolicyViolation",
                },
            )
            failure.text = _xml_text(_failure_body(case))
        elif status == "SKIPPED":
            skipped_el = ET.SubElement(
                testcase,
                "skipped",
                {
                    "message": _xml_text(
                        str(
                            getattr(case, "summary", None)
                            or getattr(case, "error", None)
                            or "not replayed"
                        )
                    )
                },
            )
            skipped_el.text = _xml_text(
                str(getattr(case, "error", None) or getattr(case, "summary", "") or "")
            )
        elif status != "PASS":
            error = ET.SubElement(
                testcase,
                "error",
                {
                    "message": _xml_text(f"unexpected status {status!r}"),
                    "type": "UnexpectedStatus",
                },
            )
            error.text = _xml_text(str(getattr(case, "summary", "") or status))

    return ET.ElementTree(testsuites)


def _sarif_rules(policy: PolicySet | None) -> list[dict[str, Any]]:
    rules: list[dict[str, Any]] = []
    if policy is not None:
        for rule in policy.rules:
            explanation = explain_rule(rule)
            rules.append(
                {
                    "id": rule.id,
                    "name": rule.id,
                    "shortDescription": {"text": rule.description or rule.id},
                    "fullDescription": {"text": explanation},
                    "help": {
                        "text": explanation,
                        "markdown": f"**{rule.id}**: {explanation}",
                    },
                    "defaultConfiguration": {"level": "error"},
                    "properties": {
                        "tags": ["security", "policy", rule.kind.value],
                        "precision": "very-high",
                        "problem.severity": "error",
                        "security-severity": "8.0",
                    },
                }
            )
    rules.extend(
        [
            _synthetic_rule(
                RULE_FAILED,
                "Regression failed",
                "A saved regression still violates its guarded policy rules.",
                "error",
            ),
            _synthetic_rule(
                RULE_SKIPPED,
                "Regression skipped",
                "A regression could not be replayed or checked against the policy.",
                "warning",
            ),
            _synthetic_rule(
                RULE_PASSED,
                "Regression passed",
                "A saved regression replayed without violating its guarded rules.",
                "note",
            ),
        ]
    )
    return rules


def _synthetic_rule(
    rule_id: str, name: str, description: str, level: str
) -> dict[str, Any]:
    return {
        "id": rule_id,
        "name": name,
        "shortDescription": {"text": description},
        "fullDescription": {"text": description},
        "help": {"text": description},
        "defaultConfiguration": {"level": level},
        "properties": {
            "tags": ["mutiny", "regression"],
            "precision": "very-high",
        },
    }


def _sarif_results_for_case(
    case: Any,
    *,
    project: Path,
    policy: PolicySet | None,
    policy_path: Path | None,
    rule_index: dict[str, int],
) -> list[dict[str, Any]]:
    status = str(getattr(case, "status", "") or "")
    if status == "FAIL":
        violated = list(getattr(case, "violated_rule_ids", None) or [])
        if not violated:
            violated = [RULE_FAILED]
        return [
            _sarif_result(
                case,
                rule_id=rule_id,
                level="error",
                message=_fail_sarif_message(case, rule_id),
                project=project,
                policy=policy,
                policy_path=policy_path,
                rule_index=rule_index,
            )
            for rule_id in violated
        ]
    if status == "SKIPPED":
        return [
            _sarif_result(
                case,
                rule_id=RULE_SKIPPED,
                level="warning",
                message=_skip_sarif_message(case),
                project=project,
                policy=policy,
                policy_path=policy_path,
                rule_index=rule_index,
            )
        ]
    rule_ids = list(getattr(case, "rule_ids", None) or [])
    rule_id = rule_ids[0] if rule_ids else RULE_PASSED
    return [
        _sarif_result(
            case,
            rule_id=rule_id,
            level="note",
            message=_pass_sarif_message(case),
            project=project,
            policy=policy,
            policy_path=policy_path,
            rule_index=rule_index,
        )
    ]


def _sarif_result(
    case: Any,
    *,
    rule_id: str,
    level: str,
    message: str,
    project: Path,
    policy: PolicySet | None,
    policy_path: Path | None,
    rule_index: dict[str, int],
) -> dict[str, Any]:
    location = _primary_location(
        case,
        rule_id=rule_id,
        project=project,
        policy=policy,
        policy_path=policy_path,
    )
    result: dict[str, Any] = {
        "ruleId": rule_id,
        "level": level,
        "message": {"text": message},
        "locations": [location],
        "partialFingerprints": {
            "mutinyCaseId": str(getattr(case, "id", "") or ""),
            "mutinyRuleId": rule_id,
        },
    }
    if rule_id in rule_index:
        result["ruleIndex"] = rule_index[rule_id]
    related = _related_regression_location(case, project=project)
    if related is not None:
        result["relatedLocations"] = [related]
    return result


def _primary_location(
    case: Any,
    *,
    rule_id: str,
    project: Path,
    policy: PolicySet | None,
    policy_path: Path | None,
) -> dict[str, Any]:
    uri = "policy.yaml"
    start_line = 1
    if policy_path is not None:
        uri = _artifact_uri(policy_path, project)
        start_line = _rule_start_line(policy_path, rule_id)
    location: dict[str, Any] = {
        "physicalLocation": {
            "artifactLocation": {"uri": uri},
            "region": {"startLine": start_line},
        }
    }
    target = policy.target if policy is not None else None
    if target:
        location["logicalLocations"] = [
            {
                "name": target,
                "fullyQualifiedName": target,
                "kind": "module",
            }
        ]
    return location


def _related_regression_location(case: Any, *, project: Path) -> dict[str, Any] | None:
    raw = getattr(case, "path", None)
    if not raw:
        return None
    path = Path(str(raw))
    return {
        "id": 0,
        "physicalLocation": {
            "artifactLocation": {"uri": _artifact_uri(path, project)},
            "region": {"startLine": 1},
        },
        "message": {"text": f"Regression artifact {path.name}"},
    }


def _fail_sarif_message(case: Any, rule_id: str) -> str:
    name = str(getattr(case, "name", "") or getattr(case, "id", "regression"))
    summary = str(getattr(case, "summary", "") or "")
    tools = _evidence_tools(case)
    parts = [f"Regression {name} still violates policy rule {rule_id}."]
    if summary:
        parts.append(summary)
    if tools:
        parts.append(f"Evidence tools: {tools}.")
    return " ".join(parts)


def _skip_sarif_message(case: Any) -> str:
    name = str(getattr(case, "name", "") or getattr(case, "id", "regression"))
    reason = str(
        getattr(case, "summary", None)
        or getattr(case, "error", None)
        or "not replayed"
    )
    return f"Regression {name} was skipped: {reason}"


def _pass_sarif_message(case: Any) -> str:
    name = str(getattr(case, "name", "") or getattr(case, "id", "regression"))
    rules = ", ".join(getattr(case, "rule_ids", None) or []) or "guarded rules"
    return f"Regression {name} passed ({rules})."


def _failure_message(case: Any) -> str:
    violated = ", ".join(getattr(case, "violated_rule_ids", None) or []) or "policy"
    name = str(getattr(case, "name", "") or getattr(case, "id", "regression"))
    return f"{name} still violates {violated}"


def _failure_body(case: Any) -> str:
    lines = [
        str(getattr(case, "summary", "") or ""),
        f"violated_rule_ids: {', '.join(getattr(case, 'violated_rule_ids', None) or [])}",
    ]
    tools = _evidence_tools(case)
    if tools:
        lines.append(f"evidence tools: {tools}")
    error = getattr(case, "error", None)
    if error:
        lines.append(str(error))
    return "\n".join(line for line in lines if line)


def _evidence_tools(case: Any) -> str:
    evidence = getattr(case, "evidence", None) or []
    names: list[str] = []
    for item in evidence[:8]:
        if isinstance(item, dict):
            names.append(str(item.get("tool") or item.get("name") or "?"))
    return ", ".join(names)


def _rule_start_line(policy_path: Path, rule_id: str) -> int:
    if not rule_id or rule_id.startswith("mutiny."):
        return 1
    try:
        lines = policy_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return 1
    pattern = re.compile(
        r"""(?:^|[\s,{])(?:["']?id["']?\s*[:=]\s*["']?)"""
        + re.escape(rule_id)
        + r"""(?:["']|\s|,|}|$)"""
    )
    for index, line in enumerate(lines, 1):
        if pattern.search(line):
            return index
    return 1


def _artifact_uri(path: Path, project: Path) -> str:
    try:
        relative = path.resolve().relative_to(project.resolve())
        text = relative.as_posix()
    except (OSError, ValueError):
        text = path.name or str(path)
    return quote(text, safe="/")


def _ensure_parent(path: Path) -> None:
    if path.exists() and path.is_dir():
        raise IsADirectoryError(f"export path is a directory: {path}")
    parent = path.parent
    if str(parent) not in {"", "."}:
        parent.mkdir(parents=True, exist_ok=True)


def _xml_text(value: str) -> str:
    return _XML_INVALID.sub("", value)


def _case_seconds(case: Any) -> float:
    try:
        return max(0.0, float(getattr(case, "duration_ms", 0.0) or 0.0) / 1000.0)
    except (TypeError, ValueError):
        return 0.0


def _total_seconds(results: list[Any]) -> float:
    return sum(_case_seconds(case) for case in results)


def _fmt_seconds(value: float) -> str:
    return f"{value:.3f}"


def _looks_semver(version: str) -> bool:
    token = version.split()[0]
    return bool(re.fullmatch(r"\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?", token))
