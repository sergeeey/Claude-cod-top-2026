"""After an install, every script that settings.json wires exists and can be imported.

Found 2026-12-01: install.ps1 never copied hooks/lib, so every hook that imports it crashed.
With onFailure: "block" those crashes block each Bash, Read, Grep, Glob and MCP call. Also,
`-Target hooks` wired scripts/redact.py without installing it.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_GIT_BASH = Path(r"C:\Program Files\Git\usr\bin\bash.exe")
BASH = str(_GIT_BASH) if _GIT_BASH.exists() else shutil.which("bash")
SHELLS = [n for n in ("powershell", "pwsh") if sys.platform == "win32" and shutil.which(n)]
_IMPORT = (
    "import runpy, sys; sys.path.insert(0, sys.argv[2]); "
    "runpy.run_path(sys.argv[1], run_name='installed')"
)


def _install(home: Path, command: list[str]) -> None:
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_HOOKS_PYTHON_FLAGS"}
    env.update(HOME=str(home), USERPROFILE=str(home), GIT_ALLOW_PROTOCOL="file")
    done = subprocess.run(
        command,
        cwd=ROOT,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=900,
    )
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]


def _wired_scripts(claude: Path) -> set[Path]:
    settings = json.loads((claude / "settings.json").read_text(encoding="utf-8-sig"))
    commands = [
        hook["command"]
        for groups in settings["hooks"].values()
        for group in groups
        for hook in group.get("hooks", [])
    ]
    commands.append(settings.get("statusLine", {}).get("command", ""))
    return {
        Path(part) for command in commands for part in shlex.split(command) if part.endswith(".py")
    }


def _assert_wired_scripts_load(home: Path) -> None:
    claude = home / ".claude"
    scripts = _wired_scripts(claude)
    assert len(scripts) > 20, scripts
    missing = sorted(str(s) for s in scripts if not s.is_file())
    assert not missing, missing
    env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home)}
    env.pop("PYTHONPATH", None)
    broken = {}
    for script in sorted(scripts):
        done = subprocess.run(
            [sys.executable, "-B", "-c", _IMPORT, str(script), str(script.parent)],
            cwd=home,
            env=env,
            input="{}",
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        if done.returncode != 0:
            broken[script.name] = (done.stderr.strip().splitlines() or ["?"])[-1]
    assert not broken, broken


@pytest.mark.skipif(not SHELLS, reason="needs Windows PowerShell")
@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize(
    "args",
    [("-InstallProfile", "standard"), ("-Target", "hooks")],
    ids=["standard", "target-hooks"],
)
def test_powershell_installs_what_it_wires(tmp_path, shell, args):
    home = tmp_path / "home"
    home.mkdir()

    _install(
        home,
        [
            shell,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(ROOT / "install.ps1"),
            *args,
        ],
    )

    _assert_wired_scripts_load(home)


@pytest.mark.skipif(BASH is None, reason="needs bash")
def test_the_shell_installer_installs_what_it_wires(tmp_path):
    home = tmp_path / "home"
    home.mkdir()

    _install(home, [BASH, "install.sh", "--non-interactive", "--profile=standard"])

    _assert_wired_scripts_load(home)


def test_template_does_not_choose_plugins_for_the_user():
    """A new user picks plugins; the shipped template enables none and adds no marketplace."""
    template = json.loads((ROOT / "hooks" / "settings.json").read_text(encoding="utf-8"))
    assert "enabledPlugins" not in template
    assert "extraKnownMarketplaces" not in template
