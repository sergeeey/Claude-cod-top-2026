"""The demo BENCHMARK.md tells readers to run must agree with the shipped guard."""

import os
import subprocess
import sys
from pathlib import Path

DEMO = Path(__file__).parent.parent / "examples" / "validation-theater-trap" / "run_trap.py"


def test_the_demo_matches_the_guard():
    proc = subprocess.run(
        [sys.executable, str(DEMO)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        # WHY: without it a Windows pipe uses the code page and the dash in the output is not UTF-8.
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "FLAGGED" in proc.stdout
