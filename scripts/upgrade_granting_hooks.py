#!/usr/bin/env python3
"""Replace installed hooks of an earlier release that answer "allow" on their own.

    python scripts/upgrade_granting_hooks.py <release tree> <claude dir> [--dry-run]
                                             [--replaces-changed]

Run by install.sh before it copies hooks: an upgrade keeps files that differ, so hooks of an
earlier release that skip the permission prompt stayed installed (found 2026-12-01).

What it changes, with a backup of each file (owner decision 2026-12-01):

- input_guard.py, agent_tool_scope_guard.py and redact.py, only when the installed file is a
  version this project released (scripts/released_hooks.json) and it can answer "allow";
- for the two that import hooks/lib: every released, unchanged library module, and utils.py when
  the installed one would no longer load beside the new library.

Everything else stays: a file changed on this machine, a linked file, a running
permission_policy.py (its replacement without settings.json drops prompts) and settings.json. Each
kept file that can answer "allow" is reported with a line starting "SECURITY:". A hook whose
replacement could not start is not replaced.

An upgrade never starts a hook that answers "allow" and could not run before (earlier installers
left out hooks/lib, which an upgrade brings). Such a file is replaced if it is an unchanged
release, permission_policy.py included: it protected nothing, so nothing is lost. If it was
changed or linked, or cannot be replaced, the run stops before writing anything (exit code 3),
unless --replaces-changed says the installer is about to replace every differing file.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

REPLACEABLE = ("hooks/input_guard.py", "hooks/agent_tool_scope_guard.py", "scripts/redact.py")
POLICY = "hooks/permission_policy.py"
UTILS = "hooks/utils.py"
RELEASED = "scripts/released_hooks.json"
_DECISION_KEYS = {"permissionDecision", "behavior"}
_IMPORT_CHECK = (
    "import runpy, sys; sys.path.insert(0, sys.argv[2]); "
    "runpy.run_path(sys.argv[1], run_name='installed')"
)


def digest(content: bytes) -> str:
    """One identity for a file whatever its line endings or byte order mark."""
    text = content.removeprefix(b"\xef\xbb\xbf").replace(b"\r\n", b"\n")
    return hashlib.sha256(text).hexdigest()


def _parse(content: bytes) -> ast.Module | None:
    try:
        return ast.parse(content.decode("utf-8-sig", "replace"))
    except (SyntaxError, ValueError):
        return None


def can_answer_allow(content: bytes, policy: bool = False) -> bool:
    """True if the code writes an "allow" answer. For permission_policy.py (`policy=True`) also
    if main() emits a computed decision unconditionally, which is how it answered "allow" before
    2026-09-02; in other hooks that shape is ordinary JSON output."""
    tree = _parse(content)
    if tree is None:
        return False
    for node in ast.walk(tree):
        values: list[ast.expr] = []
        if isinstance(node, ast.Call):
            name = getattr(node.func, "id", getattr(node.func, "attr", ""))
            if name == "emit_permission_decision":
                values = [k.value for k in node.keywords if k.arg == "decision"]
                values = values or node.args[:1]
        elif isinstance(node, ast.Dict):
            values = [
                value
                for key, value in zip(node.keys, node.values, strict=True)
                if isinstance(key, ast.Constant) and key.value in _DECISION_KEYS
            ]
        if any(isinstance(v, ast.Constant) and v.value == "allow" for v in values):
            return True
    for function in tree.body if policy else ():
        if isinstance(function, ast.FunctionDef) and function.name == "main":
            for statement in function.body:
                if isinstance(statement, ast.Expr) and _emits_computed(statement.value):
                    return True
    return False


def _emits_computed(call: ast.expr) -> bool:
    if not isinstance(call, ast.Call):
        return False
    name = getattr(call.func, "id", "")
    if name == "emit_permission_decision":
        values = [k.value for k in call.keywords if k.arg == "decision"] or call.args[:1]
        return any(not isinstance(v, ast.Constant) for v in values)
    return name == "print" and any("json.dumps" in ast.unparse(a) for a in call.args)


def exported(content: bytes) -> set[str]:
    tree = _parse(content)
    names: set[str] = set()
    for node in ast.walk(tree) if tree else ():
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names |= {t.id for t in node.targets if isinstance(t, ast.Name)}
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names |= {(a.asname or a.name).split(".")[0] for a in node.names}
    return names


def library_imports(content: bytes, inside_lib: bool = False) -> set[tuple[str, str]]:
    """(module of hooks/lib, name) pairs the file imports; the name is "" for the module."""
    tree = _parse(content)
    wanted: set[tuple[str, str]] = set()
    for node in ast.walk(tree) if tree else ():
        if isinstance(node, ast.ImportFrom):
            parts = (node.module or "").split(".")
            if node.level == 0 and parts[0] == "lib":
                if len(parts) > 1:
                    wanted |= {(parts[1], a.name) for a in node.names}
                else:
                    wanted |= {(a.name, "") for a in node.names}
            elif node.level == 1 and inside_lib:
                if node.module:
                    wanted |= {(parts[0], a.name) for a in node.names}
                else:
                    wanted |= {(a.name, "") for a in node.names}
        elif isinstance(node, ast.Import):
            wanted |= {(a.name.split(".")[1], "") for a in node.names if a.name.startswith("lib.")}
    return wanted


def unmet(content: bytes, library: dict[str, bytes]) -> set[str]:
    """What the file imports from hooks/lib that `library` (module name -> content) lacks."""
    missing = set()
    for module, name in library_imports(content):
        if module not in library:
            missing.add(f"lib.{module}")
        elif name and name != "*" and name not in exported(library[module]):
            missing.add(f"lib.{module}.{name}")
    return missing


class Stop(Exception):
    """The upgrade must not go on; `lines` say why."""

    def __init__(self, lines: list[str]) -> None:
        super().__init__("; ".join(lines))
        self.lines = lines


def _starts(root: Path, rel: str) -> bool:
    """True if the file under `root` can be imported with the library beside it."""
    path = root / rel
    with tempfile.TemporaryDirectory() as home:
        done = subprocess.run(
            [sys.executable, "-B", "-c", _IMPORT_CHECK, str(path), str(path.parent)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            env={**os.environ, "HOME": home, "USERPROFILE": home},
            cwd=home,
            timeout=120,
        )
    return done.returncode == 0


class Upgrade:
    def __init__(
        self, source: Path, claude: Path, dry_run: bool, replaces_changed: bool = False
    ) -> None:
        self.source, self.claude, self.dry_run = source, claude, dry_run
        self.replaces_changed = replaces_changed
        data = json.loads((source / RELEASED).read_text(encoding="utf-8"))
        self.released = {path: set(hashes) for path, hashes in data["released"].items()}
        self.lines: list[str] = []
        self.latent: set[str] = set()  # kept files that replacing the library would start
        self.backups: list[tuple[Path, Path | None]] = []
        self.stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S_%f")

    # --- reading ---

    def installed(self, rel: str) -> bytes | None:
        path = self.claude / rel
        return path.read_bytes() if path.is_file() else None

    def new(self, rel: str) -> bytes:
        return (self.source / rel).read_bytes()

    def is_linked(self, rel: str) -> bool:
        """The file, or a folder on the way to it, is a link: writing would reach elsewhere."""
        direct = os.path.join(os.path.realpath(self.claude), *rel.split("/"))
        actual = os.path.realpath(self.claude / rel)
        return os.path.normcase(actual) != os.path.normcase(direct)

    def state(self, rel: str) -> str:
        """absent, current, released, changed or linked."""
        content = self.installed(rel)
        if content is None:
            return "linked" if os.path.islink(self.claude / rel) else "absent"
        if digest(content) == digest(self.new(rel)):
            return "current"
        if self.is_linked(rel):
            return "linked"
        return "released" if digest(content) in self.released.get(rel, set()) else "changed"

    def library_closure(self, rel: str) -> set[str]:
        """Modules of the release's hooks/lib that the new `rel` needs, directly or not."""
        queue = [module for module, _ in library_imports(self.new(rel))]
        needed: set[str] = set()
        while queue:
            module = queue.pop()
            path = self.source / "hooks" / "lib" / f"{module}.py"
            if module in needed or not path.is_file():
                continue
            needed.add(module)
            queue += [m for m, _ in library_imports(path.read_bytes(), inside_lib=True)]
        if needed and (self.source / "hooks" / "lib" / "__init__.py").is_file():
            needed.add("__init__")
        return needed

    # --- planning ---

    def plan_library(self, hooks: list[str]) -> tuple[list[str], list[str]]:
        """(files to write so `hooks` can start, reasons why they cannot be written)."""
        needed = set().union(*(self.library_closure(rel) for rel in hooks)) if hooks else set()
        if not needed:
            return [], []
        writes, blockers = [], []
        installed = self.claude / "hooks" / "lib"
        # modules of the owner's own stay where they are, before and after
        before = {p.stem: p.read_bytes() for p in installed.glob("*.py") if p.is_file()}
        after = dict(before)
        for path in sorted((self.source / "hooks" / "lib").glob("*.py")):
            rel = f"hooks/lib/{path.name}"
            state = self.state(rel)
            if state in ("absent", "released"):
                writes.append(rel)
                after[path.stem] = path.read_bytes()
            elif state == "current":
                after[path.stem] = path.read_bytes()
            else:
                after[path.stem] = self.installed(rel) or b""
                if path.stem in needed:
                    blockers.append(f"{rel} was changed or linked on this machine")
        for path in sorted(self.claude.glob("hooks/*.py")):
            rel = f"hooks/{path.name}"
            if rel in hooks or not path.is_file():
                continue
            content = path.read_bytes()
            # a released utils.py that the new library cannot serve is replaced whether or not
            # it loads today (a run cut off earlier leaves it already broken)
            if rel == UTILS and unmet(content, after) and self.state(rel) == "released":
                writes.append(rel)
                continue
            broken = unmet(content, after) - unmet(content, before)
            if broken:
                blockers.append(f"{rel} would stop loading ({', '.join(sorted(broken))})")
        return writes, blockers

    # --- writing ---

    def write(self, rel: str) -> None:
        target = self.claude / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        backup = None
        if target.is_file():
            backup = target.with_name(f"{target.name}.backup.{self.stamp}")
            shutil.copy2(target, backup)
        self.backups.append((target, backup))
        temp = target.with_name(f".{target.name}.{self.stamp}.new")
        temp.write_bytes(self.new(rel))
        try:
            try:
                os.replace(temp, target)
            except PermissionError:
                target.chmod(0o644)  # a read-only destination on Windows; the backup keeps it
                os.replace(temp, target)
        finally:
            temp.unlink(missing_ok=True)

    def restore(self) -> None:
        for target, backup in reversed(self.backups):
            if backup is None:
                target.unlink(missing_ok=True)
            else:
                shutil.copy2(backup, target)

    def starts(self, rel: str) -> bool:
        return _starts(self.claude, rel)

    def would_start(self, rel: str, writes: list[str], every_library: bool = False) -> bool:
        """Whether `rel` runs once this step has written `writes` and the installer has added
        the files that are missing; differing files stay as they are, unless `every_library`
        says every library file and utils.py were replaced too."""
        if every_library:
            library = [f"hooks/lib/{p.name}" for p in (self.source / "hooks" / "lib").glob("*.py")]
            writes = [*writes, *library, UTILS]

        def dangling(relative: str) -> bool:
            # the installer keeps a link to a missing file, so nothing arrives there
            path = self.claude / relative
            return os.path.islink(path) and not path.exists()

        writes = [w for w in writes if not dangling(w)]
        patterns = ("hooks/*.py", "hooks/lib/*.py", "scripts/redact.py")
        with tempfile.TemporaryDirectory() as folder:
            staged = Path(folder)
            # installed first, then what is missing, then what this step writes
            for root, only_missing in ((self.claude, False), (self.source, True)):
                for pattern in patterns:
                    for path in root.glob(pattern):
                        relative = path.relative_to(root).as_posix()
                        target = staged / relative
                        if only_missing and (target.exists() or dangling(relative)):
                            continue
                        if path.is_file():
                            target.parent.mkdir(parents=True, exist_ok=True)
                            shutil.copyfile(path, target)
            for written in writes:
                target = staged / written
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(self.source / written, target)
            return _starts(staged, rel)

    # --- the run ---

    def keep(self, rel: str, why: str) -> None:
        if rel in self.latent:
            why += (
                ". It does not run now, but would start if you let the installer replace the "
                "library files it uses"
            )
        if self.replaces_changed:
            self.lines.append(
                f'SECURITY: {rel} can answer "allow" on its own; --force-replace: this run '
                "replaces it with every other differing file, with backups"
            )
            return
        self.lines.append(f'SECURITY: kept {rel}, which can answer "allow" on its own: {why}')

    def plan(self, hooks: list[str]) -> tuple[list[str], list[str], list[str]]:
        """(hooks that can be replaced, library files to write with them, blocking reasons)."""
        with_library = [rel for rel in hooks if self.library_closure(rel)]
        library, blockers = self.plan_library(with_library)
        if blockers:
            return [rel for rel in hooks if rel not in with_library], [], blockers
        return hooks, library, []

    def run(self) -> list[str]:
        granting = {}  # installed protective files that differ and can answer "allow"
        for rel in (*REPLACEABLE, POLICY):
            state = self.state(rel)
            content = self.installed(rel)
            if state in ("absent", "current") or content is None:
                continue
            if can_answer_allow(content, policy=rel == POLICY):
                granting[rel] = state
        dead = {rel for rel in granting if not self.starts(rel)}

        wanted = [rel for rel in REPLACEABLE if granting.get(rel) == "released"]
        candidates, library, blockers = self.plan(wanted)
        # a running policy is kept; one that this upgrade would bring to life is replaced
        revived = (
            POLICY in dead
            and granting[POLICY] == "released"
            and self.would_start(POLICY, library + candidates)
        )
        if revived:
            candidates, library, blockers = self.plan([*wanted, POLICY])

        alive = [
            rel
            for rel in sorted(dead - set(candidates))
            if self.would_start(rel, library + candidates)
        ]
        if alive and not self.replaces_changed:
            why = "; ".join(blockers) or "it was changed or linked on this machine"
            raise Stop(
                [
                    f"SECURITY: {rel} could not run here, and this upgrade would start it "
                    f'answering "allow" ({why}). Nothing was changed. Move the file away, or '
                    "replace every differing file with --non-interactive --force-replace."
                    for rel in alive
                ]
            )

        # an interactive run asks about each differing file, so say what such answers could do
        self.latent = {
            rel
            for rel in dead - set(candidates) - set(alive)
            if self.would_start(rel, library + candidates, every_library=True)
        }

        for rel in REPLACEABLE:
            if rel in granting and rel not in candidates:
                why = f"it was {granting[rel]} on this machine"
                if granting[rel] == "released":
                    why = "the new one could not be installed: " + "; ".join(blockers)
                self.keep(rel, why)

        verb = "would replace" if self.dry_run else "replaced"
        if not self.dry_run:
            try:
                for rel in library + candidates:
                    self.write(rel)
                failed = [rel for rel in candidates if not self.starts(rel)]
            except BaseException:
                self.restore()  # the installer will say that no hooks were installed
                raise
            if failed:
                self.restore()
                # going on would let the installer add files that could start a kept hook
                raise Stop(
                    [
                        f"SECURITY: the new {', '.join(failed)} did not start here; every file "
                        "was restored and nothing else was changed."
                    ]
                )
        for rel in candidates:
            why = 'the installed release answered "allow" on its own'
            if rel == POLICY:
                why = (
                    "the installed release could not run here, and this upgrade would have "
                    'started it answering "allow"'
                )
            self.lines.append(
                f"SECURITY: {verb} {rel}: {why}"
                + ("" if self.dry_run else f" (backup: {Path(rel).name}.backup.{self.stamp})")
            )
        if library:
            self.lines.append(
                f"SECURITY: {verb} with them, so that they start: {', '.join(library)}"
            )

        if POLICY in granting and POLICY not in candidates:
            self.keep(
                POLICY,
                "replacing it without settings.json would drop prompts. --force-replace replaces "
                "both, and every other changed file, with backups",
            )
        return self.lines


def main(argv: list[str]) -> int:
    flags = {"--dry-run", "--replaces-changed"}
    args = [a for a in argv if a not in flags]
    if len(args) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    upgrade = Upgrade(
        Path(args[0]),
        Path(args[1]),
        dry_run="--dry-run" in argv,
        replaces_changed="--replaces-changed" in argv,
    )
    try:
        lines, code = upgrade.run(), 0
    except Stop as stop:
        lines, code = stop.lines, 3
    for line in lines:
        print(line)
    return code


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:]))
