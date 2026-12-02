"""Edge cases found by the acceptance of 4bd2943 (F5, F6)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "scripts" / "goal_state.py"
CONTRACT = "# M\n\n## Goal\nShip it.\n\n## DoD\n1. A.\n\n## Constraints\nNo live.\n"


def _tool(cwd: Path, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-X", "utf8=0", str(TOOL), *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        timeout=30,
    )


def _contract(tmp_path: Path, text: str = CONTRACT) -> Path:
    path = tmp_path / "CONTRACT.md"
    path.write_text(text, encoding="utf-8")
    return path


def test_a_contract_without_a_goal_section_is_refused(tmp_path):
    _contract(tmp_path, CONTRACT.replace("## Goal", "## Objective"))

    result = _tool(tmp_path, "init", "--contract", "CONTRACT.md")

    assert result.returncode == 1
    assert b"no goal section" in result.stdout
    assert not (tmp_path / "state.json").exists()


def test_a_russian_goal_heading_is_accepted(tmp_path):
    _contract(tmp_path, CONTRACT.replace("## Goal", "## Цель"))

    assert _tool(tmp_path, "init", "--contract", "CONTRACT.md").returncode == 0


def test_a_blank_next_action_is_refused(tmp_path):
    _contract(tmp_path)
    assert _tool(tmp_path, "init", "--contract", "CONTRACT.md").returncode == 0
    before = (tmp_path / "state.json").read_bytes()

    result = _tool(
        tmp_path,
        "decide",
        "--contract",
        "CONTRACT.md",
        "--verdict",
        "CONTINUE",
        "--evidence",
        "e",
        "--next",
        "   ",
    )

    assert result.returncode == 1
    assert (tmp_path / "state.json").read_bytes() == before


def test_a_deeply_nested_state_is_an_error_not_a_traceback(tmp_path):
    _contract(tmp_path)
    state = tmp_path / "state.json"
    state.write_text("[" * 200_000 + "]" * 200_000, encoding="utf-8")
    before = state.read_bytes()

    result = _tool(tmp_path, "check", "--contract", "CONTRACT.md", "--state", "state.json")

    assert result.returncode == 2
    assert b"error: invalid state or contract" in result.stdout, result.stderr
    assert b"Traceback" not in result.stderr
    assert state.read_bytes() == before


def test_a_goal_outside_the_code_page_can_still_be_checked(tmp_path):
    _contract(tmp_path, CONTRACT.replace("Ship it.", "Ship → 中 it."))
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}
    assert _tool(tmp_path, "init", "--contract", "CONTRACT.md", env=env).returncode == 0
    assert (
        _tool(
            tmp_path,
            "decide",
            "--contract",
            "CONTRACT.md",
            "--verdict",
            "CONTINUE",
            "--evidence",
            "e",
            "--next",
            "→ 中",
            env=env,
        ).returncode
        == 0
    )

    result = _tool(tmp_path, "check", "--contract", "CONTRACT.md", env=env)

    assert result.returncode == 0, result.stdout + result.stderr
    assert b"last decision CONTINUE" in result.stdout
    assert json.loads((tmp_path / "state.json").read_text("utf-8"))["decisions"]
