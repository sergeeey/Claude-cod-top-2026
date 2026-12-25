"""Contract of SubagentStop hooks, on event shapes copied from real sessions (text replaced)."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parents[1] / "hooks"
sys.path.insert(0, str(HOOKS))

from lib.subagent_report import final_report  # noqa: E402

REPORT = "Review of the change. " * 5 + "\nVERDICT: NEEDS_WORK"
NOTE = "The report was delivered through SubagentHandback; nothing else to add here."


def _prompt(text="review this", meta=None):
    # Real coordinator messages and hook feedback carry isMeta: true.
    entry = {"type": "user", "message": {"content": text}}
    return {**entry, "isMeta": True} if meta else entry


def _handback(message):
    block = {"type": "tool_use", "name": "SubagentHandback", "input": {"message": message}}
    return {"type": "assistant", "message": {"content": [block]}}


def _result():
    return {"type": "user", "message": {"content": [{"type": "tool_result", "content": "ok"}]}}


def _text(text):
    return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}


def _event(tmp_path, entries, last, **extra):
    path = tmp_path / "agent-abc.jsonl"
    path.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
    return {
        "hook_event_name": "SubagentStop",
        "agent_transcript_path": str(path),
        "last_assistant_message": last,
        **extra,
    }


DONE = [_prompt(), _handback(REPORT), _result()]

# name: (transcript, last_assistant_message, report the hooks must see)
SHAPES = {
    "plain_text": ([_prompt(), _text(REPORT)], REPORT, REPORT),
    "handback_field_filled_2_1_358": (DONE, REPORT, REPORT),
    "handback_field_empty_2_1_350": (DONE, "", REPORT),
    "text_after_handback": ([*DONE, _text(NOTE)], NOTE, NOTE),
    "no_report": ([_prompt()], "", ""),
    "hook_feedback_after_handback": (
        [*DONE, _prompt("feedback", meta=True), _text(NOTE)],
        NOTE,
        NOTE,
    ),
    "resumed_without_new_report": ([*DONE, _prompt("again", meta=True)], "", ""),
    "stopped_at_turn_limit_then_resumed": (
        [_prompt(), _text("working"), _prompt("deliver", meta=True), _handback(REPORT), _result()],
        "",
        REPORT,
    ),
}


@pytest.mark.parametrize("name", SHAPES)
def test_final_report(tmp_path, name):
    entries, last, expected = SHAPES[name]
    assert final_report(_event(tmp_path, entries, last)) == expected


@pytest.mark.parametrize("args", ["text", None, {"message": 5}])
def test_malformed_handback_input(tmp_path, args):
    block = {"type": "tool_use", "name": "SubagentHandback", "input": args}
    entry = {"type": "assistant", "message": {"content": [block]}}
    assert final_report(_event(tmp_path, [_prompt(), entry], "")) == ""


def test_missing_transcript(tmp_path):
    data = {"agent_transcript_path": str(tmp_path / "none.jsonl"), "last_assistant_message": ""}
    assert final_report(data) == ""


def _run(hook, data, tmp_path):
    env = dict(os.environ, HOME=str(tmp_path), USERPROFILE=str(tmp_path))
    env.pop("CLAUDE_INVOKED_BY", None)
    return subprocess.run(
        [sys.executable, str(HOOKS / hook)],
        input=json.dumps(data),
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=tmp_path,
        env=env,
        timeout=60,
    )


def _project(tmp_path):
    memory = tmp_path / ".claude" / "memory"
    memory.mkdir(parents=True)
    (memory / "activeContext.md").write_text("x", encoding="utf-8")
    return memory


def _records(path):
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]


@pytest.mark.parametrize("name", SHAPES)
def test_hooks_end_to_end(tmp_path, name):
    entries, last, expected = SHAPES[name]
    memory = _project(tmp_path)
    data = _event(tmp_path, entries, last, agent_type="reviewer", agent_id="abc", session_id="s")

    _run("verdict_logger.py", data, tmp_path)
    _run("subagent_verify.py", data, tmp_path)

    verdicts = memory / "verdict_log.jsonl"
    [verify] = _records(tmp_path / ".claude" / "logs" / "subagent_verify.jsonl")
    if "VERDICT" in expected:
        assert [r["verdict"] for r in _records(verdicts)] == ["NEEDS_WORK"]
    else:
        assert not verdicts.exists()
    assert ("empty response" in verify["issues"]) == (not expected)


def test_one_report_counts_once_in_iteration_guard(tmp_path):
    _project(tmp_path)
    ids = {"agent_type": "reviewer", "agent_id": "abc", "session_id": "s"}
    state = tmp_path / ".claude" / "state" / "eo_loop.json"

    _run("iteration_guard.py", _event(tmp_path, DONE, "", **ids), tmp_path)
    later = [*DONE, _prompt("feedback", meta=True), _text(NOTE)]
    _run("iteration_guard.py", _event(tmp_path, later, NOTE, **ids), tmp_path)

    resumed = [*later, _prompt("again", meta=True)]
    _run("iteration_guard.py", _event(tmp_path, resumed, "", **ids), tmp_path)

    assert json.loads(state.read_text(encoding="utf-8"))["s"]["count"] == 1


@pytest.mark.parametrize(
    "report", ["Findings above.\nVerdict: BLOCK", "Verdict: BLOCK\n\nSKEPTIC-VERDICT: WEAKENED"]
)
def test_sec_auditor_verdict_keeps_its_own_name(tmp_path, report):
    memory = _project(tmp_path)
    data = {"agent_type": "sec-auditor", "last_assistant_message": report, "session_id": "s"}

    _run("verdict_logger.py", data, tmp_path)

    records = _records(memory / "verdict_log.jsonl")
    assert [(r["agent"], r["verdict"]) for r in records] == [("sec-auditor", "BLOCK")]
