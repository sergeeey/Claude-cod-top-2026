"""The plugin's hooks run on whatever Python the machine has, and block nothing without one.

Found 2026-12-01: hooks.json called a bare `python3`. Windows usually has none, so no plugin hook
ever ran there, and with onFailure "block" every Bash and Write call was refused. Now each
command goes through scripts/plugin_launch.sh, which picks a Python 3.11 or later.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_GIT_BASH = Path(r"C:\Program Files\Git\usr\bin\bash.exe")
SH = str(_GIT_BASH) if _GIT_BASH.exists() else shutil.which("sh")
SHELLS = [n for n in ("powershell", "pwsh") if sys.platform == "win32" and shutil.which(n)]
pytestmark = pytest.mark.skipif(SH is None, reason="needs a POSIX shell")
PROTECTIVE = ("permission_policy.py", "input_guard.py", "redact.py", "agent_tool_scope_guard.py")
ECHO_HOOK = (
    "import sys\n"
    "data = sys.stdin.read()\n"
    "print('ran ' + ' '.join(sys.argv[1:]) + ' ' + data)\n"
    "sys.exit(int(data or 0))\n"
)


def _plugin(tmp_path: Path) -> Path:
    plugin = tmp_path / "plug in"
    (plugin / "scripts").mkdir(parents=True)
    (plugin / "hooks").mkdir()
    for name in ("plugin_launch.sh", "plugin_launch.py"):
        shutil.copyfile(ROOT / "scripts" / name, plugin / "scripts" / name)
    for name in ("echo.py", "session_start.py"):
        (plugin / "hooks" / name).write_text(ECHO_HOOK, encoding="utf-8", newline="\n")
    return plugin


def _stub(folder: Path, name: str, body: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    script = folder / name
    script.write_text("#!/bin/sh\n" + body, encoding="utf-8", newline="\n")
    script.chmod(0o755)


def _posix(path: str | Path) -> str:
    text = Path(path).as_posix()
    if sys.platform == "win32" and text[1:3] == ":/":
        return f"/{text[0].lower()}{text[2:]}"
    return text


def _launch(
    plugin: Path,
    pythons: list[Path],
    stdin: str = "0",
    script: str = "hooks/echo.py",
    *args: str,
    tools: tuple[str, ...] = ("grep", "cat"),
) -> subprocess.CompletedProcess:
    """Run the launcher with only `pythons` (stub folders) and the shell's own tools on PATH.

    `tools` are the utilities left reachable on a non-Windows machine; on Windows the shell's own
    folders stay, unless `tools` is empty.
    """
    path = ":".join([*(_posix(p) for p in pythons), *(["/usr/bin", "/bin"] if tools else [])])
    if sys.platform != "win32":
        # keep the interpreters of the test machine out of reach, but keep the utilities named
        folder = plugin.parent / "tools"
        folder.mkdir(exist_ok=True)
        for tool in tools:
            if not (folder / tool).exists():
                os.symlink(shutil.which(tool), folder / tool)
        path = ":".join([*(_posix(p) for p in pythons), _posix(folder)])
    command = [
        SH,
        "-c",
        'PATH="$1"; export PATH; shift; . "$0"',
        (plugin / "scripts" / "plugin_launch.sh").as_posix(),
        path,
        script,
        *args,
    ]
    return subprocess.run(
        command, input=stdin, capture_output=True, text=True, encoding="utf-8", timeout=60
    )


def _real(folder: Path, name: str) -> Path:
    _stub(folder, name, f'exec "{_posix(sys.executable)}" "$@"\n')
    return folder


@pytest.mark.parametrize("name", ["python3", "python", "py", "python3.12"])
def test_any_of_the_usual_names_runs_the_hook_with_its_input(tmp_path, name):
    done = _launch(_plugin(tmp_path), [_real(tmp_path / "bin", name)], "0", "hooks/echo.py", "--a")

    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "ran --a 0"


@pytest.mark.parametrize("code", [1, 2, 7])
def test_the_hooks_own_exit_code_comes_through(tmp_path, code):
    done = _launch(_plugin(tmp_path), [_real(tmp_path / "bin", "python")], str(code))

    assert done.returncode == code, done.stderr
    assert done.stdout.count("ran") == 1, "the hook ran more than once"


def test_the_interpreter_placeholder_becomes_the_interpreter(tmp_path):
    done = _launch(
        _plugin(tmp_path), [_real(tmp_path / "bin", "python")], "0", "hooks/echo.py", "__python__"
    )

    assert Path(done.stdout.split()[1]).stem.lower().startswith("python"), done.stdout


def test_a_python_that_cannot_run_is_passed_over(tmp_path):
    # the Microsoft Store alias, a version-manager shim with nothing behind it
    _stub(tmp_path / "WindowsApps", "python3", "exit 49\n")
    real = _real(tmp_path / "bin", "python")

    done = _launch(_plugin(tmp_path), [tmp_path / "WindowsApps", real])

    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "ran  0"


def test_a_python_that_is_too_old_is_passed_over(tmp_path):
    _stub(tmp_path / "old", "python3", 'case "$1" in -c) exit 0 ;; esac\nexit 90\n')

    done = _launch(_plugin(tmp_path), [tmp_path / "old", _real(tmp_path / "bin", "python")])

    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "ran  0"


@pytest.mark.parametrize("code", [134, 137, 139])
def test_a_killed_hook_is_not_rerun_even_if_the_interpreter_then_fails(tmp_path, code):
    # out of memory kills the hook and the probe that follows: another interpreter would get an
    # empty stdin and pass the call
    _stub(tmp_path / "dying", "python3", f'case "$1" in -c) exit 1 ;; esac\nexit {code}\n')

    done = _launch(_plugin(tmp_path), [tmp_path / "dying", _real(tmp_path / "bin", "python")])

    assert done.returncode == code, done.stderr
    assert done.stdout == ""


@pytest.mark.parametrize("body", [None, "exit 49\n", 'case "$1" in -c) exit 0 ;; esac\nexit 90\n'])
def test_without_a_usable_python_nothing_is_blocked_and_it_says_so(tmp_path, body):
    folder = tmp_path / "bin"
    folder.mkdir()
    if body:
        _stub(folder, "python3", body)

    done = _launch(_plugin(tmp_path), [folder])

    assert done.returncode == 0, done.stderr
    assert done.stdout == ""
    assert "did not run" in done.stderr


def test_the_session_is_told_when_no_hook_can_run(tmp_path):
    (tmp_path / "bin").mkdir()

    done = _launch(_plugin(tmp_path), [tmp_path / "bin"], script="hooks/session_start.py")

    assert done.returncode == 0, done.stderr
    assert "do not run" in json.loads(done.stdout)["systemMessage"]


def _call(tool: str, **extra) -> str:
    return json.dumps({"tool_name": tool, "tool_input": {"command": "x"}, **extra})


# what a protective hook says about a call when no Python can check it: "ask", or nothing
DEGRADED = [
    ("hooks/permission_policy.py", _call("Bash"), True),
    ("hooks/permission_policy.py", _call("Read"), False),
    ("hooks/permission_policy.py", _call("Grep"), False),
    ("hooks/permission_policy.py", _call("Glob"), False),
    ("hooks/permission_policy.py", _call("Read", file_path="/home/u/.env"), True),
    ("hooks/permission_policy.py", _call("Grep", path="/home/u/.ssh"), True),
    ("hooks/permission_policy.py", _call("Read", file_path="/repo/src/app.py"), False),
    ("hooks/permission_policy.py", _call("Read", file_path="/home/u/.netrc"), True),
    ("hooks/permission_policy.py", _call("Read", file_path="/home/u/.kube/config"), True),
    ("hooks/permission_policy.py", _call("Read", file_path="/home/u/.ssh/id_ecdsa"), True),
    # Windows paths: the JSON text holds a doubled backslash
    ("hooks/permission_policy.py", _call("Read", file_path="C:\\Users\\u\\.kube\\config"), True),
    (
        "hooks/permission_policy.py",
        _call("Read", file_path="C:\\Users\\u\\.docker\\config.json"),
        True,
    ),
    (
        "hooks/permission_policy.py",
        _call("Read", file_path="C:\\Users\\u\\.config\\gh\\hosts.yml"),
        True,
    ),
    # a second tool_name inside the call must not make a Bash call look like a read
    (
        "hooks/permission_policy.py",
        '{"tool_name":"Bash","tool_input":{"command":"x","tool_name":"Read"}}',
        True,
    ),
    ("hooks/permission_policy.py", "", True),  # a call it cannot read
    (
        "hooks/permission_policy.py",
        json.dumps({"tool_name": "Bash", "tool_input": {"command": '"tool_name": "Read"'}}),
        True,
    ),
    ("hooks/input_guard.py", _call("mcp__x__y"), True),
    ("scripts/redact.py", _call("mcp__x__y"), True),
    ("hooks/agent_tool_scope_guard.py", _call("Bash", agent_type="reviewer"), True),
    ("hooks/agent_tool_scope_guard.py", _call("Write", agent_type="reviewer"), True),
    ("hooks/agent_tool_scope_guard.py", _call("Write"), False),
    (
        "hooks/agent_tool_scope_guard.py",
        json.dumps({"tool_name": "Bash", "tool_input": {"command": 'grep "agent_type"'}}),
        False,
    ),
    ("hooks/syntax_guard.py", _call("Write"), False),
]


@pytest.mark.parametrize(("script", "payload", "asks"), DEGRADED)
def test_without_python_a_protective_hook_asks_and_never_allows(tmp_path, script, payload, asks):
    (tmp_path / "bin").mkdir()

    done = _launch(_plugin(tmp_path), [tmp_path / "bin"], payload, script)

    assert done.returncode == 0, done.stderr
    assert "did not run" in done.stderr
    assert '"allow"' not in done.stdout
    if not asks:
        assert done.stdout == ""
        return
    output = json.loads(done.stdout)["hookSpecificOutput"]
    assert (output["hookEventName"], output["permissionDecision"]) == ("PreToolUse", "ask")
    assert "did not check this call" in output["permissionDecisionReason"]


def test_the_secret_names_without_python_cover_the_policys_own_list():
    # the launcher cannot import the policy, so it carries a copy: it must not fall behind
    sys.path.insert(0, str(ROOT / "hooks"))
    from permission_policy import SENSITIVE_PATH_PATTERNS

    launcher = (ROOT / "scripts" / "plugin_launch.sh").read_text(encoding="utf-8")
    line = next(ln for ln in launcher.splitlines() if "grep -Eiq" in ln and "\\.env" in ln)
    for name in SENSITIVE_PATH_PATTERNS:
        # a name with a slash is written with `[/\\]+` so a Windows path (a doubled backslash in
        # the JSON text) matches too
        expected = name.replace(".", "\\.").replace("/", "[/\\\\]+")
        assert expected in line, f"{name!r} is missing from the launcher's list"


@pytest.mark.parametrize(
    "script", ["hooks/permission_policy.py", "hooks/agent_tool_scope_guard.py"]
)
def test_without_python_and_without_grep_the_hook_asks_instead_of_passing(tmp_path, script):
    (tmp_path / "bin").mkdir()

    done = _launch(
        _plugin(tmp_path), [tmp_path / "bin"], _call("Write", agent_type="x"), script, tools=()
    )

    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["hookSpecificOutput"]["permissionDecision"] == "ask"


def test_an_old_interpreter_can_read_the_python_half():
    source = (ROOT / "scripts" / "plugin_launch.py").read_text(encoding="utf-8")

    assert "from __future__" not in source and 'f"' not in source and ":=" not in source


def _commands() -> list[dict]:
    manifest = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    return [h for groups in manifest["hooks"].values() for g in groups for h in g.get("hooks", [])]


def test_no_plugin_command_names_an_interpreter():
    commands = [h["command"] for h in _commands()]
    python_hooks = [c for c in commands if ".py" in c]

    assert python_hooks
    for command in python_hooks:
        assert command.startswith('sh "${CLAUDE_PLUGIN_ROOT}/scripts/plugin_launch.sh" '), command
        if "hooks/session_start.py" not in command:
            assert command.endswith("; exit $LASTEXITCODE"), command
        assert "python3" not in command, command


def test_every_script_a_plugin_command_names_exists():
    for hook in _commands():
        for word in hook["command"].replace('"', " ").replace(";", " ").split():
            if word.endswith((".py", ".sh")):
                path = word.replace("${CLAUDE_PLUGIN_ROOT}/", "")
                assert (ROOT / path).is_file(), hook["command"]


@pytest.mark.skipif(not SHELLS, reason="needs Windows PowerShell")
@pytest.mark.parametrize("shell", SHELLS)
def test_powershell_without_a_posix_shell_blocks_nothing(tmp_path, shell):
    # Claude Code uses PowerShell on Windows without Git Bash; there a failing command may block
    command = next(h["command"] for h in _commands() if "permission_policy.py" in h["command"])
    command = command.replace("${CLAUDE_PLUGIN_ROOT}", ROOT.as_posix())
    path = os.pathsep.join(
        p for p in os.environ["PATH"].split(os.pathsep) if not (Path(p) / "sh.exe").exists()
    )

    done = subprocess.run(
        [shell, "-NoProfile", "-Command", command],
        env={**os.environ, "PATH": path},
        input="{}",
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )

    assert done.returncode == 0, done.stderr[-800:]


@pytest.mark.skipif(not SHELLS, reason="needs Windows PowerShell")
@pytest.mark.parametrize("shell", SHELLS)
def test_powershell_without_a_posix_shell_says_that_nothing_is_protected(tmp_path, shell):
    # a SessionStart hook cannot block, so its failure is shown to the user and costs nothing
    command = next(h["command"] for h in _commands() if "session_start.py" in h["command"])
    command = command.replace("${CLAUDE_PLUGIN_ROOT}", ROOT.as_posix())
    path = os.pathsep.join(
        p for p in os.environ["PATH"].split(os.pathsep) if not (Path(p) / "sh.exe").exists()
    )

    done = subprocess.run(
        [shell, "-NoProfile", "-Command", command],
        env={**os.environ, "PATH": path},
        input="{}",
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )

    assert done.returncode != 0
    assert "sh" in done.stderr, done.stderr[-800:]  # the error names the missing command
