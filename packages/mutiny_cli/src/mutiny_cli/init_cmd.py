"""``mutiny init`` — scaffold adapter stub + policy + campaign config."""

from __future__ import annotations

import sys
from pathlib import Path

from mutiny_cli.init_templates import (
    DEFAULT_ADAPTER,
    scaffold_for,
)

# Preserve historical import surface used by tests and docs.
ADAPTER_STUB, POLICY_YAML, MUTINY_YAML, _DEFAULT_HINT = scaffold_for(DEFAULT_ADAPTER)


def run_init(
    *,
    project_root: Path,
    force: bool = False,
    adapter: str | None = None,
) -> int:
    try:
        adapter_stub, policy_yaml, mutiny_yaml, next_hint = scaffold_for(adapter)
    except ValueError as exc:
        print(f"error: {exc}")
        return 2

    root = project_root.resolve()
    if root.exists() and not root.is_dir():
        print(f"error: project path is not a directory: {root}", file=sys.stderr)
        return 2

    mutiny_dir = root / ".mutiny"
    adapter_path = mutiny_dir / "adapter.py"
    policy_path = root / "policy.yaml"
    config_path = root / "mutiny.yaml"

    created: list[str] = []
    skipped: list[str] = []

    mutiny_dir.mkdir(parents=True, exist_ok=True)
    init_py = mutiny_dir / "__init__.py"
    if not init_py.exists():
        init_py.write_text(
            '"""Mutiny project scaffolding (generated)."""\n', encoding="utf-8"
        )
        created.append(str(init_py.relative_to(root)))

    for path, content in (
        (adapter_path, adapter_stub),
        (policy_path, policy_yaml),
        (config_path, mutiny_yaml),
    ):
        if path.exists() and not force:
            skipped.append(str(path.relative_to(root)))
            continue
        path.write_text(content, encoding="utf-8")
        created.append(str(path.relative_to(root)))

    print()
    print("✓ Mutiny initialized")
    print(f"  project: {root}")
    if created:
        print("  created:")
        for item in created:
            print(f"    • {item}")
    if skipped:
        print("  skipped (already exists — use --force to overwrite):")
        for item in skipped:
            print(f"    • {item}")
    print()
    print("Next steps")
    print(f"  1. {next_hint}")
    print("  2. Review policy.yaml       → match YOUR tool names (version field)")
    print("  3. mutiny run              → local campaign (default; this project's policy)")
    print("  4. mutiny run --hosted     → local execution + redacted Hosted sync (opt-in)")
    print()
    print("Authorized testing only. Mock / sandbox tools recommended.")
    return 0
