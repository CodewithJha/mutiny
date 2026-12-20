"""Unit tests for ``scripts/dev.sh`` preflight checks."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DEV_SH = REPO / "scripts" / "dev.sh"


def test_dev_sh_fails_fast_when_node_modules_missing(tmp_path: Path) -> None:
    """When apps/web/node_modules is absent, dev.sh exits 1 with an actionable hint."""
    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    target_script = scripts_dir / "dev.sh"
    shutil.copy2(DEV_SH, target_script)
    (tmp_path / "apps" / "web").mkdir(parents=True)

    proc = subprocess.run(
        ["bash", str(target_script)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1
    assert "apps/web/node_modules is missing" in proc.stderr
    assert "cd apps/web && npm install" in proc.stderr
