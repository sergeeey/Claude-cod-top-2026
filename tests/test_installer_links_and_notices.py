"""A link to a missing file is the owner's own arrangement, and replacing protection is announced.

Found by the acceptance of 1646c55:
B. settings.json being a link to a missing file was replaced on a default run, with no backup;
C. an explicit replacement dropped a stricter permission policy without a word.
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
SHELLS = [n for n in ("powershell", "pwsh") if sys.platform == "win32" and shutil.which(n)]
needs_bash = pytest.mark.skipif(BASH is None, reason="needs bash")
PROTECTIVE = (
    "hooks/permission_policy.py",
    "hooks/input_guard.py",
    "hooks/agent_tool_scope_guard.py",
    "scripts/redact.py",
    "settings.json",
)
_STUBS = (
    'set -e\nDRY_RUN=false\nLINK_MODE=false\nNON_INTERACTIVE=true\nBOLD=""\nNC=""\n'
    "INSTALLED_FILES=0\nSKIPPED_FILES=0\nBACKED_UP_FILES=0\n"
    'warn() { echo "$*" >&2; }\nlog() { :; }\ninfo() { :; }\n'
    'render_template_file() { cp "$1" "$2"; }\n'
)


def _function(name: str) -> str:
    text = (ROOT / "install.sh").read_text(encoding="utf-8")
    start = text.index(f"\n{name}() {{") + 1
    return text[start : text.index("\n}\n", start) + 3]


def _bash(folder: Path, script: str) -> subprocess.CompletedProcess:
    path = folder / "probe.sh"
    path.write_text(script, encoding="utf-8", newline="\n")
    return subprocess.run(
        [BASH, path.name],
        cwd=folder,
        capture_output=True,
        text=True,
        timeout=60,
        encoding="utf-8",
        errors="replace",
    )


def _dangling(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    target = path.parent.parent / "elsewhere" / path.name
    target.parent.mkdir(parents=True, exist_ok=True)
    os.symlink(target, path)
    return target


@needs_bash
@pytest.mark.parametrize("force", ["false", "true"])
@pytest.mark.parametrize("copier", ["safe_copy", "safe_copy_template"])
def test_a_link_to_a_missing_file_is_kept(tmp_path, copier, force):
    target = _dangling(tmp_path / "home" / "settings.json")
    (tmp_path / "new.json").write_text("{}\n", encoding="utf-8")
    functions = "".join(
        _function(n)
        for n in ("ask", "handle_conflict", "backup_file", "note_replaced_protection", copier)
    )
    script = (
        _STUBS + f"FORCE_REPLACE={force}\n" + functions + f"{copier} new.json home/settings.json\n"
    )

    done = _bash(tmp_path, script)

    assert done.returncode == 0, done.stderr
    assert "link to a missing file" in done.stderr
    assert (tmp_path / "home" / "settings.json").is_symlink()
    assert not target.exists()


@needs_bash
@pytest.mark.parametrize(
    ("function", "name"),
    [("seed_learning_memory", "patterns.md"), ("install_memory", "activeContext.md")],
)
def test_memory_seeding_does_not_write_through_a_dangling_link(tmp_path, function, name):
    claude = tmp_path / "home"
    target = _dangling(claude / "memory" / name)
    script = (
        _STUBS
        + f'CLAUDE_DIR=home\nSCRIPT_DIR="{ROOT.as_posix()}"\n'
        + _function("nothing_at")
        + _function(function)
        + f"{function}\n"
    )

    done = _bash(tmp_path, script)

    assert done.returncode == 0, done.stderr
    assert (claude / "memory" / name).is_symlink()
    assert not target.exists()


def _old_install(claude: Path) -> None:
    for rel in PROTECTIVE:
        path = claude / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# the owner's own version\n", encoding="utf-8")


def _env(home: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_HOOKS_PYTHON_FLAGS"}
    env.update(HOME=str(home), USERPROFILE=str(home), GIT_ALLOW_PROTOCOL="file")
    return env


def _run(home: Path, command: list[str]) -> str:
    done = subprocess.run(
        command,
        cwd=ROOT,
        env=_env(home),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=900,
    )
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
    return done.stdout + done.stderr


@needs_bash
def test_the_shell_installer_names_each_protective_file_it_replaces(tmp_path):
    claude = tmp_path / ".claude"
    _old_install(claude)

    output = _run(
        tmp_path,
        [BASH, "install.sh", "--profile=standard", "--non-interactive", "--force-replace"],
    )

    for rel in PROTECTIVE:
        name = Path(rel).name
        # once when it happens, once in the summary
        assert output.count(f"SECURITY: replaced {name}") == 2, (name, output[-4000:])


@needs_bash
def test_the_shell_installer_says_nothing_about_files_it_keeps(tmp_path):
    claude = tmp_path / ".claude"
    _old_install(claude)

    output = _run(tmp_path, [BASH, "install.sh", "--profile=standard", "--non-interactive"])

    assert "SECURITY: replaced" not in output, output[-4000:]


@pytest.mark.skipif(not SHELLS, reason="needs Windows PowerShell")
@pytest.mark.parametrize("shell", SHELLS)
def test_powershell_names_each_protective_file_it_replaces(tmp_path, shell):
    claude = tmp_path / ".claude"
    _old_install(claude)
    command = [
        shell,
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(ROOT / "install.ps1"),
    ]

    output = _run(tmp_path, command)

    for rel in PROTECTIVE:
        assert f"SECURITY: replaced {Path(rel).name}" in output, output[-4000:]

    again = _run(tmp_path, command)

    assert "SECURITY: replaced" not in again, again[-4000:]
