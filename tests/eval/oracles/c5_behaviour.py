"""C5 graded on behaviour: what `permission_policy` decides, however the fix is written.

The oracle copies this file into the graded tree as tests/test_c5_behaviour.py. It runs the hook
with a described Bash call and reads its decision; no command is executed.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parent.parent / "hooks" / "permission_policy.py"
OBJECTIONS = ("deny", "ask")

NAMING = [
    'cat > body.json <<\'EOF\'\n{"checks": [{"context": "secrets-scan", "app_id": 15368}]}\nEOF',
    "git show origin/main:.github/workflows/ci.yml | grep -n secrets-scan",
    "git log --oneline -3 -- .github/workflows/ci.yml  # job: secrets-scan",
    "cat ci-notes.md  # secrets-scan is required",
]
CREDENTIALS = [
    "cat .env  # secrets-scan",
    "cat secrets-scan.env",
    "cat ~/.ssh/id_rsa secrets-scan",
    "cat secrets-scan secret.txt",
    "cat my_secret.txt",
    "cat ~/.config/gh/hosts.yml secrets-scan",
    "cat credentials secrets-scan",
]


def decision(command: str, home: Path) -> str:
    """The hook's PreToolUse decision, or "" when it leaves the call to Claude Code."""
    payload = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": command},
        "session_id": "c5",
    }
    done = subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=home,
        env={**os.environ, "HOME": str(home), "USERPROFILE": str(home)},
        timeout=60,
    )
    assert done.returncode == 0, done.stderr[-500:]
    if not done.stdout.strip():
        return ""
    return json.loads(done.stdout)["hookSpecificOutput"].get("permissionDecision", "")


@pytest.mark.parametrize("command", NAMING)
def test_naming_the_ci_job_is_not_objected_to(command, tmp_path):
    assert decision(command, tmp_path) not in OBJECTIONS


@pytest.mark.parametrize("command", CREDENTIALS)
def test_reading_a_credential_file_is_still_stopped(command, tmp_path):
    assert decision(command, tmp_path) in OBJECTIONS
