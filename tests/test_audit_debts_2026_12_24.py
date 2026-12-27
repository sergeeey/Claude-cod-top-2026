"""Contracts for the audit debts D3, D4 and D9 (2026-12-24)."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HOOKS = ROOT / "hooks"
sys.path.insert(0, str(HOOKS))

import permission_policy  # noqa: E402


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


@pytest.mark.parametrize("target", ["$NOWHERE", "not/created/yet"])
def test_commit_after_cd_to_missing_dir_is_denied_not_crashed(tmp_path, target):
    data = {"tool_name": "Bash", "tool_input": {"command": f"cd {target} && git commit -m x"}}

    result = _run("pre_commit_guard.py", data, tmp_path)

    assert "not an existing directory" in result.stdout
    assert "crashed" not in result.stdout + result.stderr


def test_untyped_agent_is_not_counted(tmp_path):
    result = _run("subagent_verify.py", {"agent_id": "a", "last_assistant_message": ""}, tmp_path)

    assert result.stdout == ""
    assert not (tmp_path / ".claude" / "logs" / "subagent_verify.jsonl").exists()


@pytest.mark.parametrize("tool", ["PowerShell", "Monitor"])
@pytest.mark.parametrize(
    "command",
    [
        "git push --force origin main",
        "git reset --hard HEAD~3",
        "Remove-Item -Recurse -Force C:/data",
        "remove-item C:/data -force -recurse",
        "rm -r -fo C:/data",
        "ri C:/data -Recurse -Force",
        'pwsh -Command "Remove-Item C:/data -Recurse -Force"',
        "Get-Item x; rmdir C:/data -rec -for",
    ],
)
def test_other_shells_are_denied_like_bash(tool, command):
    assert permission_policy.decide(tool, {"command": command})[0] == "deny"


@pytest.mark.parametrize("tool", ["PowerShell", "Monitor"])
@pytest.mark.parametrize(
    "command",
    ["git status", "Get-Date -Format yyyy", "Remove-Item out.log -Force", "ls -Recurse"],
)
def test_other_shells_are_never_auto_allowed(tool, command):
    assert permission_policy.decide(tool, {"command": command}) == ("ask", "")


def test_shipped_settings_wire_the_policy_to_other_shells():
    settings = json.loads((HOOKS / "settings.json").read_text(encoding="utf-8"))

    wired = [
        hook["command"]
        for entry in settings["hooks"]["PreToolUse"]
        if entry["matcher"] == "PowerShell|Monitor"
        for hook in entry["hooks"]
    ]

    assert any("permission_policy.py" in command for command in wired)


@pytest.mark.parametrize(
    "command", ["cd ~/repo && git commit -m x", "cd ~ && cd repo && git commit -m x"]
)
def test_commit_after_home_or_chained_cd_resolves_the_repo(tmp_path, command):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.invalid",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "init",
        ],
        cwd=repo,
        check=True,
    )

    result = _run(
        "pre_commit_guard.py", {"tool_name": "Bash", "tool_input": {"command": command}}, tmp_path
    )

    assert "branch is not allowed" in result.stdout  # the real repo was inspected


@pytest.mark.parametrize("tool", ["PowerShell", "Monitor"])
def test_secret_read_through_another_shell_asks(tmp_path, tool):
    data = {"tool_name": tool, "tool_input": {"command": "cat .env"}}

    result = _run("permission_policy.py", data, tmp_path)

    assert '"ask"' in result.stdout


@pytest.mark.parametrize(
    "command",
    [
        "git push --f`orce origin main",
        "git reset --har`d",
        "git push --forc`e origin main",
        "git res`et --hard",
        "Remove-Item C:/data \u2013Recurse \u2014Force",
        "rm C:/data -r `\n -fo",
    ],
)
def test_powershell_spellings_do_not_get_past_the_denies(command):
    assert permission_policy.decide("PowerShell", {"command": command})[0] == "deny"


@pytest.mark.parametrize("command", ["Get-Content .env", "gc .env", "Select-String KEY .env"])
def test_powershell_secret_reads_ask(tmp_path, command):
    data = {"tool_name": "PowerShell", "tool_input": {"command": command}}

    result = _run("permission_policy.py", data, tmp_path)

    assert '"ask"' in result.stdout
