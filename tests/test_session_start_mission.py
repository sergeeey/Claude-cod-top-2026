"""session_start restores an unfinished mission (RC 1.0, DoD-2). All data is synthetic."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import session_start

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("goal_state", ROOT / "scripts" / "goal_state.py")
gs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gs)

CONTRACT = "# M\n\n## Goal\nShip it.\n\n## DoD\n1. A.\n\n## Constraints\nNo live.\n"


def _mission(root: Path, decide: bool = True) -> Path:
    d = root / ".claude" / "mission"
    d.mkdir(parents=True)
    contract = d / "CONTRACT.md"
    contract.write_text(CONTRACT, encoding="utf-8")
    state = d / "state.json"
    assert gs.main(["init", "--contract", str(contract), "--state", str(state)]) == 0
    if decide:
        assert (
            gs.main(
                [
                    "decide",
                    "--contract",
                    str(contract),
                    "--state",
                    str(state),
                    "--verdict",
                    "CONTINUE",
                    "--evidence",
                    "gates ok",
                    "--next",
                    "run rehearsal",
                ]
            )
            == 0
        )
    return contract


def test_no_contract_prints_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(session_start.Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.chdir(tmp_path)
    session_start.print_mission_status()
    assert capsys.readouterr().out == ""


def test_unfinished_mission_reports_last_decision_and_next(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(session_start.Path, "home", classmethod(lambda cls: tmp_path))
    _mission(tmp_path / "proj")
    sub = tmp_path / "proj" / "src"
    sub.mkdir()
    monkeypatch.chdir(sub)
    capsys.readouterr()
    session_start.print_mission_status()
    out = capsys.readouterr().out
    assert "ACTIVE MISSION" in out and "CONTINUE" in out and "run rehearsal" in out


def test_changed_goal_is_reported_as_drift(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(session_start.Path, "home", classmethod(lambda cls: tmp_path))
    contract = _mission(tmp_path / "proj")
    contract.write_text(CONTRACT.replace("Ship it.", "Do less."), encoding="utf-8")
    monkeypatch.chdir(tmp_path / "proj")
    capsys.readouterr()
    session_start.print_mission_status()
    assert "GOAL DRIFT" in capsys.readouterr().out


def test_corrupt_state_does_not_break_session_start(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(session_start.Path, "home", classmethod(lambda cls: tmp_path))
    contract = _mission(tmp_path / "proj")
    contract.with_name("state.json").write_text("{broken", encoding="utf-8")
    monkeypatch.chdir(tmp_path / "proj")
    capsys.readouterr()
    session_start.print_mission_status()
    assert "invalid state" in capsys.readouterr().out


def test_search_stops_at_home(tmp_path, monkeypatch, capsys):
    _mission(tmp_path)
    home = tmp_path / "home"
    (home / "proj").mkdir(parents=True)
    monkeypatch.setattr(session_start.Path, "home", classmethod(lambda cls: home))
    monkeypatch.chdir(home / "proj")
    capsys.readouterr()
    session_start.print_mission_status()
    assert capsys.readouterr().out == ""


def test_hook_process_prints_the_mission_after_restart(tmp_path):
    home = tmp_path / "home"
    proj = home / "proj"
    proj.mkdir(parents=True)
    _mission(proj)
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_INVOKED_BY"}
    env.update(HOME=str(home), USERPROFILE=str(home))
    p = subprocess.run(
        [sys.executable, str(ROOT / "hooks" / "session_start.py")],
        input=json.dumps({"hook_event_name": "SessionStart", "source": "compact"}),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(proj),
        env=env,
        timeout=60,
    )
    assert p.returncode == 0, p.stderr[-500:]
    assert "ACTIVE MISSION" in p.stdout and "run rehearsal" in p.stdout
