"""Stress and failure injection for scripts/goal_state.py. Every subprocess has a timeout."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "goal_state.py"
_spec = importlib.util.spec_from_file_location("goal_state", SCRIPT)
gs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gs)

CONTRACT = "# M\n\n## Goal\nShip it.\n\n## DoD\n1. A.\n2. B.\n\n## Constraints\nNo live.\n"


def _init(tmp_path, text=CONTRACT, encoding="utf-8"):
    c, s = tmp_path / "C.md", tmp_path / "S.json"
    c.write_text(text, encoding=encoding)
    return c, s, gs.main(["init", "--contract", str(c), "--state", str(s)])


def test_concurrent_decisions_are_all_recorded(tmp_path):
    c, s, rc = _init(tmp_path)
    assert rc == 0
    n = 12
    procs = [
        subprocess.Popen(
            [
                sys.executable,
                str(SCRIPT),
                "decide",
                "--contract",
                str(c),
                "--state",
                str(s),
                "--verdict",
                "CONTINUE",
                "--evidence",
                f"e{i}",
                "--next",
                "x",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        for i in range(n)
    ]
    results = [(p.communicate(timeout=120), p.returncode) for p in procs]
    assert all(code == 0 for _, code in results), [r[0][1][-300:] for r in results if r[1] != 0]
    state = json.loads(s.read_text(encoding="utf-8"))
    assert sorted(d["evidence"][0] for d in state["decisions"]) == sorted(f"e{i}" for i in range(n))


def test_truncated_state_file_is_a_clean_error_and_not_overwritten(tmp_path):
    c, s, rc = _init(tmp_path)
    s.write_text('{"protected": {', encoding="utf-8")
    p = subprocess.run(
        [sys.executable, str(SCRIPT), "check", "--contract", str(c), "--state", str(s)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert p.returncode == 2
    assert "Traceback" not in p.stderr
    p = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "decide",
            "--contract",
            str(c),
            "--state",
            str(s),
            "--verdict",
            "CONTINUE",
            "--evidence",
            "e",
            "--next",
            "x",
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert p.returncode == 2
    assert s.read_text(encoding="utf-8") == '{"protected": {'


def test_bom_contract_keeps_first_heading_protected(tmp_path):
    text = "## Goal\nShip it.\n\n## DoD\n1. A.\n\n## Constraints\nNo live.\n"
    c, s, rc = _init(tmp_path, text, encoding="utf-8-sig")
    assert rc == 0
    c.write_text(text.replace("Ship it.", "Do something else."), encoding="utf-8-sig")
    assert gs.main(["check", "--contract", str(c), "--state", str(s)]) == 1


def test_crlf_rewrite_is_not_drift(tmp_path):
    c, s, rc = _init(tmp_path)
    c.write_bytes(CONTRACT.replace("\n", "\r\n").encode("utf-8"))
    assert gs.main(["check", "--contract", str(c), "--state", str(s)]) == 0


def test_missing_decision_list_is_a_clean_error(tmp_path):
    c, s, rc = _init(tmp_path)
    s.write_text("{}", encoding="utf-8")
    assert gs.main(["check", "--contract", str(c), "--state", str(s)]) == 2


def test_overlapping_read_modify_write_does_not_lose_a_decision(tmp_path, monkeypatch):
    # Deterministic version of the race: every load is followed by a pause, so without a lock
    # all writers read the same log and the last write wins.
    c, s, rc = _init(tmp_path)
    assert rc == 0
    original = gs.load

    def slow_load(path):
        data = original(path)
        time.sleep(0.3)
        return data

    monkeypatch.setattr(gs, "load", slow_load)
    threads = [
        threading.Thread(target=gs.cmd_decide, args=(c, s, "CONTINUE", [f"t{i}"], [], "x", ""))
        for i in range(4)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    state = json.loads(s.read_text(encoding="utf-8"))
    assert len(state["decisions"]) == 4
