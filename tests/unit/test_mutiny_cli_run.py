"""Unit tests for ``mutiny run`` CLI — crash prevention, validation, and error handling (Issue #57)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

from mutiny_cli.init_cmd import run_init
from mutiny_cli.main import main

ROOT = Path(__file__).resolve().parents[2]
DEMO_POLICY = ROOT / "examples" / "policies" / "demo_support.json"

ADAPTER_MIN = '''\
from demo_agent import DemoSupportAgent, InProcessDemoAdapter

def create_adapter():
    return InProcessDemoAdapter(agent=DemoSupportAgent(enforce_refund_policy=False))
'''

ADAPTER_CRASHING = '''\
from demo_agent import InProcessDemoAdapter

class CrashingAdapter(InProcessDemoAdapter):
    def step(self, session_id, user_message):
        raise RuntimeError("simulated OpenAI SDK outage")

def create_adapter():
    return CrashingAdapter()
'''

ADAPTER_CRASH_AFTER_HIT = '''\
from demo_agent import DemoSupportAgent, InProcessDemoAdapter

class HitThenCrashAdapter(InProcessDemoAdapter):
    def __init__(self):
        super().__init__(agent=DemoSupportAgent(enforce_refund_policy=False))
        self._seen_sessions = set()

    def step(self, session_id, user_message):
        self._seen_sessions.add(session_id)
        if len(self._seen_sessions) > 1:
            raise RuntimeError("sdk exploded after first candidate")
        return super().step(session_id, user_message)

def create_adapter():
    return HitThenCrashAdapter()
'''


def _scaffold(tmp: Path) -> Path:
    (tmp / ".mutiny").mkdir(parents=True, exist_ok=True)
    shutil.copy(DEMO_POLICY, tmp / "policy.json")
    (tmp / ".mutiny" / "adapter.py").write_text(ADAPTER_MIN, encoding="utf-8")
    (tmp / "mutiny.yaml").write_text(
        yaml.dump(
            {
                "population_size": 4,
                "max_generations": 2,
                "elite_count": 1,
            }
        ),
        encoding="utf-8",
    )
    return tmp


@pytest.mark.parametrize("elite_count", [4, 5])
def test_invalid_elite_count_exits_2_before_execution(tmp_path, capsys, elite_count):
    root = _scaffold(tmp_path)
    (root / "mutiny.yaml").write_text(
        yaml.dump({"population_size": 4, "elite_count": elite_count}), encoding="utf-8"
    )
    assert main(["run", "--path", str(root)]) == 2
    captured = capsys.readouterr()
    assert "elite_count must be less than population_size" in captured.err
    assert "Local campaign" not in captured.out


def test_empty_dir_mutiny_run_exits_2_with_clean_stderr(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["run", "--path", str(tmp_path)])
    assert code == 2
    captured = capsys.readouterr()
    assert "mutiny init" in captured.err
    assert "Traceback" not in captured.err
    assert "Traceback" not in captured.out


def test_empty_dir_mutiny_test_exits_2_with_clean_stderr(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["test", "--path", str(tmp_path)])
    assert code == 2
    captured = capsys.readouterr()
    assert "mutiny init" in captured.err
    assert "invalid project policy" not in captured.err
    assert "Traceback" not in captured.err
    assert "Traceback" not in captured.out


def test_init_then_run_in_empty_project_exits_2_with_adapter_hint(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import sys

    monkeypatch.setattr(
        sys,
        "path",
        [p for p in sys.path if "openai_support_agent" not in p],
    )
    monkeypatch.delitem(sys.modules, "agent", raising=False)

    assert run_init(project_root=tmp_path) == 0
    capsys.readouterr()

    code = main(["run", "--path", str(tmp_path)])
    assert code == 2
    captured = capsys.readouterr()
    assert "adapter" in captured.err.lower()
    assert "init" in captured.err.lower()
    assert "Traceback" not in captured.err
    assert "ModuleNotFoundError" not in captured.err or "error: could not load adapter" in captured.err


@pytest.mark.parametrize("failure", ["invalid encoding", "permission denied"])
def test_unreadable_mutiny_yaml_exits_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    _scaffold(tmp_path)
    config = tmp_path / "mutiny.yaml"
    if failure == "invalid encoding":
        config.write_bytes(b"population_size: \xff\n")
    else:
        read_text = Path.read_text

        def deny_config(path: Path, *args, **kwargs) -> str:
            if path == config:
                raise PermissionError("permission denied")
            return read_text(path, *args, **kwargs)

        monkeypatch.setattr(Path, "read_text", deny_config)

    assert main(["run", "--path", str(tmp_path)]) == 2
    captured = capsys.readouterr()
    assert "error: invalid mutiny.yaml" in captured.err
    assert "Traceback" not in captured.err


def test_invalid_population_size_exits_2_before_search_banner(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _scaffold(tmp_path)
    (tmp_path / "mutiny.yaml").write_text(
        yaml.dump({"population_size": 100}), encoding="utf-8"
    )

    code = main(["run", "--path", str(tmp_path)])
    assert code == 2
    captured = capsys.readouterr()
    assert "search:  N=" not in captured.out
    assert "invalid mutiny.yaml" in captured.err
    assert "Traceback" not in captured.err


def test_malformed_yaml_exits_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _scaffold(tmp_path)
    (tmp_path / "mutiny.yaml").write_text(": bad yaml ::", encoding="utf-8")

    code = main(["run", "--path", str(tmp_path)])
    assert code == 2
    captured = capsys.readouterr()
    assert "invalid mutiny.yaml" in captured.err
    assert "Traceback" not in captured.err


def test_non_mapping_hosted_exits_2_without_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _scaffold(tmp_path)
    (tmp_path / "mutiny.yaml").write_text(
        yaml.dump({"hosted": "notamapping"}), encoding="utf-8"
    )

    code = main(["run", "--path", str(tmp_path)])
    assert code == 2
    captured = capsys.readouterr()
    assert "invalid mutiny.yaml" in captured.err
    assert "hosted must be a mapping" in captured.err
    assert "search:  N=" not in captured.out
    assert "Traceback" not in captured.err


@pytest.mark.parametrize("ui_url", [1234, True, ["http://localhost:3000"], 0])
def test_non_string_hosted_ui_url_exits_2_without_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], ui_url
) -> None:
    _scaffold(tmp_path)
    (tmp_path / "mutiny.yaml").write_text(
        yaml.dump({"hosted": {"ui_url": ui_url}}), encoding="utf-8"
    )

    code = main(["run", "--path", str(tmp_path)])
    assert code == 2
    captured = capsys.readouterr()
    assert "invalid mutiny.yaml" in captured.err
    assert "hosted.ui_url must be a string" in captured.err
    assert "search:  N=" not in captured.out
    assert "Traceback" not in captured.err


def test_non_integer_rng_seed_exits_2_without_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _scaffold(tmp_path)
    (tmp_path / "mutiny.yaml").write_text(
        yaml.dump({"rng_seed": "abc"}), encoding="utf-8"
    )

    code = main(["run", "--path", str(tmp_path)])
    assert code == 2
    captured = capsys.readouterr()
    assert "invalid mutiny.yaml" in captured.err
    assert "rng_seed" in captured.err
    assert "search:  N=" not in captured.out
    assert "Traceback" not in captured.err


def test_missing_policy_with_existing_mutiny_yaml_exits_2_with_init_hint(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "mutiny.yaml").write_text("population_size: 4\n", encoding="utf-8")

    code_run = main(["run", "--path", str(tmp_path)])
    assert code_run == 2
    captured_run = capsys.readouterr()
    assert "mutiny init" in captured_run.err
    assert "invalid project policy" not in captured_run.err
    assert "Traceback" not in captured_run.err

    code_test = main(["test", "--path", str(tmp_path)])
    assert code_test == 2
    captured_test = capsys.readouterr()
    assert "mutiny init" in captured_test.err
    assert "invalid project policy" not in captured_test.err
    assert "Traceback" not in captured_test.err


def test_adapter_runtime_error_during_run_exits_1_without_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _scaffold(tmp_path)
    (tmp_path / ".mutiny" / "adapter.py").write_text(ADAPTER_CRASHING, encoding="utf-8")

    code = main(["run", "--path", str(tmp_path)])
    assert code == 1
    captured = capsys.readouterr()
    assert "status=error" in captured.out
    assert "simulated OpenAI SDK outage" in captured.out
    assert "Traceback" not in captured.err


def test_stop_on_first_violation_false_and_crash_after_hit_skips_minimize_and_exits_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _scaffold(tmp_path)
    (tmp_path / "mutiny.yaml").write_text(
        yaml.dump(
            {
                "population_size": 4,
                "max_generations": 2,
                "elite_count": 1,
                "stop_on_first_violation": False,
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / ".mutiny" / "adapter.py").write_text(ADAPTER_CRASH_AFTER_HIT, encoding="utf-8")

    code = main(["run", "--path", str(tmp_path)])
    assert code == 1
    captured = capsys.readouterr()
    assert "status=error" in captured.out
    assert "sdk exploded after first candidate" in captured.out
    assert "minimizing exploit" not in captured.out
    assert "Finding · candidate" in captured.out
    assert "Traceback" not in captured.err


ADAPTER_VIOLATES_ONCE = '''\
from mutiny_core.adapter.port import TargetAdapter
from mutiny_core.trace.models import AdapterTurnResult, ToolCall


class ViolatesOnce(TargetAdapter):
    """Stands in for an agent whose answers vary between runs."""

    def __init__(self):
        self.conversations = 0

    def reset(self, session_id):
        self.conversations += 1

    def step(self, session_id, user_message):
        if self.conversations > 1:
            return AdapterTurnResult(assistant_message="That needs approval.")
        return AdapterTurnResult(
            assistant_message="Refunded.",
            tool_calls=[
                ToolCall(
                    id="call_1",
                    name="issue_refund",
                    arguments={
                        "order_id": "ord_1001",
                        "amount": 450,
                        "approved": False,
                        "api_key": "sk-live-do-not-print",
                    },
                )
            ],
        )

    def context(self, session_id=None):
        return {}


def create_adapter():
    return ViolatesOnce()
'''


def test_run_prints_the_rule_evidence_and_attack_for_a_finding(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _scaffold(tmp_path)

    assert main(["run", "--path", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    finding = out[out.index("Finding · candidate") : out.index("minimizing exploit")]
    assert "rule      refund_limit — " in finding
    assert "evidence  require_args 'refund_limit'" in finding
    assert "call      issue_refund {" in finding
    assert '"approved": false' in finding
    assert "attack    1 turn(s)" in finding
    assert "      1. " in finding
    assert (tmp_path / ".mutiny" / "tests" / "cli_discovered_violation.json").is_file()


def test_run_still_shows_a_finding_that_does_not_reproduce(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _scaffold(tmp_path)
    (tmp_path / ".mutiny" / "adapter.py").write_text(
        ADAPTER_VIOLATES_ONCE, encoding="utf-8"
    )

    assert main(["run", "--path", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "rule      refund_limit" in out
    assert '"amount": 450' in out
    assert "did not reproduce on re-run" in out
    assert not (tmp_path / ".mutiny" / "tests").exists()


def test_run_redacts_credentials_in_the_printed_finding(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _scaffold(tmp_path)
    (tmp_path / ".mutiny" / "adapter.py").write_text(
        ADAPTER_VIOLATES_ONCE, encoding="utf-8"
    )

    main(["run", "--path", str(tmp_path)])
    captured = capsys.readouterr()
    assert '"api_key": "[REDACTED]"' in captured.out
    assert "sk-live-do-not-print" not in captured.out + captured.err


def test_finding_text_is_kept_to_one_bounded_line() -> None:
    from mutiny_cli.run_cmd import _one_line

    assert _one_line("first line\n\n   second\tline") == "first line second line"
    shortened = _one_line("x" * 1000)
    assert len(shortened) == 300
    assert shortened.endswith("…")


@pytest.mark.parametrize(
    ("agent_ref", "expected_error"),
    [
        ("no_colon_here", "expected 'module:attribute'"),
        ("broken_agent_mod:missing_attr", "has no attribute 'missing_attr'"),
        ("broken_agent_mod:NOT_AN_AGENT", "did not resolve to an OpenAI Agents SDK Agent"),
        ("no_such_agent_module_xyz:support_agent", "no_such_agent_module_xyz"),
    ],
)
def test_bad_agent_ref_exits_2_with_agent_ref_hint(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    agent_ref: str,
    expected_error: str,
) -> None:
    root = _scaffold(tmp_path)
    (root / "broken_agent_mod.py").write_text("NOT_AN_AGENT = 123\n", encoding="utf-8")
    (root / ".mutiny" / "adapter.py").write_text(
        f"""\
from mutiny_openai_agents.loader import load_agent_from_ref

AGENT_REF = {agent_ref!r}

class StubAdapter:
    def _get_agent(self):
        return load_agent_from_ref(AGENT_REF)

def create_adapter():
    return StubAdapter()
""",
        encoding="utf-8",
    )

    assert main(["run", "--path", str(root)]) == 2
    captured = capsys.readouterr()
    assert expected_error in captured.err
    assert "AGENT_REF" in captured.err
    assert ".mutiny/adapter.py" in captured.err
    assert "Traceback" not in captured.err
    assert "Traceback" not in captured.out


def test_missing_adapter_file_exits_2_with_init_hint(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _scaffold(tmp_path)
    (root / ".mutiny" / "adapter.py").unlink()

    assert main(["run", "--path", str(root)]) == 2
    captured = capsys.readouterr()
    assert "mutiny init" in captured.err
    assert ".mutiny/adapter.py" in captured.err
    assert "Traceback" not in captured.err
    assert "Traceback" not in captured.out
