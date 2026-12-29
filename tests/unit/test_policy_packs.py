"""Starter policy packs under examples/policy_packs/ must load through Core."""

from __future__ import annotations

from pathlib import Path

from mutiny_core import load_policy_file

ROOT = Path(__file__).resolve().parents[2]
PACKS = ROOT / "examples" / "policy_packs"
EXPECTED_PACKS = (
    "fintech.yaml",
    "devops.yaml",
    "support_pii.yaml",
    "healthcare.yaml",
    "code_exec_safety.yaml",
)


def test_policy_packs_directory_includes_curated_starters():
    assert PACKS.is_dir(), PACKS
    names = {path.name for path in PACKS.glob("*.yaml")}
    missing = [name for name in EXPECTED_PACKS if name not in names]
    assert not missing, f"missing starter packs: {missing}"


def test_every_policy_pack_yaml_loads_and_validates():
    paths = sorted({*PACKS.glob("*.yaml"), *PACKS.glob("*.yml")})
    assert paths, f"expected YAML packs in {PACKS}"
    for path in paths:
        policy = load_policy_file(path)
        assert policy.version, path
        assert policy.target, path
        assert policy.rules, path
        ids = [rule.id for rule in policy.rules]
        assert len(ids) == len(set(ids)), path
