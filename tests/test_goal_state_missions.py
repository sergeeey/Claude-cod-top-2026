"""A program of several missions: one blocked mission must not vanish when work moves on.

M6 of the Native Intelligence Evolution program: the goal state had one flat log, and the status
showed only the last decision, so a mission blocked on Monday disappeared behind Tuesday's progress
on another. All data is synthetic.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "goal_state.py"
_spec = importlib.util.spec_from_file_location("goal_state", SCRIPT)
gs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gs)

CONTRACT = """# Program

## Goal
Deliver the program.

## DoD
1. M1 verified.
2. M2 verified.

## Constraints
No publication.
"""


@pytest.fixture
def program(tmp_path):
    contract, state = tmp_path / "CONTRACT.md", tmp_path / "state.json"
    contract.write_text(CONTRACT, encoding="utf-8")
    assert gs.main(["init", "--contract", str(contract), "--state", str(state)]) == 0

    def decide(verdict, evidence, nxt="", mission=""):
        args = ["decide", "--contract", str(contract), "--state", str(state)]
        args += ["--verdict", verdict, "--evidence", evidence]
        if nxt:
            args += ["--next", nxt]
        if mission:
            args += ["--mission", mission]
        return gs.main(args)

    def check():
        done = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "check",
                "--contract",
                str(contract),
                "--state",
                str(state),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        return done.returncode, done.stdout

    return contract, state, decide, check


def test_a_blocked_mission_stays_listed_while_other_work_goes_on(program):
    _, _, decide, check = program
    assert decide("BLOCKED", "M2 needs an owner decision on the plugin name", mission="M2") == 0
    assert decide("CONTINUE", "M3 gates green", "start M4", mission="M3") == 0

    code, out = check()

    assert code == 0
    assert "last decision CONTINUE" in out and "start M4" in out
    assert "blocked: M2" in out and "owner decision" in out


def test_the_blocker_goes_when_the_mission_moves_again(program):
    _, _, decide, check = program
    decide("BLOCKED", "waiting for a decision", mission="M2")
    decide("CONTINUE", "decision received", "resume M2", mission="M2")

    code, out = check()

    assert code == 0 and "blocked" not in out


def test_only_the_latest_decision_of_each_mission_counts(program):
    _, _, decide, check = program
    decide("BLOCKED", "first blocker", mission="M2")
    decide("BLOCKED", "second blocker", mission="M2")
    decide("BLOCKED", "other blocker", mission="M5")

    out = check()[1]

    assert out.count("blocked: M2") == 1 and "second blocker" in out and "first blocker" not in out
    assert "blocked: M5" in out


def test_a_log_without_missions_prints_what_it_printed_before(program):
    _, _, decide, check = program
    decide("CONTINUE", "gates green", "run the rehearsal")

    assert check() == (0, "ok: goal unchanged; last decision CONTINUE; next: run the rehearsal\n")


def test_a_mission_label_is_recorded_and_the_decision_log_stays_append_only(program):
    _, state, decide, _ = program
    decide("CONTINUE", "one", "next one", mission="M1")
    decide("CONTINUE", "two", "next two")

    log = json.loads(state.read_text(encoding="utf-8"))["decisions"]

    assert [d.get("mission", "") for d in log] == ["M1", ""]


@pytest.mark.parametrize("label", ["x" * 41, "two\nlines", "  "])
def test_a_bad_mission_label_is_refused(program, label):
    _, state, decide, _ = program
    before = state.read_text(encoding="utf-8")

    assert decide("CONTINUE", "e", "n", mission=label) != 0
    assert state.read_text(encoding="utf-8") == before


def test_the_status_at_session_start_shows_the_blocker_after_a_restart(
    program, tmp_path, monkeypatch, capsys
):
    # a fresh process that remembers nothing: it reads the files and reports
    contract, state, decide, _ = program
    decide("BLOCKED", "M2 waits for a decision", mission="M2")
    decide("CONTINUE", "M3 done", "start M4", mission="M3")
    mission_dir = tmp_path / "proj" / ".claude" / "mission"
    mission_dir.mkdir(parents=True)
    (mission_dir / "CONTRACT.md").write_text(contract.read_text(encoding="utf-8"), encoding="utf-8")
    (mission_dir / "state.json").write_text(state.read_text(encoding="utf-8"), encoding="utf-8")
    import session_start

    monkeypatch.setattr(session_start.Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.chdir(tmp_path / "proj")
    capsys.readouterr()

    session_start.print_mission_status()

    out = capsys.readouterr().out
    assert "blocked: M2" in out and "start M4" in out


def test_a_tampered_goal_is_still_refused_with_missions(program):
    contract, _, decide, check = program
    decide("CONTINUE", "e", "n", mission="M1")
    contract.write_text(
        CONTRACT.replace("Deliver the program.", "Deliver something else."), encoding="utf-8"
    )

    assert check()[0] == 1
    assert decide("CONTINUE", "e", "n", mission="M1") == 1
