"""An upgrade replaces released hooks that answer "allow", and breaks nothing by doing so.

Found 2026-12-01: `install.sh` keeps files that differ, so after an upgrade the input guard, the
redactor and the scope guard of earlier releases still skipped the permission prompt.
Owner decision the same day: replace them, with a backup, when they are unchanged releases; keep
changed files and the old permission policy, with a warning.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import upgrade_granting_hooks as upgrade  # noqa: E402

GUARDS = ("hooks/input_guard.py", "hooks/agent_tool_scope_guard.py", "scripts/redact.py")
POLICY = "hooks/permission_policy.py"
# one per kind of installed library: before hooks/lib, the first one, later ones, the last release
RELEASES = ["v3.10.0", "1ee33b7", "a55cc18", "2fadd22", "34272be"]
_LOAD_ALL = """
import json, runpy, sys
from pathlib import Path
hooks = Path(sys.argv[1])
sys.path.insert(0, str(hooks))
broken = []
for path in sorted(hooks.glob("*.py")):
    try:
        runpy.run_path(str(path), run_name="installed")
    except BaseException as exc:
        broken.append([path.name, type(exc).__name__])
print("@@" + json.dumps(broken))
"""


def _git(*args: str) -> bytes:
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, check=True).stdout


def _seed(claude: Path, rev: str, crlf: bool = False) -> None:
    """The hooks, library and redactor of a release, as its installer left them."""
    names = _git("ls-tree", "-r", "--name-only", rev, "hooks", "scripts").decode().splitlines()
    # installers before 2026-11-01 did not copy hooks/lib at all
    copies_library = b'"$SCRIPT_DIR/hooks/lib"' in _git("show", f"{rev}:install.sh")
    wanted = [
        n
        for n in names
        if n.endswith(".py")
        and (
            n.startswith("hooks/")
            and n.count("/") == 1
            or (copies_library and n.startswith("hooks/lib/"))
        )
        or n == "scripts/redact.py"
    ]
    with tarfile.open(fileobj=io.BytesIO(_git("archive", rev, *wanted))) as archive:
        for member in archive.getmembers():
            if not member.isfile():
                continue
            content = archive.extractfile(member).read()
            if crlf:
                content = content.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
            target = claude / member.name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)


def _copy_new_files(claude: Path) -> None:
    """What the installer does next on an upgrade that keeps differing files."""
    for source in [*ROOT.glob("hooks/*.py"), *ROOT.glob("hooks/lib/*.py"), ROOT / GUARDS[2]]:
        target = claude / source.relative_to(ROOT)
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)


def _broken_hooks(claude: Path, home: Path) -> set[str]:
    done = subprocess.run(
        [sys.executable, "-B", "-c", _LOAD_ALL, str(claude / "hooks")],
        cwd=home,
        env={**os.environ, "HOME": str(home), "USERPROFILE": str(home)},
        input="{}",
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    marked = [line for line in done.stdout.splitlines() if "@@" in line]
    assert marked, done.stdout[-1000:] + done.stderr[-1000:]
    return {name for name, _ in json.loads(marked[-1].split("@@", 1)[1])}


def _snapshot(claude: Path) -> dict[str, bytes]:
    return {
        p.relative_to(claude).as_posix(): p.read_bytes() for p in claude.rglob("*") if p.is_file()
    }


def _granting_that_load(claude: Path, home: Path) -> set[str]:
    """The installed protective files that answer "allow" and can actually run."""
    broken = _broken_hooks(claude, home)
    found = set()
    for rel in (*GUARDS, POLICY):
        path = claude / rel
        if path.is_file() and upgrade.can_answer_allow(path.read_bytes(), policy=rel == POLICY):
            # the redactor imports nothing from the library, so it always runs
            if rel == GUARDS[2] or Path(rel).name not in broken:
                found.add(rel)
    return found


def _run(claude: Path, dry_run: bool = False) -> list[str]:
    return upgrade.Upgrade(ROOT, claude, dry_run).run()


def _same_as_release(claude: Path, rel: str) -> bool:
    return upgrade.digest((claude / rel).read_bytes()) == upgrade.digest((ROOT / rel).read_bytes())


@pytest.mark.parametrize("crlf", [False, True], ids=["lf", "crlf"])
@pytest.mark.parametrize("rev", RELEASES)
def test_released_granting_hooks_are_replaced_and_everything_still_loads(tmp_path, rev, crlf):
    claude = tmp_path / ".claude"
    _seed(claude, rev, crlf)
    granting = [r for r in GUARDS if (claude / r).exists()]
    granting = [r for r in granting if upgrade.can_answer_allow((claude / r).read_bytes())]
    assert granting, rev
    old = _snapshot(claude)
    loaded_before = {p.name for p in (claude / "hooks").glob("*.py")} - _broken_hooks(
        claude, tmp_path
    )

    lines = _run(claude)
    _copy_new_files(claude)

    for rel in granting:
        assert _same_as_release(claude, rel), (rel, lines)
        assert any(f"replaced {rel}" in line for line in lines), lines
        backups = list((claude / rel).parent.glob(f"{Path(rel).name}.backup.*"))
        assert [b.read_bytes() for b in backups] == [old[rel]]
    broken = _broken_hooks(claude, tmp_path)
    assert not broken & loaded_before, (broken & loaded_before, lines)
    assert not broken & {Path(r).name for r in GUARDS}, (broken, lines)
    if POLICY in old:
        granted = upgrade.can_answer_allow(old[POLICY], policy=True)
        warned = any(f"kept {POLICY}" in line for line in lines)
        if granted and Path(POLICY).name not in loaded_before:
            # it could not run, and the library arriving would have started it: replaced
            assert _same_as_release(claude, POLICY), lines
            assert any(f"replaced {POLICY}" in line for line in lines), lines
            backups = list((claude / POLICY).parent.glob("permission_policy.py.backup.*"))
            assert [b.read_bytes() for b in backups] == [old[POLICY]]
        else:
            assert (claude / POLICY).read_bytes() == old[POLICY]
            assert warned is granted, lines


def test_a_second_run_changes_nothing(tmp_path):
    claude = tmp_path / ".claude"
    _seed(claude, "34272be")
    _run(claude)
    after_first = _snapshot(claude)

    lines = _run(claude)

    assert _snapshot(claude) == after_first
    assert not any("replaced" in line for line in lines), lines


def test_a_dry_run_writes_nothing(tmp_path):
    claude = tmp_path / ".claude"
    _seed(claude, "34272be")
    old = _snapshot(claude)

    lines = _run(claude, dry_run=True)

    assert _snapshot(claude) == old
    assert sum("would replace hooks/" in line for line in lines) == 2, lines


def test_a_changed_hook_is_kept_and_nothing_it_uses_is_touched(tmp_path):
    claude = tmp_path / ".claude"
    _seed(claude, "34272be")
    for rel in GUARDS[1:]:
        shutil.copyfile(ROOT / rel, claude / rel)
    changed = claude / GUARDS[0]
    changed.write_bytes(changed.read_bytes() + b"# mine\n")
    old = _snapshot(claude)

    lines = _run(claude)

    assert _snapshot(claude) == old
    assert [line for line in lines if f"kept {GUARDS[0]}" in line and "changed" in line], lines


def test_a_changed_library_module_keeps_the_hooks_that_need_it(tmp_path):
    claude = tmp_path / ".claude"
    _seed(claude, "34272be")
    runtime = claude / "hooks" / "lib" / "runtime.py"
    runtime.write_bytes(runtime.read_bytes() + b"# mine\n")
    old = _snapshot(claude)

    lines = _run(claude)

    new = _snapshot(claude)
    # the redactor needs no library and is replaced; nothing else changes
    assert {name for name in old if new[name] != old[name]} == {"scripts/redact.py"}
    for rel in GUARDS[:2]:
        assert any(f"kept {rel}" in line and "runtime.py" in line for line in lines), lines


def test_a_changed_utils_that_would_stop_loading_keeps_the_hooks(tmp_path):
    claude = tmp_path / ".claude"
    _seed(claude, "1ee33b7")
    utils = claude / "hooks" / "utils.py"
    utils.write_bytes(utils.read_bytes() + b"# mine\n")
    old = _snapshot(claude)

    lines = _run(claude)

    new = _snapshot(claude)
    assert {n for n in old if new[n] != old[n]} <= {"scripts/redact.py"}, lines
    assert any("would stop loading" in line for line in lines), lines


def _link_dir(link: Path, target: Path) -> None:
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


@pytest.mark.parametrize("linked", ["hooks", "hooks/lib"])
def test_nothing_is_written_through_a_linked_folder(tmp_path, linked):
    elsewhere = tmp_path / "elsewhere" / ".claude"
    _seed(elsewhere, "34272be")
    claude = tmp_path / ".claude"
    _seed(claude, "34272be")
    shutil.rmtree(claude / linked)
    _link_dir(claude / linked, elsewhere / linked)
    old = _snapshot(elsewhere)

    lines = _run(claude)

    assert _snapshot(elsewhere) == old, lines
    for rel in GUARDS[:2]:
        assert any(f"kept {rel}" in line for line in lines), lines


def test_one_identity_whatever_the_line_endings():
    assert upgrade.digest(b"\xef\xbb\xbfa\r\nb\r\n") == upgrade.digest(b"a\nb\n")
    assert upgrade.digest(b"a\nb\n") != upgrade.digest(b"a\nc\n")


def test_no_shipped_file_is_taken_for_a_granting_one():
    shipped = [*ROOT.glob("hooks/*.py"), *ROOT.glob("scripts/*.py")]

    assert [p.name for p in shipped if upgrade.can_answer_allow(p.read_bytes())] == []
    assert not upgrade.can_answer_allow((ROOT / POLICY).read_bytes(), policy=True)


def _released_versions(*paths: str) -> list[tuple[str, str, bytes]]:
    """(commit, path, content) of every version in the history of HEAD."""
    log = _git(
        "log", "--raw", "--no-renames", "--no-abbrev", "--format=@%h", "HEAD", "--", *paths
    ).decode("utf-8", "replace")
    commit, found = "", {}
    for line in log.splitlines():
        if line.startswith("@"):
            commit = line[1:]
        elif line.startswith(":"):
            meta, _, path = line.partition("\t")
            sha = meta.split()[3]
            if path.endswith(".py") and path.count("/") == 1 and set(sha) != {"0"}:
                found[(sha, path)] = commit
    return [(c, path, _git("cat-file", "blob", sha)) for (sha, path), c in found.items()]


def test_the_policy_is_taken_for_granting_exactly_before_it_stopped_allowing():
    versions = _released_versions(POLICY)
    stopped = "d62f10a"

    assert versions
    for commit, _, content in versions:
        later = (
            subprocess.run(
                ["git", "-C", str(ROOT), "merge-base", "--is-ancestor", stopped, commit]
            ).returncode
            == 0
        )
        assert upgrade.can_answer_allow(content, policy=True) is not later, commit


def test_every_released_version_is_on_the_list():
    done = subprocess.run(
        [sys.executable, "-B", str(ROOT / "scripts" / "gen_released_hashes.py"), "--check"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
    )

    assert done.returncode == 0, done.stdout + done.stderr


def test_the_new_library_has_what_released_files_import_from_it():
    # A kept old hook stays installed next to the new library. The one known gap, send_webhook in
    # utils.py, is closed by replacing that utils.py together with the library.
    library = {p.stem: p.read_bytes() for p in (ROOT / "hooks" / "lib").glob("*.py")}

    gaps = {
        (path, name)
        for _, path, content in _released_versions("hooks", "scripts")
        for name in upgrade.unmet(content, library)
    }

    assert gaps <= {("hooks/utils.py", "lib.security.send_webhook")}, gaps


_GIT_BASH = Path(r"C:\Program Files\Git\usr\bin\bash.exe")
BASH = str(_GIT_BASH) if _GIT_BASH.exists() else shutil.which("bash")


@pytest.mark.skipif(BASH is None, reason="needs bash")
@pytest.mark.parametrize("dry_run", [True, False], ids=["dry-run", "closed-input"])
def test_the_shell_installer_replaces_them_even_though_it_keeps_other_files(tmp_path, dry_run):
    claude = tmp_path / ".claude"
    _seed(claude, "34272be")
    settings = claude / "settings.json"
    settings.write_text('{"permissions": {"allow": ["Read"]}}\n', encoding="utf-8")
    own = claude / "hooks" / "session_start.py"
    own.write_bytes(own.read_bytes() + b"# mine\n")
    old = _snapshot(claude)
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_HOOKS_PYTHON_FLAGS"}
    env.update(HOME=str(tmp_path), USERPROFILE=str(tmp_path), GIT_ALLOW_PROTOCOL="file")
    mode = ["--non-interactive", "--dry-run"] if dry_run else []

    done = subprocess.run(
        [BASH, "install.sh", "--profile=standard", *mode],
        cwd=ROOT,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=900,
    )

    output = done.stdout + done.stderr
    assert done.returncode == 0, output[-3000:]
    verb = "would replace" if dry_run else "replaced"
    for rel in GUARDS:
        assert f"{verb} {rel}" in output, output[-3000:]
        assert _same_as_release(claude, rel) is not dry_run, rel
    # the report is repeated in the summary, where it does not scroll away
    assert output.count(f"{verb} {GUARDS[0]}") == 2, output[-3000:]
    assert settings.read_bytes() == old["settings.json"]
    assert own.read_bytes() == old["hooks/session_start.py"]
    if dry_run:
        assert _snapshot(claude) == old


@pytest.mark.parametrize("rev", RELEASES)
def test_the_upgrade_starts_no_granting_hook_that_was_not_running(tmp_path, rev):
    # found 2026-12-01 on real old installs: the library arriving with an upgrade brought an old
    # permission policy to life, and it began to answer "allow"
    claude = tmp_path / ".claude"
    _seed(claude, rev)
    running_before = _granting_that_load(claude, tmp_path)

    lines = _run(claude)
    _copy_new_files(claude)

    running_after = _granting_that_load(claude, tmp_path)
    assert running_after <= running_before, (running_before, running_after, lines)
    assert running_after <= {POLICY}, lines


@pytest.mark.parametrize("rel", [GUARDS[0], POLICY])
def test_a_changed_granting_file_that_would_come_to_life_stops_the_upgrade(tmp_path, rel):
    claude = tmp_path / ".claude"
    _seed(claude, "a55cc18")
    changed = claude / rel
    changed.write_bytes(changed.read_bytes() + b"# mine\n")
    old = _snapshot(claude)

    with pytest.raises(upgrade.Stop) as stopped:
        _run(claude)

    assert _snapshot(claude) == old
    assert any(rel in line for line in stopped.value.lines), stopped.value.lines


def test_it_says_when_replacing_other_files_would_start_a_kept_one(tmp_path):
    # independent review 2026-12-01: an interactive run lets the owner replace a library file,
    # which can start a granting file that the check saw as not running
    claude = tmp_path / ".claude"
    _seed(claude, "a55cc18")
    policy = claude / POLICY
    policy.write_bytes(policy.read_bytes() + b"# mine\n")
    runtime = claude / "hooks" / "lib" / "runtime.py"
    runtime.parent.mkdir(parents=True, exist_ok=True)
    runtime.write_text("# mine, and without the names the old policy needs\n", encoding="utf-8")

    lines = _run(claude)

    kept = [line for line in lines if f"kept {POLICY}" in line]
    assert kept and "would start" in kept[0], lines


def test_a_failure_while_writing_restores_every_file(tmp_path, monkeypatch):
    # independent review 2026-12-01: a failed write left some files replaced while the installer
    # said that no hooks were installed
    claude = tmp_path / ".claude"
    _seed(claude, "34272be")

    def installed() -> dict[str, bytes]:
        return {n: c for n, c in _snapshot(claude).items() if ".backup." not in n}

    old = installed()
    real = upgrade.os.replace
    calls = []

    def failing(source, target):
        calls.append(target)
        if len(calls) == 3:
            raise OSError(28, "no space left on device")
        real(source, target)

    monkeypatch.setattr(upgrade.os, "replace", failing)

    with pytest.raises(OSError, match="no space left"):
        _run(claude)

    assert len(calls) >= 3
    assert installed() == old


def test_under_force_replace_nothing_is_reported_as_kept(tmp_path):
    claude = tmp_path / ".claude"
    _seed(claude, "v3.10.0")

    lines = upgrade.Upgrade(ROOT, claude, False, replaces_changed=True).run()

    assert not [line for line in lines if "SECURITY: kept" in line], lines
    assert any(POLICY in line and "this run replaces it" in line for line in lines), lines


def test_a_library_module_of_the_owners_own_blocks_nothing(tmp_path):
    claude = tmp_path / ".claude"
    _seed(claude, "34272be")
    (claude / "hooks" / "lib" / "mine.py").write_text("VALUE = 1\n", encoding="utf-8")
    (claude / "hooks" / "my_hook.py").write_text("from lib.mine import VALUE\n", encoding="utf-8")

    lines = _run(claude)

    for rel in GUARDS:
        assert _same_as_release(claude, rel), (rel, lines)


def test_a_dangling_link_in_the_library_does_not_crash_the_upgrade(tmp_path):
    claude = tmp_path / ".claude"
    _seed(claude, "34272be")
    runtime = claude / "hooks" / "lib" / "runtime.py"
    runtime.unlink()
    os.symlink(tmp_path / "nowhere" / "runtime.py", runtime)

    lines = _run(claude)

    assert runtime.is_symlink() and not runtime.exists()
    assert any(f"kept {GUARDS[0]}" in line for line in lines), lines


def test_an_old_utils_beside_the_new_library_is_replaced(tmp_path):
    # a run that was cut off after the library was written
    claude = tmp_path / ".claude"
    _seed(claude, "1ee33b7")
    for module in (ROOT / "hooks" / "lib").glob("*.py"):
        target = claude / "hooks" / "lib" / module.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(module, target)

    _run(claude)

    assert _same_as_release(claude, "hooks/utils.py")


def test_a_replacement_that_does_not_start_stops_the_run_with_nothing_changed(
    tmp_path, monkeypatch
):
    claude = tmp_path / ".claude"
    _seed(claude, "34272be")
    old = _snapshot(claude)
    monkeypatch.setattr(upgrade.Upgrade, "starts", lambda self, rel: False)
    monkeypatch.setattr(upgrade.Upgrade, "would_start", lambda self, *args, **kwargs: False)

    with pytest.raises(
        upgrade.Stop,
    ):
        _run(claude)

    new = {n: c for n, c in _snapshot(claude).items() if ".backup." not in n}
    assert new == old
