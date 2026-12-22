"""Compare ``mutiny test`` reports without replaying regressions."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

Case = tuple[str, set[str]]


def _load_report(path: Path) -> dict[str, Case]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        raise ValueError("expected a test report with a results array")
    cases: dict[str, Case] = {}
    for index, row in enumerate(data["results"]):
        if not isinstance(row, dict):
            raise ValueError(f"invalid result at index {index}")
        case_id = row.get("id")
        status = row.get("status")
        rules = row.get("violated_rule_ids")
        if (
            not isinstance(case_id, str)
            or not case_id
            or not isinstance(status, str)
            or status not in ("PASS", "FAIL", "SKIPPED")
            or not isinstance(rules, list)
            or not all(isinstance(rule, str) and rule for rule in rules)
            or (status == "FAIL") != bool(rules)
        ):
            raise ValueError(f"invalid result at index {index}")
        if case_id in cases:
            raise ValueError(f"duplicate regression ID at index {index}")
        cases[case_id] = (status, set(rules))
    return cases


def _compare(baseline: dict[str, Case], candidate: dict[str, Case]) -> dict[str, Any]:
    result: dict[str, Any] = {
        "new": [],
        "fixed": [],
        "unchanged": [],
        "missing_in_baseline": sorted(candidate.keys() - baseline.keys()),
        "missing_in_candidate": sorted(baseline.keys() - candidate.keys()),
        "skipped": [],
    }
    for case_id in sorted(baseline.keys() & candidate.keys()):
        old_status, old_rules = baseline[case_id]
        new_status, new_rules = candidate[case_id]
        if "SKIPPED" in (old_status, new_status):
            result["skipped"].append(
                {"id": case_id, "baseline": old_status, "candidate": new_status}
            )
            continue
        for category, rules in (
            ("new", new_rules - old_rules),
            ("fixed", old_rules - new_rules),
            ("unchanged", old_rules & new_rules),
        ):
            result[category].extend(
                {"id": case_id, "rule_id": rule} for rule in sorted(rules)
            )
    result["summary"] = {key: len(value) for key, value in result.items()}
    return result


def run_diff(
    *, baseline: Path, candidate: Path, json_out: bool, fail_on_regression: bool
) -> int:
    """Exit 1 for new comparable violations, 2 for invalid reports, 0 otherwise."""
    reports = []
    for label, path in (("baseline", baseline), ("candidate", candidate)):
        try:
            reports.append(_load_report(path))
        except (OSError, ValueError) as exc:
            print(f"error: invalid {label} report — {exc}", file=sys.stderr)
            return 2

    result = _compare(*reports)
    if json_out:
        print(json.dumps(result, indent=2))
    else:
        for key in ("new", "fixed", "unchanged"):
            for entry in result[key]:
                print(f"  {key}: {entry['id']!r} / {entry['rule_id']!r}")
        for key in ("missing_in_baseline", "missing_in_candidate"):
            for case_id in result[key]:
                print(f"  {key.replace('_', ' ')}: {case_id!r}")
        for entry in result["skipped"]:
            print(
                f"  skipped: {entry['id']!r} "
                f"({entry['baseline']} → {entry['candidate']})"
            )
        counts = result["summary"]
        print(
            f"Summary: {counts['new']} new, {counts['fixed']} fixed, "
            f"{counts['unchanged']} unchanged; "
            f"{counts['missing_in_baseline']} missing in baseline, "
            f"{counts['missing_in_candidate']} missing in candidate, "
            f"{counts['skipped']} skipped"
        )
    return 1 if fail_on_regression and result["new"] else 0
