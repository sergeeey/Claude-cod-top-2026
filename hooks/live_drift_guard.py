#!/usr/bin/env python3
"""SessionStart hook: warn when the LIVE ~/.claude install has drifted
away from what this repo actually ships -- hooks/ (content + event
wiring), rules/ (content + files that exist only in the personal
install), agents/ + commands/ + skills/ (content of what is shipped), and the TEXT of live
instructions against the hooks declared off (find_unwired_hook_mentions, M7 2026-12-02).

WHY (2026-09-01, Tracy strategic pass -> Critical Path item #1): this repo's
own CLAUDE.md documents the gap in prose ("a hook fixed here isn't live
until reinstalled/redeployed... several bugs this project has hit were
exactly this") but nothing ever mechanically checked for it. Confirmed the
same day, concretely: mcp_circuit_breaker.py/mcp_circuit_breaker_post.py
were fixed and merged (PR #296), yet the live ~/.claude/hooks copy on this
machine still ran the buggy version until someone happened to notice by
hand. This hook is the mechanization of that check -- it would have caught
that exact drift at the next session start.

The rules/ half was added 2026-09-09 after a FOURTH rule file in a single
day turned out to exist only in the maintainer's personal ~/.claude/rules/
and never in this repo's rules/ -- i.e. absent from the distribution
entirely (autonomy-budget.md #396, meta-loop.md #398, a
research-methodology.md section #402, then pearl_registry/INDEX.md). Three
had already been caught and shipped one at a time, by hand, by noticing.
Four of one class is the point at which noticing stops being the mechanism.

That estimate was already low by the time this shipped. A FIFTH file of the
same class (rationalizations.md, #401) was found by hand the same day, and
on this check's first real run against the maintainer's own machine it
immediately reported a SIXTH -- artifact-provenance-gates.md, 9.4 KB, live
and load-bearing, never in this repo at all -- plus two content
divergences, one in each direction (estimand-ops.md: repo ahead of the
personal install, i.e. an un-run redeploy; memory-protocol.md: personal
ahead by ~190 lines, i.e. another distribution gap). Those three are
deliberately NOT fixed in the same change that adds the check: one fix per
PR, and a gate whose first output is a real finding is better evidence than
its own unit tests, which were written by the same author as the gate.

The agents/ + commands/ + skills/ half was added 2026-09-11 as the cheap
falsifiable test recorded in docs/artifact-distribution-topology.md (#424)
against building a declarative artifact inventory: if extending the guard
per-kind closes the observed drift class, the inventory is unnecessary. The
prediction said "using its existing rules-tree logic" and that part did not
survive contact -- see find_shipped_artifact_drift's own docstring for the
two measured reasons (the live install is not roughly the shipped tree for
these kinds, and skills are nested in the repo but flat when installed).
Its first run reported 111 divergences on the maintainer's machine, which
is a real un-run redeploy rather than a gate misfiring: 58 of them differ
by three lines or fewer, and commands/ came back clean, as it should have
after #425.

A same-day triage of those divergences (still 2026-09-11) found that 97 of
105 skill-level findings reduced to exactly two mechanically-explainable
causes -- see _strip_generated_fields's own WHY. find_shipped_artifact_drift
now separates those into a third, quieter `enriched` bucket instead of
counting them as real drift; on this machine, after redeploying the 21
skills the triage identified as genuinely stale or repo-ahead, the split is
14 missing / 6 drifted (all six are agents/, a separate, not-yet-triaged
class) / 100 enriched. Before this split, every one of those 100 would have
printed as an undifferentiated "content differs" alongside the 6 that
actually matter -- exactly the "warning nobody reads" failure this repo's
own skeptic-triggers.md names for a check that fires on every session.

A dangling-registration check was added 2026-10-14 (find_dangling_hook_registrations):
every absolute script path named by a command in the live settings.json (hooks and
statusLine) must exist on disk. Two SessionStart hooks had been registered for an
unknown time with no file behind them; none of the checks above can see a
registration whose script was deleted. Against the pre-cleanup backup of that
settings.json it reports exactly those two, and zero against the cleaned file.

It lives here rather than in a second, near-identical hook because it
answers the same question against the same two trees, needs the same
"personal install may simply not exist" no-op, and this repo has already
been burned once by building a near-duplicate gate beside an existing one
(see falsification-ladder.md Step 2b's own correction note).

Scope: only meaningful when the CURRENT working directory IS this repo
(hooks/registry.yaml + skills/registry.yaml both present) -- comparing
hashes only makes sense against the repo that produced the live install.
Silent no-op everywhere else, including a machine where CLAUDE_HOME was
never installed from this repo at all, or where it exists but has no
rules/ directory (a hooks-only or minimal install). A clean CI runner has
no personal install at all: that is the ordinary case, not a failure.

Deliberately NOT a promotion gate: read-only, warns via stdout (the
SessionStart additionalContext channel, matching estimand_guard.py's own
pattern), never blocks, never writes inside the repo. Autonomy Budget:
Green tier (read-only, 0 project files changed) per
.claude/rules/autonomy-budget.md.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path

# WHY 8s ceiling, not "as long as it takes": autonomy-budget.md caps every
# SessionStart hook's wall-clock at 8s. Hashing ~100 small .py files is a
# few ms in practice; this is a hard stop against a slow/networked
# CLAUDE_HOME (e.g. a synced drive) turning a cheap check into a stall.
_MAX_FILES = 500


def is_this_repo(root: Path) -> bool:
    return (root / "hooks" / "registry.yaml").is_file() and (
        root / "skills" / "registry.yaml"
    ).is_file()


def resolve_claude_home() -> Path | None:
    env = os.environ.get("CLAUDE_HOME") or os.environ.get("CLAUDE_CONFIG_DIR")
    if env:
        candidate = Path(env)
        return candidate if candidate.is_dir() else None
    candidate = Path.home() / ".claude"
    return candidate if candidate.is_dir() else None


def sha256_of(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def find_drift(repo_hooks: Path, live_hooks: Path) -> list[str]:
    """Return relative paths present in BOTH trees whose content differs.

    WHY "present in both" only: a file that exists in the repo but was never
    installed (e.g. a brand-new hook not yet deployed) is an outstanding
    deploy step, not drift -- and a file only in the live tree may be a
    personal, non-repo hook (this repo's own CLAUDE.md documents exactly
    this case for personal-only consumers). Neither is this hook's concern.
    """
    drifted = []
    count = 0
    for repo_file in repo_hooks.rglob("*.py"):
        if "__pycache__" in repo_file.parts:
            continue
        count += 1
        if count > _MAX_FILES:
            break
        rel = repo_file.relative_to(repo_hooks)
        live_file = live_hooks / rel
        if not live_file.is_file():
            continue
        repo_hash = sha256_of(repo_file)
        live_hash = sha256_of(live_file)
        if repo_hash is not None and live_hash is not None and repo_hash != live_hash:
            drifted.append(str(rel))
    return drifted


# WHY `search` (first match), not `findall` (P2 note, reviewer 2026-09-02):
# every command in both settings.json files today is `<interpreter> <one
# hook>.py`, so first-match is exact. If a wrapper-style command that names
# TWO .py files is ever introduced, only the first would be tracked here and
# the second silently dropped from both event-sets -- a blind spot, not a
# false positive. Switch to `findall` at that point; not needed yet.
_HOOK_BASENAME_RE = re.compile(r"([A-Za-z0-9_]+\.py)(?:\s|$)")


def _load_settings(path: Path) -> dict | None:
    try:
        data: dict = json.loads(path.read_text(encoding="utf-8-sig"))
        return data
    except (OSError, json.JSONDecodeError):
        return None


def _event_registrations(settings: dict) -> dict[str, set[str]]:
    """Map each hook script's basename to the set of top-level event names
    (PreToolUse, PostToolUse, PermissionRequest, Stop, ...) it is registered
    under in this settings.json.

    WHY basename, not the full command string: the repo template uses
    `__PYTHON_CMD__ __CLAUDE_HOME__/hooks/<name>.py` placeholders while a
    live install has real, machine-specific interpreter/path strings --
    comparing full commands would report drift on every single hook, every
    time, which is useless. The basename survives both forms.
    """
    result: dict[str, set[str]] = {}
    hooks = settings.get("hooks", {})
    if not isinstance(hooks, dict):
        return result
    for event_name, blocks in hooks.items():
        if not isinstance(blocks, list):
            continue
        for block in blocks:
            for entry in block.get("hooks", []):
                command = entry.get("command", "")
                m = _HOOK_BASENAME_RE.search(command)
                if not m:
                    continue
                basename = m.group(1)
                result.setdefault(basename, set()).add(event_name)
    return result


DISABLED_HOOKS_FILE = "disabled_hooks.txt"


def load_disabled_hooks(claude_home: Path) -> set[str]:
    """Hook basenames the owner switched off ON PURPOSE (`<claude_home>/disabled_hooks.txt`,
    one `name.py` per line, `#` starts a comment).

    WHY (owner decision 2026-11-07): hooks that got in the way were removed from the live
    settings.json deliberately. Without a declaration, "wired in the repo, absent live" is
    indistinguishable from the accident this guard exists to catch (permission_policy,
    model_switch_tracker), so it kept asking for a redeploy of hooks that must stay off. The
    declaration is the owner's, lives outside the repo, and only silences the WIRING check
    for the named hooks: a hook not named there is still reported.
    """
    try:
        raw = (claude_home / DISABLED_HOOKS_FILE).read_bytes()
    except OSError:
        return set()
    # PowerShell 5 `>` / Out-File writes UTF-16 with a BOM; a mis-encoded declaration must
    # degrade to "nothing declared", never take the whole guard down with it.
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = raw.decode("utf-16", errors="replace")
    elif b"\x00" in raw:  # UTF-16 without a BOM (Windows default little-endian)
        text = raw.decode("utf-16-le", errors="replace")
    else:
        text = raw.decode("utf-8-sig", errors="replace")
    names = set()
    for line in text.splitlines():
        name = line.split("#", 1)[0].strip()
        if not name or not name.isprintable() or any(ch in name for ch in "/\\*?"):
            continue  # only plain hook basenames; no paths, globs or control characters
        names.add(name if name.endswith(".py") else name + ".py")
    return names


def find_event_registration_drift(
    repo_settings: Path,
    live_settings: Path,
    live_hooks: Path | None = None,
    disabled: set[str] | None = None,
) -> list[str]:
    """Return human-readable findings for hooks whose registered EVENT set
    differs between repo and live -- e.g. registered under `PreToolUse` in
    the repo but `PermissionRequest` in live.

    WHY this exists as a check distinct from `find_drift` (content hashing):
    2026-09-02, an independent security audit found `permission_policy.py`
    byte-identical between repo and a stale live copy would have shown zero
    drift by content hash alone -- the actual bug was WIRING, not code: live
    registered it under `PermissionRequest` (which this repo's own SEC-03
    decision, 2026-07-18, established never fires when `Bash(*)` sits in
    `permissions.allow`), while the repo had long since moved it to
    `PreToolUse`/`Bash`. The hook's logic was correct and unchanged; its
    registration silently made that logic dead code for over a month, and
    `find_drift`'s content-hash comparison structurally cannot see this
    class of bug, because the .py file itself never differed. This function
    covers the wiring layer that content hashing does not.
    """
    repo_data = _load_settings(repo_settings)
    live_data = _load_settings(live_settings)
    if repo_data is None or live_data is None:
        return []

    repo_events = _event_registrations(repo_data)
    live_events = _event_registrations(live_data)
    live_running = _wired_script_basenames(live_data)

    findings = []
    for basename, repo_evset in repo_events.items():
        live_evset = live_events.get(basename)
        # "really off" means named in no live command at all -- a hook launched through
        # async_wrapper.py appears in live_events only as the wrapper, but still runs.
        if disabled and basename in disabled and basename not in live_running:
            continue  # switched off on purpose and really off; see load_disabled_hooks
        # a declared-disabled hook that IS still wired live is not off: report it as usual
        if live_evset is None:
            # WHY this branch now splits on whether the FILE exists (2026-09-10):
            # the original `continue` assumed "no live registration" implies "not
            # deployed live", i.e. find_drift's territory. That assumption is
            # false in the one case this whole function exists to catch. A hook
            # can be copied into ~/.claude/hooks/ and simply never added to
            # settings.json -- the file is present and byte-identical, so
            # find_drift correctly reports nothing, and this check skipped it, so
            # NOBODY reported an installed hook that can never fire.
            #
            # Hit live the same day: model_switch_tracker.py was deployed and
            # left unregistered; both checks stayed silent and the hook was dead.
            # Same consequence as the permission_policy incident in this
            # function's own docstring -- correct code, wrong wiring, silently
            # inert -- differing only in "wired to no event" instead of "wired to
            # the wrong one".
            #
            # When the file genuinely is absent live, the original reasoning
            # still holds: that is an un-run redeploy, and find_drift owns it.
            if live_hooks is not None and (live_hooks / basename).is_file():
                findings.append(
                    f"{basename}: deployed live but registered under NO event "
                    f"(repo wires it to {sorted(repo_evset)}) -- installed and dead"
                )
            continue
        if repo_evset != live_evset:
            findings.append(f"{basename}: repo={sorted(repo_evset)} live={sorted(live_evset)}")
    return findings


# WHY a path regex of its own and not _HOOK_BASENAME_RE: that one keeps only the
# first basename of a command, which is enough to map a hook to its events but
# not to check that every script a command names exists (async_wrapper.py names
# TWO: itself and the hook it launches). Quoted paths may contain spaces.
_SCRIPT_PATH_RE = re.compile(r"\"([^\"]+\.py)\"|'([^']+\.py)'|(\S+\.py)(?=\s|$)")


def _command_script_paths(command: str) -> list[str]:
    paths = []
    for m in _SCRIPT_PATH_RE.finditer(command):
        paths.append(next(g for g in m.groups() if g))
    return paths


def _wired_script_basenames(settings: dict) -> set[str]:
    """Basenames of EVERY script named by any hook command, wrapper children included.

    `_event_registrations` keeps only the first script of a command, so a hook launched as
    `async_wrapper.py <python> hooks/x.py` shows up there as the wrapper alone. This is the
    "is it running at all" view: used to decide whether a hook declared disabled really is.
    """
    names: set[str] = set()
    hooks = settings.get("hooks", {})
    if not isinstance(hooks, dict):
        return names
    for blocks in hooks.values():
        if not isinstance(blocks, list):
            continue
        for block in blocks:
            for entry in block.get("hooks", []):
                for path in _command_script_paths(entry.get("command", "")):
                    names.add(re.split(r"[\\/]", path)[-1])
    return names


def _live_commands(settings: dict) -> list[tuple[str, str]]:
    """(label, command) for every hook command and the statusLine command."""
    found: list[tuple[str, str]] = []
    hooks = settings.get("hooks", {})
    if isinstance(hooks, dict):
        for event_name, blocks in hooks.items():
            if not isinstance(blocks, list):
                continue
            for block in blocks:
                if not isinstance(block, dict):
                    continue
                for entry in block.get("hooks", []):
                    if isinstance(entry, dict) and isinstance(entry.get("command"), str):
                        found.append((event_name, entry["command"]))
    status_line = settings.get("statusLine")
    if isinstance(status_line, dict) and isinstance(status_line.get("command"), str):
        found.append(("statusLine", status_line["command"]))
    return found


def find_dangling_hook_registrations(live_settings: Path) -> list[str]:
    """Return findings for commands in the live settings.json that name a .py
    script which does not exist on disk.

    WHY (2026-10-14): two SessionStart hooks, meta_graph_context.py and
    markitdown_auto_convert.py, sat registered in the maintainer's live
    settings.json with no file behind them -- in the repo or on disk. Every
    session started two Python processes that failed at once. The other checks
    here cannot see it: find_drift hashes files that EXIST, and
    find_event_registration_drift compares against the REPO manifest, which
    never knew those hooks. A registration whose script was deleted is a third
    class: wiring without code, the mirror image of "installed but never
    registered".

    Only absolute paths are judged. A relative path depends on the cwd the
    harness uses, and a template placeholder (__CLAUDE_HOME__) is not yet a
    path, so both are skipped rather than guessed at. A path with an
    unreadable parent counts as not judgeable, never as missing.
    """
    data = _load_settings(live_settings)
    if data is None:
        return []
    findings: list[str] = []
    seen: set[tuple[str, str]] = set()
    for label, command in _live_commands(data):
        for raw in _command_script_paths(command):
            if "__CLAUDE_HOME__" in raw or "__PYTHON_CMD__" in raw:
                continue
            expanded = os.path.expandvars(os.path.expanduser(raw))
            if not os.path.isabs(expanded):
                continue
            key = (label, expanded)
            if key in seen:
                continue
            seen.add(key)
            try:
                exists = Path(expanded).is_file()
            except OSError:
                continue
            if not exists:
                findings.append(f"{label}: {expanded} -- registered but the file does not exist")
    return findings


# WHY a same-line status word and not "somewhere near" (measured 2026-12-02 on the live
# install with a read-only prototype): a +-3 line window accepted `memory-protocol.md` lines
# that name `observation_capture` as a working writer only because the word "legacy" sat
# nearby, describing a PATH. Same-line is stricter and still cheap to satisfy: put the word
# in the line that names the hook.
#
# WHY a short list of whole words (independent review of the first version, 2026-12-02): the
# first list also had `history`, `removed` and `incident`, and a line such as "archives to
# history/commits.md after every commit" counted as acknowledged. Only words that say the hook
# is OFF are status words. English ones need a word boundary; Russian ones are stems.
_STATUS_RE = re.compile(
    r"\b(?:dormant|disabled|not wired|retired|deprecated|decommissioned|historical)\b|"
    r"выключен|отключ|не подключ|не включ|исторически",
    re.IGNORECASE,
)
# a mention that only lists the hook as something a command may use is not a promise.
# `see` is NOT here: "updates decisions.md automatically (see below)" is still a promise.
_OPTIONAL_RE = re.compile(r"\buses:|optional|опциональн|if available|если есть", re.IGNORECASE)
# a mention that makes the hook the thing that DOES the work
_REQUIRED_RE = re.compile(
    r"enforced|automatically|автоматическ|при каждом|owning hook|triggers?\b|блокирует|blocks|✅",
    re.IGNORECASE,
)
# a fence line: indentation, then a run of 3+ backticks or tildes
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
# WHY a byte cap (review 2026-12-02: a 109 MB rules file took 2.3 s to read): instruction files
# are a few KB; anything this large is not one, and the guard has an 8 s budget in total.
_MAX_INSTRUCTION_BYTES = 1_000_000
_PRUNED_DIRS = frozenset({"node_modules", "__pycache__", ".venv", "venv"})
# WHY a directory cap too: directory links are followed, so a link can lead into any tree, and
# the file cap does not stop a walk that finds no instruction files.
_MAX_DIRS = 5_000


def _instruction_files(claude_home: Path, notes: list[str] | None = None) -> list[Path]:
    """The live files that instruct the model: CLAUDE.md, rules, agents, commands, skills.

    Skills contribute only their SKILL.md: a live skills/ tree also holds eval workspaces and
    reference dumps (583 files against 135 shipped) that quote old output, not instructions.
    Dot-directories, `*-workspace` directories and vendored trees are pruned DURING the walk
    (review 2026-12-02: sorting a full `rglob` first walked 30,000 directories before the cap
    could apply). Bounded by _MAX_FILES and _MAX_DIRS; reaching a bound is reported through
    `notes`.

    Directory links are followed (Codex review of PR 587: `install.sh --link` links skill
    directories, and a linked skill was silently not checked). A set of real paths per tree
    stops link loops, as in scripts/snapshot_state.py::skill_files.
    """
    files: list[Path] = []
    walked = 0
    top = claude_home / "CLAUDE.md"
    if top.is_file():
        files.append(top)
    for sub, wanted in (
        ("rules", lambda n: n.endswith(".md")),
        ("agents", lambda n: n.endswith(".md")),
        ("commands", lambda n: n.endswith(".md")),
        ("skills", lambda n: n == "SKILL.md"),
    ):
        base = claude_home / sub
        if not base.is_dir():
            continue
        seen: set[str] = set()
        for root, dirs, names in os.walk(base, followlinks=True):
            real = os.path.realpath(root)
            if real in seen:
                dirs[:] = []
                continue
            seen.add(real)
            walked += 1
            if walked > _MAX_DIRS:
                if notes is not None:
                    notes.append(
                        f"scan stopped after {_MAX_DIRS} directories; later files were not checked"
                    )
                return files
            dirs[:] = sorted(
                d
                for d in dirs
                if not d.startswith(".") and not d.endswith("-workspace") and d not in _PRUNED_DIRS
            )
            for name in sorted(names):
                if not wanted(name):
                    continue
                if len(files) >= _MAX_FILES:
                    if notes is not None:
                        notes.append(
                            f"scan stopped at {_MAX_FILES} instruction files; later files "
                            "were not checked"
                        )
                    return files
                files.append(Path(root) / name)
    return files


def _lines_outside_fences(text: str, unclosed: list[int] | None = None):
    """Yield (number, line) for lines that are not inside a code fence.

    A fence opens on a run of 3+ backticks or tildes and closes on a run of the same character
    at least as long and nothing else on the line (CommonMark). A backtick run followed by
    another backtick on the same line ("```x``` note", "``` a`b") is inline code, not a fence;
    a tilde fence may carry tildes in its info string, so a tilde run always opens one. A fence
    that never closes hides the rest of the file, as CommonMark has it; its opening line number
    is appended to `unclosed` so the caller can say so.
    """
    marker = ""
    opened_at = 0
    for number, raw in enumerate(text.lstrip("﻿").splitlines(), 1):
        match = _FENCE_RE.match(raw)
        if marker:
            if match and match.group(1)[0] == marker[0] and len(match.group(1)) >= len(marker):
                if not match.group(2).strip():
                    marker = ""
            continue
        if match:
            run, rest = match.group(1), match.group(2)
            if run[0] == "`" and "`" in rest:  # inline code, not a fence
                yield number, raw
                continue
            marker = run
            opened_at = number
            continue
        yield number, raw
    if marker and unclosed is not None:
        unclosed.append(opened_at)


def find_unwired_hook_mentions(
    claude_home: Path,
    disabled_hooks: set[str],
    wired_basenames: set[str],
    notes: list[str] | None = None,
) -> list[str]:
    """Live instruction lines that name a hook the owner switched off without saying so.

    WHY (M7, 2026-12-02): rules and skills kept describing hooks as the thing that does the
    work (`post_commit_memory` "makes decisions.md current after any commit") after
    `disabled_hooks.txt` declared them off, so a model following the text expects a writer that
    does not exist. The same family as "a gate describes itself as wider than it works"
    (patterns.md, [AVOID x4]). Disabling a hook is the owner's call and is NOT the defect; the
    defect is text that still presents it as active.

    Only hooks declared in `disabled_hooks.txt` AND not still wired live are checked: the
    declaration is the owner's own list, so there is no guessing which hooks are "meant" to
    be off. A line is skipped when it is inside a code fence (example), carries a status word
    on the same line (acknowledged or historical), or only offers the hook as an optional
    extra. What remains is reported as `required` (the text makes the hook responsible for
    something) or `mention`, the `required` ones first. Warning only; it never blocks anything.
    `notes` receives a line for each bound that was hit (file cap, oversized file), so a clipped
    scan is never mistaken for a clean one.

    Known limit: a line-oriented text match. It does not prove that a hook which IS wired does
    what the text says; that needs a behaviour test.
    """
    off = {h.removesuffix(".py") for h in disabled_hooks - wired_basenames}
    if not off:
        return []
    name_re = re.compile(r"\b(" + "|".join(re.escape(n) for n in sorted(off)) + r")\b")
    required: list[str] = []
    mentions: list[str] = []
    for path in _instruction_files(claude_home, notes):
        rel = path.relative_to(claude_home).as_posix()
        try:
            if path.stat().st_size > _MAX_INSTRUCTION_BYTES:
                if notes is not None:
                    notes.append(f"{rel} skipped: larger than {_MAX_INSTRUCTION_BYTES} bytes")
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        unclosed: list[int] = []
        for number, line in _lines_outside_fences(text, unclosed):
            hits = sorted(set(name_re.findall(line)))
            if not hits or _STATUS_RE.search(line) or _OPTIONAL_RE.search(line):
                continue
            kind = "required" if _REQUIRED_RE.search(line) else "mention"
            entry = f"{rel}:{number} [{kind}] {', '.join(hits)}"
            (required if kind == "required" else mentions).append(entry)
        if unclosed and notes is not None:
            notes.append(
                f"{rel}:{unclosed[0]} a code fence never closes; "
                "the rest of the file was not checked"
            )
    return required + mentions


def _live_rule_files(live_rules: Path) -> list[Path]:
    """Every *.md under the live rules/ tree, dot-directories excluded.

    WHY rglob and not glob: rules/ has one nested directory
    (rules/pearl_registry/), and its INDEX.md is precisely the kind of file
    this check exists to notice -- a flat glob would structurally never see
    the nested case.

    WHY dot-directories are skipped: a live install accumulates runtime junk
    the repo never ships. This machine's own rules/pearl_registry/ had grown
    a .claude/state/ directory from a hook that happened to run with that
    cwd; nothing in there is a rule.

    Backup files need no filter: the personal install's convention is
    `<name>.md.backup.<stamp>` / `<name>.md.bak-<stamp>`, which do not end
    in `.md` and so never match the glob in the first place. Verified
    against the live tree (2026-09-09) rather than assumed.
    """
    out = []
    for path in sorted(live_rules.rglob("*.md")):
        if any(part.startswith(".") for part in path.relative_to(live_rules).parts):
            continue
        out.append(path)
        if len(out) >= _MAX_FILES:
            break
    return out


def _normalized(path: Path) -> str | None:
    """File text with line endings normalized to LF, or None if unreadable.

    WHY read as TEXT and not as bytes, unlike find_drift() above:
    .gitattributes pins `*.md text eol=lf`, so a repo checkout is always LF,
    while a personal rules file edited or copied on Windows can be CRLF or
    -- as pearl_registry/INDEX.md actually was, 21 CR against 23 LF --
    MIXED. Comparing bytes would then report permanent, unfixable drift on
    files whose content is identical, and a check that cries wolf every
    session is a check nobody reads. The normalization is `read_text`'s own
    universal-newline translation, which collapses both `\r\n` and a lone
    `\r` to `\n` before this function returns -- so no explicit `.replace()`
    is needed, and an earlier draft that added one was writing dead code
    (probed, not assumed). tests/test_live_drift_guard.py's
    `test_line_ending_difference_alone_is_not_drift` fails if this is ever
    switched to a byte comparison.

    The .py half deliberately keeps byte comparison: those files are written
    by install.sh from this same repo, so a stray CR there IS real drift.
    """
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


_TRIGGERS_FIELD_RE = re.compile(r"^triggers:\s*\[.*\]\s*$\n?", re.MULTILINE)
_BSV_BLOCK_RE = re.compile(r"^<!-- BSV.*?-->\n\n?", re.DOTALL | re.MULTILINE)


def _strip_generated_fields(text: str) -> str:
    """Remove the two known, mechanically-explainable causes of shipped-
    artifact drift before comparing bodies.

    WHY this exists (2026-09-11, same day as find_shipped_artifact_drift
    itself, once its first real run was triaged rather than just read):
    of 105 skills that function reported as "differ in content," 97 turned
    out to have one of exactly two causes, neither a real divergence in the
    skill's actual instructions:

    1. `triggers: [...]` frontmatter -- scripts/add_triggers.py +
       scripts/build_skill_trigger_index.py's own WHY documents this is
       intentionally LIVE-ONLY, feeding hooks/keyword_router.py's index,
       and deliberately never committed (committing it would leak the
       trigger phrases of ~50 personal-only skills into a public repo).
       82 of the 105 had no other difference at all.
    2. A leading `<!-- BSV -- Brief Skill View ... -->` HTML comment --
       present on live copies whose repo version has since dropped the
       BSV-card convention. An ordinary un-run redeploy, not a content
       divergence.

    Without stripping these, find_shipped_artifact_drift's `drifted` bucket
    could not distinguish "this skill's real instructions changed" from
    "this skill has the exact enrichment it is supposed to have" -- every
    session using a well-functioning local install would see the same ~80+
    false alarms, which is precisely the condition under which a warning
    stops being read (this repo's own skeptic-triggers.md names the pattern
    under a different heading: a check that fires constantly gets ignored).

    Kept as a free function, not inlined into compare() below, because
    tests/test_live_drift_guard.py exercises it directly against both known
    causes independently before trusting the combined classification.
    """
    without_triggers = _TRIGGERS_FIELD_RE.sub("", text, count=1)
    return _BSV_BLOCK_RE.sub("", without_triggers, count=1)


def find_rules_drift(repo_rules: Path, live_rules: Path) -> tuple[list[str], list[str]]:
    """Return (missing_from_repo, content_drift) for the two rules/ trees.

    `missing_from_repo` -- a rule that exists in the personal install and has
    no counterpart in this repo. This is the exact failure the function was
    written for: the rule is live and load-bearing for its author, and is
    simply not in the product anyone else installs.

    `content_drift` -- present in both, but the text differs.

    Deliberately does NOT report the third direction (shipped by the repo,
    absent from the live install): that is an un-run redeploy, not a
    distribution gap, and find_drift() above already declines to report the
    same direction for hooks for the same reason. Keeping the two halves
    consistent matters more here than exhaustiveness.
    """
    missing: list[str] = []
    drifted: list[str] = []
    for live_file in _live_rule_files(live_rules):
        rel = live_file.relative_to(live_rules)
        repo_file = repo_rules / rel
        if not repo_file.is_file():
            missing.append(rel.as_posix())
            continue
        live_text = _normalized(live_file)
        repo_text = _normalized(repo_file)
        if live_text is not None and repo_text is not None and live_text != repo_text:
            drifted.append(rel.as_posix())
    return missing, drifted


def find_shipped_artifact_drift(
    repo_root: Path, claude_home: Path
) -> tuple[list[str], list[str], list[str]]:
    """Content drift for the three artifact kinds the repo SHIPS but never checked.

    WHY this is a separate function and not a third call to find_rules_drift
    (measured 2026-09-11 BEFORE any of it was written, because the prediction
    in docs/artifact-distribution-topology.md said "using its existing
    rules-tree logic" and that turned out to be wrong):

    find_rules_drift reports BOTH directions, and its missing-from-repo half
    is the loud one -- correct for rules/, because the live rules tree is
    roughly the shipped tree (21 live against 22 shipped). That premise does
    not hold for these three kinds. The live install accumulates artifacts
    from many sources, not just this repo:

        skills     583 live .md   vs  135 shipped SKILL.md
        agents      66 live .md   vs   16 shipped
        commands    14 live .md   vs    3 shipped

    Reporting "live but not in repo" here would emit roughly 450 findings for
    skills alone, every one of them correct-by-construction and useless. So
    that half is deliberately dropped for these kinds and only content drift
    on artifacts the repo actually ships is reported.

    WHY skills need their own path mapping: the repo nests them as
    skills/{core,extensions}/<name>/SKILL.md while install.sh syncs them FLAT
    to ~/.claude/skills/<name>/SKILL.md. A same-relative-path comparison finds
    no counterpart for any skill and reports a clean tree -- the worst
    possible failure for a drift check, silence that looks like health.

    What it reports on the maintainer's own machine the day it was written:
    agents 6 of 16 drifted, commands 0 of 3 (clean since #425), skills 105 of
    135 -- of which 58 differ by three lines or fewer. Real un-run redeploy,
    mostly small, not noise: the magnitudes were measured rather than assumed
    before deciding to include skills at all.

    Returns (missing_live, drifted, enriched) -- a three-tuple where the
    original two-tuple shape (present through #427/#428/#429) used to stop.
    `enriched` was added 2026-09-11, the same day #427's first real run was
    triaged rather than just read: of 105 "content differs" findings, 97
    turned out to be one of two known, mechanically-explainable causes (see
    _strip_generated_fields's own WHY), not a real change to a skill's
    instructions.

    missing_live -- a file this repo ships that has no counterpart anywhere
    in the live install. This is NOT the same finding as find_rules_drift's
    "un-run redeploy" skip, even though it looks identical from inside a
    single compare(): for hooks/ and rules/, the maintainer edits and
    redeploys the SAME tree on the SAME machine, so "shipped, not yet live"
    overwhelmingly means "haven't re-run install.sh." That reasoning does
    NOT transfer here, because #425 (release-scout.md) was exactly this
    shape and was NOT a redeploy lag: install.sh's own source mapping was
    wrong, so no number of re-runs would have delivered the file. Silently
    treating this as "un-run redeploy" is the same complacent assumption
    that let release-scout stay invisible until it was noticed by hand --
    the failure this whole guard exists to replace with a mechanical check.
    A second, unrelated reason this direction is cheap to report for these
    three kinds and was expensive for rules/: the repo-shipped set here is
    small and fully enumerable (the SAME set this function already walks to
    find content drift), not a second tree that needs its own traversal.

    drifted -- present in both, and the text still differs after stripping
    the two known generated-field causes. This is the bucket worth reading.

    enriched -- present in both, raw text differs, but the difference is
    fully explained by a known, intentional, or ordinary-redeploy-lag cause
    (see _strip_generated_fields). Reported separately, in a deliberately
    quieter tone, so it stays visible without training the reader to skip
    past this hook's output the way a constant false alarm would.

    Still does NOT report the fourth direction (live but not shipped by this
    repo) -- that's the ~450-skill noise this function's own docstring
    measured, and it stays off for the same reason it always was.
    """
    missing_live: list[str] = []
    drifted: list[str] = []
    enriched: list[str] = []

    def compare(kind: str, repo_file: Path, live_file: Path, label: str) -> None:
        if not live_file.is_file():
            missing_live.append(f"{kind}: {label}")
            return
        repo_text = _normalized(repo_file)
        live_text = _normalized(live_file)
        if repo_text is None or live_text is None or repo_text == live_text:
            return
        if _strip_generated_fields(repo_text) == _strip_generated_fields(live_text):
            enriched.append(f"{kind}: {label}")
        else:
            drifted.append(f"{kind}: {label}")

    for kind, subdir in (("agent", "agents"), ("command", "commands")):
        repo_dir = repo_root / subdir
        live_dir = claude_home / subdir
        if not repo_dir.is_dir() or not live_dir.is_dir():
            continue
        try:
            if repo_dir.resolve() == live_dir.resolve():
                continue  # --link install: comparing a tree to itself
        except OSError:
            pass
        for repo_file in sorted(repo_dir.glob("*.md")):
            # agents/CLAUDE.md is repo-local authoring guidance, never
            # installed -- the same file sync_doc_counts.py excludes from
            # the agent count.
            if repo_file.name == "CLAUDE.md":
                continue
            compare(kind, repo_file, live_dir / repo_file.name, repo_file.name)

    repo_skills = repo_root / "skills"
    live_skills = claude_home / "skills"
    if repo_skills.is_dir() and live_skills.is_dir():
        same = False
        try:
            same = repo_skills.resolve() == live_skills.resolve()
        except OSError:
            pass
        if not same:
            # rglob, not a fixed-depth glob("*/*/SKILL.md") -- the earlier
            # draft hardcoded exactly two nesting levels (core|extensions/
            # <name>/SKILL.md), which is everywhere true on this machine
            # today (verified: every shipped SKILL.md sits at that same
            # depth) but is an assumption about tomorrow's layout, not a
            # fact this function should encode. A third level added later
            # would not error under the fixed glob -- it would silently
            # match nothing and report a clean tree, exactly the
            # checked-known-set-not-the-universe failure this session's own
            # research-methodology work names. rglob has no depth to get
            # wrong: it finds a SKILL.md wherever one is nested.
            for repo_file in sorted(repo_skills.rglob("SKILL.md")):
                name = repo_file.parent.name
                compare("skill", repo_file, live_skills / name / "SKILL.md", name)

    return missing_live, drifted, enriched


def _format_findings(header: str, findings: list[str]) -> str:
    shown = findings[:10]
    more = len(findings) - len(shown)
    suffix = f"\n  ... and {more} more" if more > 0 else ""
    return header + "\n  " + "\n  ".join(shown) + suffix


def main() -> None:
    try:
        root = Path.cwd()
        if not is_this_repo(root):
            return
        claude_home = resolve_claude_home()
        if claude_home is None:
            return
        live_hooks = claude_home / "hooks"
        if not live_hooks.is_dir():
            return
        repo_hooks = root / "hooks"
        # WHY same-path check: a --link install (symlinks) or --target
        # pointing straight at this repo's own hooks/ makes drift
        # structurally impossible -- comparing a directory to itself would
        # only ever report zero drift, so skip the walk entirely.
        try:
            if live_hooks.resolve() == repo_hooks.resolve():
                return
        except OSError:
            pass

        disabled_hooks = load_disabled_hooks(claude_home)
        # a hook switched off on purpose is never "stale": its live copy is not run. Only if it
        # really is off: a declared hook that is still wired live keeps being reported.
        live_data = _load_settings(claude_home / "settings.json")
        still_wired = _wired_script_basenames(live_data) if live_data else set()
        skip_content = disabled_hooks - still_wired
        drifted = [d for d in find_drift(repo_hooks, live_hooks) if d not in skip_content]
        if drifted:
            shown = drifted[:10]
            more = len(drifted) - len(shown)
            lines = "\n  ".join(shown)
            suffix = f"\n  ... and {more} more" if more > 0 else ""
            print(
                "[live-drift-guard] Live ~/.claude/hooks differs from this repo's "
                f"HEAD for {len(drifted)} file(s) -- a fix merged here isn't live "
                "until redeployed:\n  " + lines + suffix
            )

        # WHY a second, separate check (not folded into find_drift above):
        # content hashing answers "is the CODE the same"; this answers "is
        # it WIRED to the same event" -- two independent questions, and
        # 2026-09-02 showed a hook can be byte-identical while being
        # registered under an event that never fires (see this function's
        # own docstring). settings.json legitimately differs in every
        # command string (real paths vs __CLAUDE_HOME__ placeholders), so a
        # naive hash comparison of the whole file would always "drift" --
        # this checks only the structural piece that actually matters.
        repo_settings = repo_hooks / "settings.json"
        # WHY claude_home and NOT live_hooks (bug fixed 2026-09-10): install.sh
        # copies hooks/settings.json to $CLAUDE_DIR/settings.json -- the root of
        # the install, not the hooks/ subdirectory. This line read
        # `live_hooks / "settings.json"`, a path that does not exist on any
        # correctly-installed machine, so the `is_file()` guard below was always
        # False and this entire event-wiring check has been dead code since it
        # was written. The function added specifically to catch hooks that are
        # installed but never run was itself installed and never run. Confirmed
        # by inspection: ~/.claude/hooks/settings.json absent,
        # ~/.claude/settings.json present at 31825 bytes.
        live_settings = claude_home / "settings.json"
        if repo_settings.is_file() and live_settings.is_file():
            event_drift = find_event_registration_drift(
                repo_settings, live_settings, live_hooks, disabled_hooks
            )
            if disabled_hooks:
                # names, not just a count: a protection hook added by mistake must be visible
                print(
                    f"[live-drift-guard] {len(disabled_hooks)} hook(s) declared intentionally "
                    f"disabled in {DISABLED_HOOKS_FILE} (not asked to be redeployed; one that is "
                    "still wired live is reported anyway): "
                    + ", ".join(sorted(h.removesuffix(".py") for h in disabled_hooks))
                )
            if event_drift:
                shown_e = event_drift[:10]
                more_e = len(event_drift) - len(shown_e)
                lines_e = "\n  ".join(shown_e)
                suffix_e = f"\n  ... and {more_e} more" if more_e > 0 else ""
                print(
                    "[live-drift-guard] Live settings.json registers "
                    f"{len(event_drift)} hook(s) under a DIFFERENT event than "
                    "this repo's HEAD -- code can be identical while the "
                    "wiring makes it dead (see permission_policy.py, "
                    "2026-09-02):\n  " + lines_e + suffix_e
                )
        # WHY a check that does not need the repo's settings.json at all: it asks
        # only whether every script the LIVE settings.json names still exists.
        if live_settings.is_file():
            dangling = find_dangling_hook_registrations(live_settings)
            if dangling:
                print(
                    _format_findings(
                        "[live-drift-guard] "
                        f"{len(dangling)} hook command(s) in the live settings.json name a "
                        "script that does not exist -- they start a process that fails "
                        "at once, every time:",
                        dangling,
                    )
                )
        # WHY a check of TEXT against wiring (M7, 2026-12-02): everything above compares files
        # and registrations. None of it notices a rule or skill that still describes a hook the
        # owner declared off as the thing that does the work. Warning only, silent when the
        # declaration file is absent or names nothing.
        if disabled_hooks:
            # own try: a failure here must not hide the rules and artifact checks below
            try:
                scan_notes: list[str] = []
                stale_text = find_unwired_hook_mentions(
                    claude_home, disabled_hooks, still_wired, scan_notes
                )
                if stale_text:
                    print(
                        _format_findings(
                            "[live-drift-guard] "
                            f"{len(stale_text)} live instruction line(s) name a hook declared "
                            f"disabled in {DISABLED_HOOKS_FILE} without saying it is off -- the "
                            "text promises work no hook does (warning only; add a word like "
                            "'disabled' on that line, or fix the text):",
                            stale_text,
                        )
                    )
                for note in scan_notes:
                    print(f"[live-drift-guard] instruction-text scan: {note}")
            except Exception as e:
                print(
                    f"[live-drift-guard] instruction-text scan skipped ({type(e).__name__})",
                    file=sys.stderr,
                )
        # WHY a third check, on a different directory: the first two ask
        # whether a hook's CODE and its WIRING made it out of the repo. This
        # asks whether a RULE made it out at all. Same failure family --
        # something real exists on only one side -- different tree, and the
        # one this repo had no mechanical check for until 2026-09-09.
        live_rules = claude_home / "rules"
        repo_rules = root / "rules"
        rules_drifted: list[str] = []
        if live_rules.is_dir() and repo_rules.is_dir():
            try:
                same_tree = live_rules.resolve() == repo_rules.resolve()
            except OSError:
                same_tree = False
            if not same_tree:
                missing, rules_drifted = find_rules_drift(repo_rules, live_rules)
                if missing:
                    print(
                        _format_findings(
                            "[live-drift-guard] "
                            f"{len(missing)} rule file(s) exist in ~/.claude/rules but "
                            "are NOT shipped by this repo -- missing from the "
                            "distribution, not merely stale:",
                            missing,
                        )
                    )
                if rules_drifted:
                    print(
                        _format_findings(
                            "[live-drift-guard] "
                            f"{len(rules_drifted)} rule file(s) differ in content "
                            "between ~/.claude/rules and this repo:",
                            rules_drifted,
                        )
                    )

        # WHY a fourth check, and why it stands apart from the rules block
        # above rather than extending it: rules/ was the only *.md tree whose
        # live copy is roughly the shipped copy, so it can afford to ask the
        # loud question ("what is live and missing from the distribution?").
        # agents/, commands/ and skills/ cannot -- the live install holds
        # 583 skill files against 135 shipped -- so this asks only the
        # narrower one: of what this repo DOES ship, what no longer matches?
        # Added 2026-09-11 to test the prediction recorded in
        # docs/artifact-distribution-topology.md that per-kind coverage
        # closes the class without a new registry layer.
        artifact_missing, artifact_drift, artifact_enriched = find_shipped_artifact_drift(
            root, claude_home
        )
        if artifact_missing:
            print(
                _format_findings(
                    "[live-drift-guard] "
                    f"{len(artifact_missing)} shipped artifact(s) are NOT installed "
                    "live -- shipped by this repo but never delivered (see #425, "
                    "release-scout.md, for a real incident of exactly this):",
                    artifact_missing,
                )
            )
        if artifact_drift:
            print(
                _format_findings(
                    "[live-drift-guard] "
                    f"{len(artifact_drift)} shipped artifact(s) differ in content "
                    "between this repo and the live install -- agents/, commands/ "
                    "and skills/ are covered by NO check above:",
                    artifact_drift,
                )
            )
        # WHY a separate, quieter line rather than folding this into
        # artifact_drift above: these ARE real byte-level differences, but
        # every one is fully explained by _strip_generated_fields's two
        # known causes -- a live-only triggers: field feeding
        # keyword_router.py's index, or a stale BSV header the repo has
        # since dropped. Printed distinctly, in a "for information" tone,
        # so it stays legible without teaching the reader to skip past this
        # hook's output the way a constant false alarm would (measured
        # 2026-09-11: this line replaces what would otherwise be roughly 80
        # additional entries inside artifact_drift above, every session).
        if artifact_enriched:
            print(
                _format_findings(
                    "[live-drift-guard] "
                    f"{len(artifact_enriched)} shipped artifact(s) differ from this repo "
                    "for a known reason (live-only triggers: field or a repo-dropped BSV "
                    "header) -- not a real change, nothing to act on:",
                    artifact_enriched,
                )
            )
        # WHY a pointer and not a fix (2026-09-13): every drift above has been
        # repaired by hand, and the two scripts that USED TO copy --
        # sync_config.py and deploy_p1_hooks.py -- overwrote without asking
        # which side was newer. On the day this line was added, one of them
        # would have reverted a live-only fix in iteration_guard.py; both were
        # REMOVED for that reason (#456, #458), not fixed forward.
        # scripts/redeploy_drift.py separates STALE (provably an older repo
        # version) from UNPROVEN (edited live) and never writes the latter.
        # This hook stays read-only: it only says where to go.
        # Printed only when there is single-file drift that script can act on --
        # skills and enriched findings are out of its scope, so no pointer for them.
        single_file_drift = (
            len(drifted)
            + len(rules_drifted)
            + sum(1 for f in artifact_drift if not f.startswith("skill: "))
        )
        if single_file_drift:
            print(
                "[live-drift-guard] Not all of the above is safe to overwrite. "
                "`python scripts/redeploy_drift.py` sorts it into STALE (safe) and "
                "UNPROVEN (edited live -- never written); add --apply to redeploy "
                "only the STALE part."
            )
    except Exception as e:  # never block session start
        print(f"[live-drift-guard] skipped ({type(e).__name__})", file=sys.stderr)


if __name__ == "__main__":
    main()
