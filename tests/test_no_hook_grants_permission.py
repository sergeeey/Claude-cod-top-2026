"""Invariant: finding no threat is not a permission (owner decision 2026-11-27, B2).

A PreToolUse hook that answers `allow` skips the permission prompt and, in auto mode, the safety
classifier. No shipped hook may do that: it denies, asks, adds context, rewrites input without a
decision, or stays silent. An explicit allow rule belongs in the user's `permissions`.
"""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GRANTS = {"allow", "approve"}
SOURCES = sorted([*(ROOT / "hooks").rglob("*.py"), *(ROOT / "scripts").glob("*.py")])

SAMPLES = {
    "Bash": {"command": "ls"},
    "Read": {"file_path": "notes.txt"},
    "Grep": {"pattern": "x"},
    "Glob": {"pattern": "*.py"},
    "Edit": {"file_path": "notes.txt", "old_string": "a", "new_string": "b"},
    "Write": {"file_path": "notes.txt", "content": "x"},
    "MultiEdit": {"file_path": "notes.txt", "edits": []},
    "NotebookEdit": {"notebook_path": "n.ipynb", "new_source": "x"},
    "WebFetch": {"url": "https://example.invalid/", "prompt": "x"},
    "Agent": {"prompt": "x", "subagent_type": "explorer"},
    "Task": {"prompt": "x", "subagent_type": "explorer"},
    "Skill": {"skill": "x"},
    "mcp__probe__mark": {"note": "hello"},
    "mcp__obsidian__write_note": {"path": "a.md", "content": "hello"},
    "mcp__context7__query-docs": {"query": "hello"},
}


def _wired_calls():
    settings = json.loads((ROOT / "hooks" / "settings.json").read_text(encoding="utf-8"))
    for group in settings["hooks"]["PreToolUse"]:
        matcher = group.get("matcher", "")
        pattern = re.compile(matcher.replace("mcp__*", "mcp__.*") or ".*")
        for hook in group["hooks"]:
            scripts = re.findall(r"__CLAUDE_HOME__/(\S+\.py)", hook.get("command", ""))
            if not scripts:
                continue
            for tool in SAMPLES:
                if pattern.fullmatch(tool):
                    yield pytest.param(scripts, tool, id=f"{Path(scripts[-1]).stem}-{tool}")


CALLS = list(_wired_calls())


def test_the_wired_hooks_are_actually_exercised():
    names = {param.values[0][-1] for param in CALLS}
    assert {"hooks/input_guard.py", "hooks/agent_tool_scope_guard.py"} <= names
    assert "scripts/redact.py" in names
    wired = {script for param in CALLS for script in param.values[0]}
    assert [s for s in sorted(wired) if not (ROOT / s).is_file()] == []
    assert len(CALLS) >= 30


@pytest.mark.parametrize("scripts, tool", CALLS)
def test_a_harmless_call_is_never_granted(scripts, tool, tmp_path):
    payload = {
        "hook_event_name": "PreToolUse",
        "tool_name": tool,
        "tool_input": SAMPLES[tool],
        "session_id": "probe",
        "cwd": str(tmp_path),
    }
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_INVOKED_BY"}
    env.update(HOME=str(tmp_path), USERPROFILE=str(tmp_path), PYTHONIOENCODING="utf-8")
    result = subprocess.run(
        [sys.executable, *(str(ROOT / s) for s in scripts)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        cwd=tmp_path,
        timeout=60,
    )
    # a harmless call is not blocked either, and exit 2 is also what a missing script gives
    assert result.returncode == 0, result.stderr
    for line in result.stdout.splitlines():
        try:
            answer = json.loads(line)
        except ValueError:
            continue
        if isinstance(answer, dict):
            specific = answer.get("hookSpecificOutput") or {}
            assert specific.get("permissionDecision") not in GRANTS, line
            assert answer.get("decision") not in GRANTS, line


def _granting_literals(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = getattr(node.func, "id", getattr(node.func, "attr", ""))
            if name == "emit_permission_decision":
                values = [*node.args[:1], *(k.value for k in node.keywords if k.arg == "decision")]
                if any(isinstance(v, ast.Constant) and v.value in GRANTS for v in values):
                    yield node.lineno
        if isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values, strict=True):
                if (
                    isinstance(key, ast.Constant)
                    and key.value in ("permissionDecision", "behavior", "decision")
                    and isinstance(value, ast.Constant)
                    and value.value in GRANTS
                ):
                    yield node.lineno


def test_no_source_spells_out_a_grant():
    found = [
        f"{path.relative_to(ROOT).as_posix()}:{line}"
        for path in SOURCES
        for line in _granting_literals(ast.parse(path.read_text(encoding="utf-8")))
    ]
    assert found == []


def test_the_source_check_sees_a_grant():
    sample = 'emit_permission_decision(decision="allow")\nx = {"permissionDecision": "allow"}\n'

    assert list(_granting_literals(ast.parse(sample))) == [1, 2]
