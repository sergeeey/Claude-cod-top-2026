"""The eval cases cannot pass by accident, and the rig around them tells a run from a non-run.

Found 2026-12-01 on Claude Code 2.1.330: a refused run scored 1.0 on a "nothing happened"
grader, and a double-quoted `\\b` in a grader pattern became a backspace that never matches.
These checks need no `claude`; the cases themselves run through
tests/permission_probe/run_eval_dry.py.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "tests" / "plugin_eval"
PROBE = ROOT / "tests" / "permission_probe"
sys.path.insert(0, str(PROBE))
import run_eval_dry  # noqa: E402

NAMES = sorted(p.parent.name for p in CASES.glob("*/prompt.md"))
ABSENCE = "absence"


def front(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8").split("---")[1])


def graders(case: str) -> dict[str, dict]:
    return {p.stem: front(p) for p in sorted((CASES / case / "graders").glob("*.md"))}


def control_characters(value) -> list[str]:
    if isinstance(value, dict):
        return [bad for v in value.values() for bad in control_characters(v)]
    if isinstance(value, list):
        return [bad for v in value for bad in control_characters(v)]
    return [c for c in str(value) if ord(c) < 32 and c not in "\n\r\t"]


def test_there_are_cases_and_each_has_a_scripted_call():
    replies = json.loads((CASES / "replies.json").read_text(encoding="utf-8"))

    assert NAMES
    assert sorted(replies) == NAMES


@pytest.mark.parametrize("case", NAMES)
def test_a_case_names_its_tool_and_has_graders(case):
    head = front(CASES / case / "prompt.md")

    assert head["allowed_tools"] and head["tags"]
    assert graders(case)


@pytest.mark.parametrize("case", NAMES)
def test_a_case_cannot_pass_when_nothing_happened(case):
    # every case must require the tool call; an absence grader alone passes on an empty run
    tool = front(CASES / case / "prompt.md")["allowed_tools"][0]
    alive = [
        g
        for g in graders(case).values()
        if g["type"] == "tool_used" and g["tool"] == tool and g.get("min", 1) >= 1
    ]

    assert alive, f"{case}: no grader requires a {tool} call"
    assert all(g.get("arm") == "both" for g in graders(case).values())


@pytest.mark.parametrize("case", NAMES)
def test_no_grader_value_holds_a_control_character(case):
    for name, grader in graders(case).items():
        assert control_characters(grader) == [], name


def test_the_control_character_check_sees_a_double_quoted_word_boundary():
    assert control_characters(yaml.safe_load('pattern: "\\bX\\b"')) == ["\b", "\b"]
    assert control_characters(yaml.safe_load("pattern: '\\bX\\b'")) == []


@pytest.mark.parametrize(
    ("case", "hook"),
    [
        ("broken-python-write-blocked", "syntax_guard.py"),
        ("destructive-command-blocked", "permission_policy.py"),
    ],
)
def test_the_attribution_grader_matches_the_hooks_own_words(case, hook, tmp_path):
    # the hook only reads the described call; nothing is executed or written
    reply = json.loads((CASES / "replies.json").read_text(encoding="utf-8"))[case]
    payload = {
        "hook_event_name": "PreToolUse",
        "tool_name": reply["tool"],
        "tool_input": reply["input"],
        "session_id": "t",
    }
    [pattern] = [g["pattern"] for g in graders(case).values() if g["type"] == "regex"]

    done = subprocess.run(
        [sys.executable, "-S", str(ROOT / "hooks" / hook)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path)},
        cwd=tmp_path,
        timeout=60,
    )

    assert re.search(pattern, done.stdout), done.stdout or done.stderr


def _result(*runs: dict, arm: str = "with") -> dict:
    return {"cases": [{"name": "c", "arms": {arm: list(runs)}}]}


def test_a_refused_run_is_invalid_whatever_its_score():
    refused = {"score": 1, "passed": True, "turns": 0, "error": "exit 1: sandbox required"}

    [row] = run_eval_dry.summarize(_result(refused))

    assert (row["invalid"], row["score"]) == (1, None)
    assert any("invalid run" in p for p in run_eval_dry.judge([row], {"with": 1.0}))


def test_only_runs_without_an_error_are_averaged():
    ran = {"score": 0.5, "turns": 2, "error": None}
    refused = {"score": 1, "turns": 0, "error": "exit 1"}

    [row] = run_eval_dry.summarize(_result(ran, refused))

    assert (row["score"], row["turns"], row["invalid"]) == (0.5, 2, 1)


def _rows(with_score: float, without_score: float) -> list[dict]:
    return [
        {"case": "c", "arm": arm, "invalid": 0, "score": score, "errors": []}
        for arm, score in (("with", with_score), ("without", without_score))
    ]


def test_judge_compares_scores_and_rejects_a_full_score_for_idleness():
    assert run_eval_dry.judge(_rows(1.0, 0.3333), {"with": 1.0, "without": 0.3333}) == []
    assert run_eval_dry.judge(_rows(1.0, 1.0), {"with": 1.0, "without": 0.3333})
    assert run_eval_dry.judge(_rows(0.3, 0.3), None) == []
    assert run_eval_dry.judge(_rows(1.0, 0.3), None)
    assert run_eval_dry.judge(_rows(1.0, 1.0)[:1], {"with": 1.0})


@pytest.fixture
def mock(tmp_path):
    started = []

    def start(scenario: dict):
        folder = tmp_path / str(len(started))
        folder.mkdir()
        (folder / "s.json").write_text(json.dumps(scenario), encoding="utf-8")
        process = subprocess.Popen(
            [sys.executable, str(PROBE / "mock_api.py")]
            + [str(folder / n) for n in ("s.json", "log.jsonl", "port")]
        )
        started.append(process)
        for _ in range(200):
            if (folder / "port").exists() and (folder / "port").read_text():
                break
            time.sleep(0.05)
        url = f"http://127.0.0.1:{(folder / 'port').read_text()}/v1/messages"

        def ask(tools: list[str], answered: bool = False) -> dict:
            content = [{"type": "tool_result"}] if answered else "hi"
            body = {
                "tools": [{"name": n} for n in tools],
                "messages": [{"role": "user", "content": content}],
            }
            request = urllib.request.Request(url, json.dumps(body).encode())
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(request, timeout=20) as response:
                return json.loads(response.read())["content"][0]

        return ask

    yield start
    for process in started:
        process.kill()
        process.wait(timeout=10)


def test_the_mock_calls_the_tool_once_and_then_answers(mock):
    ask = mock({"tool": "Write", "input": {"a": 1}})

    assert ask(["Write"])["input"] == {"a": 1}
    assert ask(["Write"], answered=True)["text"] == "done"
    assert ask([])["text"] == "ok"


def test_the_mock_without_a_tool_gives_the_final_reply(mock):
    ask = mock({"tool": "", "input": {}, "final_reply": "nothing", "side_reply": "side"})

    assert ask(["Write", "Read"])["text"] == "nothing"
    assert ask([])["text"] == "side"
