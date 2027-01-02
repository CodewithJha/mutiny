"""Ensure mutiny run, mutiny test, and ConnectedSdkClient deterministically close adapters (#291)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from mutiny_cli import doctor_cmd, run_cmd, test_cmd
from mutiny_core import load_project_policy
from mutiny_core.adapter import TargetAdapter
from mutiny_core.trace import AdapterTurnResult

ROOT = Path(__file__).resolve().parents[2]
DEMO_POLICY = ROOT / "examples" / "policies" / "demo_support.json"
REGRESSION = ROOT / "examples" / "regressions" / "refund_limit_m5.json"


class _ClosableAdapter(TargetAdapter):
    def __init__(self, *, fail_step: bool = False) -> None:
        self.closed = 0
        self.fail_step = fail_step

    def reset(self, session_id: str) -> None:
        if self.fail_step:
            from mutiny_core.adapter import ToolsNotObservableError

            raise ToolsNotObservableError("unobservable target")

    def step(self, session_id: str, user_message: str) -> AdapterTurnResult:
        return AdapterTurnResult(assistant_message="ok")

    def context(self, session_id: str | None = None) -> dict:
        return {}

    def close(self) -> None:
        self.closed += 1


def test_run_local_closes_adapter_on_success_and_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(run_cmd, "try_openai_compatible_from_env", lambda: None)
    shutil.copy(DEMO_POLICY, tmp_path / "policy.json")
    policy, _ = load_project_policy(tmp_path)
    cfg = {"population_size": 2, "max_generations": 1, "elite_count": 1, "max_turns": 1}

    ok_adapter = _ClosableAdapter()
    outcome = run_cmd._run_local(tmp_path, cfg, policy, adapter=ok_adapter)
    assert outcome.exit_code == 0
    assert ok_adapter.closed == 1

    bad_adapter = _ClosableAdapter(fail_step=True)
    err_outcome = run_cmd._run_local(tmp_path, cfg, policy, adapter=bad_adapter)
    assert err_outcome.exit_code == 1
    assert bad_adapter.closed == 1

    boom_adapter = _ClosableAdapter()
    monkeypatch.setattr(
        run_cmd.CampaignEngine,
        "run",
        lambda _self: (_ for _ in ()).throw(RuntimeError("unexpected engine crash")),
    )
    with pytest.raises(RuntimeError, match="unexpected engine crash"):
        run_cmd._run_local(tmp_path, cfg, policy, adapter=boom_adapter)
    assert boom_adapter.closed == 1


def test_run_tests_closes_adapter_after_replay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".mutiny" / "tests").mkdir(parents=True)
    shutil.copy(DEMO_POLICY, tmp_path / "policy.json")
    shutil.copy(REGRESSION, tmp_path / ".mutiny" / "tests" / "refund_limit.json")

    created: list[_ClosableAdapter] = []

    def fake_loader(_root: Path):
        def factory() -> _ClosableAdapter:
            inst = _ClosableAdapter()
            created.append(inst)
            return inst

        return factory

    monkeypatch.setattr(test_cmd, "load_adapter_factory", fake_loader)
    code = test_cmd.run_tests(project_root=tmp_path)
    assert code == 0
    assert len(created) == 1
    assert created[0].closed == 1


def test_connected_sdk_client_closes_event_loop_on_init_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from mutiny_mcp import sdk

    created_loops = []
    real_new_loop = sdk.asyncio.new_event_loop

    def tracking_new_loop():
        lp = real_new_loop()
        created_loops.append(lp)
        return lp

    monkeypatch.setattr(sdk.asyncio, "new_event_loop", tracking_new_loop)
    monkeypatch.setattr(sdk, "require_mcp", lambda: (_ for _ in ()).throw(RuntimeError("no mcp")))

    with pytest.raises(RuntimeError, match="no mcp"):
        sdk.ConnectedSdkClient(url="http://127.0.0.1:9999/mcp")

    assert len(created_loops) == 1
    assert created_loops[0].is_closed()


@pytest.mark.parametrize("fail_load", [False, True])
def test_doctor_closes_adapter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fail_load: bool
) -> None:
    class DoctorAdapter(_ClosableAdapter):
        def _get_agent(self) -> None:
            if fail_load:
                raise RuntimeError("agent failed to load")

    (tmp_path / ".mutiny").mkdir()
    (tmp_path / ".mutiny" / "adapter.py").touch()
    adapter = DoctorAdapter()
    monkeypatch.setattr(doctor_cmd, "ensure_project_on_path", lambda root: None)
    monkeypatch.setattr(doctor_cmd, "load_adapter_factory", lambda root: lambda: adapter)

    check = doctor_cmd._check_adapter(tmp_path)

    assert check.status == ("fail" if fail_load else "ok")
    assert adapter.closed == 1
