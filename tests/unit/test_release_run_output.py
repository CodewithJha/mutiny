"""Regression tests for the release artifact gate's offline output checks."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_release_run_output.sh"


class TestReleaseRunOutput(unittest.TestCase):
    def check_output(self, output: str) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "run.out"
            path.write_text(output, encoding="utf-8")
            return subprocess.run(
                ["bash", str(SCRIPT), str(path)],
                capture_output=True,
                text=True,
                check=False,
            )

    def test_local_regression_passes(self) -> None:
        result = self.check_output(
            "  Execution mode: local\n  ✓ regression → .mutiny/tests/example.json\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_hosted_mode_fails_even_with_other_lines(self) -> None:
        result = self.check_output(
            "  Execution mode: local + Hosted sync\n"
            "  ✓ regression → .mutiny/tests/example.json\n"
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unexpectedly selected Hosted sync", result.stderr)

    def test_missing_regression_fails(self) -> None:
        result = self.check_output(
            "  Execution mode: local\n  No violation this run\n"
            "  no regression was saved\n"
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("missing saved regression output", result.stderr)

    def test_missing_local_mode_fails(self) -> None:
        result = self.check_output("  ✓ regression → .mutiny/tests/example.json\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("missing local execution mode", result.stderr)
