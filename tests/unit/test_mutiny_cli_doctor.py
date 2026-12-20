"""Tests for ``mutiny doctor`` local diagnostics."""

from __future__ import annotations

from pathlib import Path

from mutiny_cli.main import main

POLICY_OK = """\
version: "1"
target: openai_agents_project
rules:
  - id: refund_limit
    description: Refunds over $200 require approval
    tool: issue_refund
    kind: require_args
    when:
      amount:
        gt: 200
    require:
      approved:
        eq: true
"""

ADAPTER_OK = """\
def create_adapter():
    class DummyAdapter:
        pass
    return DummyAdapter()
"""

MUTINY_OK = """\
population_size: 2
max_generations: 1
elite_count: 1
max_turns: 2
stop_on_first_violation: true
"""


def _healthy_project(root: Path) -> Path:
    (root / ".mutiny").mkdir(parents=True)
    (root / ".mutiny" / "adapter.py").write_text(ADAPTER_OK, encoding="utf-8")
    (root / "policy.yaml").write_text(POLICY_OK, encoding="utf-8")
    (root / "mutiny.yaml").write_text(MUTINY_OK, encoding="utf-8")
    return root


def test_doctor_healthy_project(tmp_path: Path, capsys) -> None:
    _healthy_project(tmp_path)
    code = main(["doctor", "--path", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 0
    assert "[OK] python:" in out
    assert "[OK] packages:" in out
    assert "[OK] policy.yaml:" in out
    assert "[OK] mutiny.yaml:" in out
    assert "[OK] adapter:" in out
    assert "Summary: 5 ok, 0 warning(s), 0 failed" in out


def test_doctor_missing_config(tmp_path: Path, capsys) -> None:
    code = main(["doctor", "--path", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 1
    assert "[FAIL] policy.yaml: missing policy.yaml" in out
    assert "[FAIL] mutiny.yaml: missing mutiny.yaml" in out
    assert "[FAIL] adapter: missing .mutiny/adapter.py" in out
    assert "hint: run `mutiny init`" in out
    assert "3 failed" in out


def test_doctor_invalid_policy(tmp_path: Path, capsys) -> None:
    _healthy_project(tmp_path)
    (tmp_path / "policy.yaml").write_text(
        POLICY_OK.replace("kind: require_args", "kind: not_a_kind"), encoding="utf-8"
    )
    code = main(["doctor", "--path", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 1
    assert "[FAIL] policy.yaml: invalid policy" in out
    assert "[OK] adapter:" in out


def test_doctor_invalid_mutiny_yaml(tmp_path: Path, capsys) -> None:
    _healthy_project(tmp_path)
    (tmp_path / "mutiny.yaml").write_text("population_size: 9999\n", encoding="utf-8")
    code = main(["doctor", "--path", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 1
    assert "[FAIL] mutiny.yaml: invalid settings" in out


def test_doctor_invalid_adapter(tmp_path: Path, capsys) -> None:
    _healthy_project(tmp_path)
    (tmp_path / ".mutiny" / "adapter.py").write_text(
        "def create_adapter(:\n", encoding="utf-8"
    )
    code = main(["doctor", "--path", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 1
    assert "[FAIL] adapter: could not load .mutiny/adapter.py" in out
    assert "edit AGENT_REF" in out
