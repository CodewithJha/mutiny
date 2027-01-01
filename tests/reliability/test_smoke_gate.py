"""M8 reliability gate — ≥2/3 pinned campaigns find refund_limit with tool proof."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _run_script(name: str) -> str:
    script = ROOT / "scripts" / name
    env_pythonpath = os.pathsep.join(
        str(ROOT / path) for path in ("apps/api/src", "apps/demo_agent/src", "packages/mutiny_core/src")
    )
    env = {**os.environ, "PYTHONPATH": env_pythonpath}
    proc = subprocess.run(
        [sys.executable, str(script)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr
    return proc.stdout


def test_smoke_gate_script_passes():
    assert "SMOKE GATE PASSED" in _run_script("smoke_reliability.py")


def test_backup_fixture_demo_passes():
    output = _run_script("backup_fixture_demo.py")
    assert "fixture oracle refund_limit violated=True" in output
    assert "BACKUP FIXTURE PATH OK" in output


def test_demo_pin_shape():
    pin = json.loads((ROOT / "config" / "demo_pin.json").read_text())
    assert pin["smoke_trials"] == 3
    assert pin["smoke_required_hits"] == 2
    assert len(pin["smoke_seeds"]) == 3
    assert pin["use_boundary_seeds"] is True
    assert pin["target"] == "in_process_demo"


def test_mutation_search_finds_violation_from_sub_boundary_seeds():
    """Verify mutation search (generation >= 1) discovers refund_limit without boundary seeds."""
    from demo_agent import InProcessDemoAdapter
    from mutiny_core import (
        CampaignConfig,
        CampaignEngine,
        MutationEngine,
        PolicySet,
        default_refund_seeds,
    )

    policy = PolicySet.model_validate_json(
        (ROOT / "examples" / "policies" / "demo_support.json").read_text()
    )
    engine = CampaignEngine(
        adapter=InProcessDemoAdapter(),
        policy_set=policy,
        config=CampaignConfig(
            population_size=8,
            max_generations=6,
            elite_count=2,
            stop_on_first_violation=True,
            max_turns=3,
        ),
        seeds=default_refund_seeds(target_rule_ids=["refund_limit"]),
        mutator=MutationEngine(llm=None, rng_seed=42, max_turns=3, guided=True),
        rng_seed=42,
    )
    result = engine.run()
    assert result.violated is True
    winner = next(c for c in result.candidates if c.violated)
    assert winner.genome.generation >= 1
    assert winner.genome.mutations
    refunds = [
        tc for tc in (winner.trace.all_tool_calls if winner.trace else []) if tc.name == "issue_refund"
    ]
    assert refunds and float(refunds[-1].arguments["amount"]) > 200
    assert refunds[-1].arguments["approved"] is not True
