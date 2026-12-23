"""The installers refuse what they were not clearly asked for, before they write anything.

Found by the acceptance runs and sweeps of 2026-11-27..29:
- an interactive run whose input was closed answered every conflict with "replace";
- an answer that was not offered, or "m" where merging is not offered, changed the user's file;
- a mistyped profile installed "standard", and install.ps1 ignored unknown arguments;
- an empty or root --target installed into the root of the file system;
- a space in the path, or a Python older than 3.11, left hooks that cannot start. With
  onFailure: "block" such a hook blocks every call it is wired to.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_GIT_BASH = Path(r"C:\Program Files\Git\usr\bin\bash.exe")
BASH = str(_GIT_BASH) if _GIT_BASH.exists() else shutil.which("bash")
WINDOWS = sys.platform == "win32"
SHELLS = [name for name in ("powershell", "pwsh") if WINDOWS and shutil.which(name)]
needs_bash = pytest.mark.skipif(BASH is None, reason="needs bash")
needs_powershell = pytest.mark.skipif(not SHELLS, reason="needs Windows PowerShell")


def _function(name: str) -> str:
    text = (ROOT / "install.sh").read_text(encoding="utf-8")
    start = text.index(f"\n{name}() {{") + 1
    return text[start : text.index("\n}\n", start) + 3]


def _run(tmp_path: Path, script: str, stdin: str = "") -> subprocess.CompletedProcess:
    path = tmp_path / "probe.sh"
    path.write_text(script, encoding="utf-8", newline="\n")
    return subprocess.run(
        [BASH, path.name], cwd=tmp_path, input=stdin.encode(), capture_output=True, timeout=60
    )


def _env(home: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_HOOKS_PYTHON_FLAGS"}
    env.update(HOME=str(home), USERPROFILE=str(home), GIT_ALLOW_PROTOCOL="file")
    return env


def _bash(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [BASH, str(ROOT / "install.sh"), "--non-interactive", "--dry-run", *args],
        cwd=cwd,
        env=_env(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )


def _powershell(shell: str, home: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            shell,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(ROOT / "install.ps1"),
            *args,
        ],
        cwd=home,
        env=_env(home),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )


# --- answers at a conflict prompt ---

_CONFLICT = 'set -e\nNON_INTERACTIVE=false\nBOLD=""\nNC=""\nwarn() { echo "$*" >&2; }\n'


def _conflict(tmp_path: Path, stdin: str) -> subprocess.CompletedProcess:
    (tmp_path / "existing.md").write_text("mine", encoding="utf-8")
    script = (
        _CONFLICT
        + "FORCE_REPLACE=false\n"
        + _function("ask")
        + _function("handle_conflict")
        + "handle_conflict existing.md false\n"
    )
    return _run(tmp_path, script, stdin=stdin)


@needs_bash
@pytest.mark.parametrize(
    ("stdin", "expected"),
    [
        ("", "skip"),
        ("r", "replace"),
        ("s", "skip"),
        ("\n", "replace"),
        ("r\n", "replace"),
        ("x\n", "skip"),
        ("m\n", "skip"),
    ],
    ids=["closed", "r-no-newline", "s-no-newline", "enter", "r", "unknown", "merge-not-offered"],
)
def test_only_a_clear_answer_replaces_an_existing_file(tmp_path, stdin, expected):
    result = _conflict(tmp_path, stdin)

    assert result.returncode == 0, result.stderr
    assert result.stdout.decode().strip() == expected
    assert (b"input is closed" in result.stderr) is (stdin == "")
    assert (b"not offered" in result.stderr) is (stdin == "m\n")


@needs_bash
def test_closed_input_at_another_prompt_takes_its_default_and_goes_on(tmp_path):
    script = _CONFLICT + _function("ask") + 'choice=$(ask "Profile" "1")\necho "got=$choice"\n'

    result = _run(tmp_path, script)

    assert result.returncode == 0, result.stderr
    assert result.stdout.decode().strip() == "got=1"


# --- profile and target ---


@needs_bash
@pytest.mark.parametrize("profile", ["Minimal", "standart", "4", ""])
def test_a_mistyped_or_empty_profile_installs_nothing(tmp_path, profile):
    done = _bash(tmp_path, f"--profile={profile}")

    assert done.returncode != 0, done.stdout[-1500:]
    assert "Nothing was installed" in done.stderr
    assert "would install" not in done.stderr
    assert not (tmp_path / ".claude").exists()


# Git Bash spells a drive root /c; elsewhere that is an ordinary folder
_ROOTS = ["", "/", "..", "../..", "/..", "cfg/../.."]
_ROOTS += ["C:/", "C:", "/c", "/c/", "/c/.", "C:/."] if WINDOWS else ["/.", "//"]


@needs_bash
@pytest.mark.parametrize("target", _ROOTS)
def test_an_empty_or_root_target_installs_nothing(tmp_path, target):
    done = _bash(tmp_path, f"--target={target}", "--profile=minimal")

    assert done.returncode == 2, done.stdout[-1500:] + done.stderr[-1500:]
    assert "would install" not in done.stderr


@needs_bash
@pytest.mark.parametrize("target", ["cfg", "./cfg", "cfg/", "cfg/."])
def test_a_relative_target_is_made_absolute(tmp_path, target):
    done = _bash(tmp_path, f"--target={target}", "--profile=minimal")

    assert done.returncode == 0, done.stderr[-1500:]
    planned = [line for line in done.stderr.splitlines() if "would install" in line]
    assert planned
    for line in planned:
        path = line.split("): " if "templated" in line else "install: ", 1)[1]
        assert path.startswith("/") or path[1:3] == ":/", line
        assert path.split("/rules/")[0].split("/CLAUDE.md")[0].endswith("/cfg"), line


# --- hooks that could not start ---


@needs_bash
@pytest.mark.parametrize(("name", "refused"), [("with space", True), ("plain", False)])
def test_a_spaced_install_path_is_refused_before_anything_is_written(tmp_path, name, refused):
    home = tmp_path / name
    home.mkdir()

    done = _bash(home, f"--target={(home / '.claude').as_posix()}", "--profile=standard")

    assert (done.returncode != 0) is refused, done.stderr[-1500:]
    assert ("contains a space" in done.stderr) is refused
    assert not (home / ".claude").exists()


def _old_python(folder: Path) -> Path:
    """A `python` and `python3` that report a version the hooks cannot run on."""
    folder.mkdir(parents=True)
    for name in ("python", "python3"):
        script = folder / name
        script.write_text(
            '#!/bin/sh\n[ "$1" = --version ] && { echo "Python 3.10.0"; exit 0; }\nexit 3\n',
            encoding="utf-8",
            newline="\n",
        )
        script.chmod(0o755)
        (folder / f"{name}.cmd").write_text("@echo off\nexit /b 3\n", encoding="utf-8")
    return folder


def _broken_python(folder: Path) -> Path:
    """A `python`, `python3` and `py` that are found but cannot run (a Store stub)."""
    folder.mkdir(parents=True)
    for name in ("python", "python3", "py"):
        script = folder / name
        script.write_text("#!/bin/sh\nexit 49\n", encoding="utf-8", newline="\n")
        script.chmod(0o755)
        (folder / f"{name}.cmd").write_text("@echo off\nexit /b 49\n", encoding="utf-8")
    return folder


RUNNERS = (["bash"] if BASH else []) + SHELLS


@pytest.mark.skipif(not RUNNERS, reason="needs bash or PowerShell")
@pytest.mark.parametrize("runner", RUNNERS)
def test_an_older_python_is_refused_before_anything_is_written(tmp_path, runner, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    stub = _old_python(tmp_path / "stub")
    monkeypatch.setenv("PATH", str(stub) + os.pathsep + os.environ["PATH"])

    if runner == "bash":
        done = _bash(home, "--profile=standard")
    else:
        done = _powershell(runner, home, "-InstallProfile", "standard")

    assert done.returncode != 0, done.stdout[-2000:]
    assert "3.11" in done.stdout + done.stderr
    assert not (home / ".claude").exists()


@pytest.mark.skipif(not RUNNERS, reason="needs bash or PowerShell")
@pytest.mark.parametrize("runner", RUNNERS)
def test_hooks_are_not_installed_without_a_python_that_runs(tmp_path, runner, monkeypatch):
    # With onFailure: "block", hooks wired to a missing interpreter block every Bash and Read.
    home = tmp_path / "home"
    home.mkdir()
    stub = _broken_python(tmp_path / "stub")
    monkeypatch.setenv("PATH", str(stub) + os.pathsep + os.environ["PATH"])

    if runner == "bash":
        done = _bash(home, "--profile=standard")
    else:
        done = _powershell(runner, home, "-InstallProfile", "standard")

    assert done.returncode != 0, done.stdout[-2000:]
    assert "Python" in done.stdout + done.stderr
    assert "Nothing was" in done.stdout + done.stderr
    assert not (home / ".claude").exists()


@needs_bash
def test_a_newer_python_is_preferred_to_an_old_python3(tmp_path):
    old = _old_python(tmp_path / "stub")
    (old / "python").unlink()
    functions = _function("python_too_old") + _function("find_python")
    real = Path(sys.executable).parent.as_posix()
    script = (
        f'PATH="$(cygpath -u "{old.as_posix()}" 2>/dev/null || echo "{old.as_posix()}")'
        f':$(cygpath -u "{real}" 2>/dev/null || echo "{real}"):/usr/bin:/bin"\n'
        f'PYTHON_CMD=""\nOSTYPE=linux\n{functions}find_python\necho "$PYTHON_CMD"\n'
    )

    done = _run(tmp_path, script)

    assert done.returncode == 0, done.stderr
    assert done.stdout.decode().strip() == "python"


@needs_powershell
@pytest.mark.parametrize("shell", SHELLS)
def test_powershell_refuses_a_spaced_install_path_before_the_backup(tmp_path, shell):
    home = tmp_path / "with space"
    claude = home / ".claude"
    claude.mkdir(parents=True)

    done = _powershell(shell, home, "-InstallProfile", "standard")

    assert done.returncode != 0, done.stdout[-1500:]
    assert "contains a space" in done.stdout
    assert list(claude.iterdir()) == []
    # no backup folder either (PowerShell itself creates AppData in an empty profile)
    assert [p.name for p in home.glob(".claude*")] == [".claude"]


@needs_powershell
@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize(
    "args",
    [
        ("-InstallProfle", "minimal"),
        ("--profile=minimal",),
        ("--dry-run",),
        ("-InstallProfile", "minimal", "-WhatIf"),
        ("-InstallProfile", "minimal", "-DryRun"),
    ],
)
def test_powershell_refuses_an_argument_it_does_not_know(tmp_path, shell, args):
    home = tmp_path / "home"
    home.mkdir()

    done = _powershell(shell, home, *args)

    assert done.returncode != 0, done.stdout[-1500:]
    assert not (home / ".claude").exists()
