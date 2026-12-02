"""A protective hook that times out or crashes blocks the call instead of letting it through.

Found by the sweep of 2026-11-29: a long command kept permission_policy.py and input_guard.py
past their timeout, and Claude Code runs a call whose hook timed out. `onFailure: "block"`
(Claude Code 2.1.295 or later) makes such a failure block; observed on 2.1.330 against the mock
API: a timed-out hook let the call run without it and blocked it with it, and a hook that
answered nothing behaved the same either way.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PROTECTIVE = ("permission_policy.py", "input_guard.py", "redact.py", "agent_tool_scope_guard.py")


def _entries(manifest: str, script: str) -> list[tuple[str, dict]]:
    data = json.loads((ROOT / "hooks" / manifest).read_text(encoding="utf-8"))
    return [
        (event, hook)
        for event, groups in data["hooks"].items()
        for group in groups
        for hook in group.get("hooks", [])
        if script in hook.get("command", "")
    ]


@pytest.mark.parametrize("manifest", ["settings.json", "hooks.json"])
@pytest.mark.parametrize("script", PROTECTIVE)
def test_every_wiring_of_a_protective_hook_blocks_on_failure(manifest, script):
    # In the plugin form this is safe since 2026-12-01: scripts/plugin_launch.sh exits 0 where
    # no usable Python exists (tests/test_plugin_launcher.py), so only a hook that ran can block.
    entries = _entries(manifest, script)

    assert entries, f"{script} is not wired in {manifest}"
    for event, hook in entries:
        assert event == "PreToolUse", f"{script} wired on {event}: check what block does there"
        assert hook.get("onFailure") == "block", (manifest, script, hook)


def _scope_guard(payload: dict, home: Path) -> subprocess.CompletedProcess:
    env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home)}
    env.pop("CLAUDE_CONFIG_DIR", None)
    return subprocess.run(
        [sys.executable, str(ROOT / "hooks" / "agent_tool_scope_guard.py")],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env=env,
        cwd=home,
        timeout=60,
    )


# a command that is not text makes the analysis of a Bash call fail
CRASHING_CALL = {"tool_name": "Bash", "tool_input": {"command": 7}}


def test_a_scope_guard_that_crashes_denies(tmp_path):
    done = _scope_guard({"agent_type": "reader", **CRASHING_CALL}, tmp_path)

    assert done.returncode == 0, done.stderr
    assert '"deny"' in done.stdout and "failing closed" in done.stdout, done.stdout


@pytest.mark.parametrize(
    "payload",
    [
        {"agent_type": "no-such-agent", "tool_name": "Write", "tool_input": {}},
        CRASHING_CALL,
    ],
    ids=["unknown-agent", "main-session"],
)
def test_the_scope_guard_still_says_nothing_where_it_has_nothing_to_say(tmp_path, payload):
    done = _scope_guard(payload, tmp_path)

    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == ""
