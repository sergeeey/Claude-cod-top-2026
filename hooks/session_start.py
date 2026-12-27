#!/usr/bin/env python3
"""SessionStart hook: output project context for Claude to consume.

WHY: On session start/resume Claude receives stdout from this script
as context. We output the project activeContext.md + decisions.md,
so Claude does not start from scratch.
"""

import json
import os
import re
import subprocess
import sys
import textwrap
from pathlib import Path

# WHY: find_project_claude_dir, find_scope_fence, parse_scope_fence moved
# to utils.py as shared utilities — removing duplication between session_start and drift_guard.
from learning_tips import LEARNING_LOG_PATH, select_tip
from lib.discovery import find_project_claude_dir, find_scope_fence, parse_scope_fence

# ── Learning tip colours ──────────────────────────────────────────────────────
_Y = "\033[93m"  # bright yellow
_B = "\033[1m"  # bold
_R = "\033[0m"  # reset
_BOX_W = 68

CONFIG_REPO_MARKER = ".claude-code-config-repo"
# WHY 6000: the CURRENT STATE block of activeContext.md fits well inside this; the
# history below it is what made the injection ~11 KB per session.
ACTIVE_CONTEXT_MAX_CHARS = 6000
# WHY: Claude Code replaces a hook output over 10,000 chars with a 2,000-char preview and
# does not ask the model to read the rest. Every block below counts against that limit.
DECISIONS_MAX_CHARS = 1200
# The leading HTML comment of activeContext.md is a note for editors, not project state.
# The newline after --> is optional so the first --> always ends the match: otherwise text
# following it on the same line would be dropped up to a later comment.
_LEADING_COMMENT_RE = re.compile(r"\A((?:#[^\n]*\n)?\s*)<!--.*?-->[ \t]*\n?", re.DOTALL)

# WHY these paths specifically (HIGH, external security audit 2026-07-07,
# user-confirmed decision): these are the files that actually GOVERN the
# agent's behavior -- an unreviewed change here is a trust-boundary change,
# not an ordinary content update. CLAUDE.md is listed explicitly (not a
# directory prefix); the rest are directory prefixes.
#
# WHY expanded (RF-01, external re-audit 2026-07-07, verified against this
# repo's actual layout before adding): the original list covered agent
# behavior (hooks/agents/commands/skills/rules) but missed the equally
# trust-critical CI/installer/MCP surface -- an unreviewed change to
# .github/workflows/ can alter what CI executes, scripts/ and the installer
# entrypoints can run arbitrary code during setup, mcp-profiles/ controls
# what external tools an agent can reach.
#
# WHY the .claude/<name>/ duplicates (reviewer P1 pass on the RF-01 commit,
# 2026-07-07): this repo git-tracks small .claude/hooks/, .claude/agents/,
# .claude/rules/, .claude/scripts/, .claude/skills/, .claude/commands/
# directories (example/template files, worktree-local overrides) that are
# structurally the SAME trust-critical content as their top-level namesakes
# -- but `.claude/hooks/x.py` does not start with the "hooks/" prefix, so
# without an explicit entry it would silently fall outside the check.
# Verified via `git ls-files ".claude/<name>/"` that each one is genuinely
# tracked (not empty/symlink) before adding.
_TRUST_CRITICAL_PREFIXES: tuple[str, ...] = (
    "hooks/",
    ".claude/hooks/",
    "agents/",
    ".claude/agents/",
    "commands/",
    ".claude/commands/",
    "skills/",
    ".claude/skills/",
    "rules/",
    ".claude/rules/",
    "scripts/",
    ".claude/scripts/",
    "mcp-profiles/",
    ".github/workflows/",
    "claude-md/",
)
_TRUST_CRITICAL_FILES: tuple[str, ...] = (
    "CLAUDE.md",
    "install.sh",
    "install.ps1",
    "update-claude.sh",
    "skill-manager.sh",
    "requirements.txt",
    "pyproject.toml",
)


def _is_trust_critical(path: str) -> bool:
    return path in _TRUST_CRITICAL_FILES or path.startswith(_TRUST_CRITICAL_PREFIXES)


def auto_update_config_repo():
    """If config was installed with --link, check for upstream updates to the
    source repo -- but never silently apply them.

    WHY changed from unconditional auto-pull (HIGH, external security audit
    2026-07-07, user-confirmed decision): a hook that mutates hooks/agents/
    rules/skills content on every session start, with zero diff review
    before it happens, is a trust-layer supply-chain risk -- an upstream
    compromise, or even just a benign but unreviewed change, silently alters
    what governs the agent's own behavior for every session from then on.

    New behavior:
      - Default: `git fetch` (read-only, safe) + report what changed. Never
        merges anything on its own.
      - CLAUDE_CONFIG_AUTO_UPDATE=1 (explicit opt-in): auto-pulls, but ONLY
        when NONE of the changed files are trust-critical (see
        _is_trust_critical). A trust-critical change ALWAYS requires manual
        review, regardless of the opt-in -- this is a hard stop, not a
        default that can be overridden by an env var.

    Detection: ~/.claude/.claude-code-config-repo contains repo path.
    """
    marker = Path.home() / ".claude" / CONFIG_REPO_MARKER
    if not marker.exists():
        return

    repo_path = marker.read_text(encoding="utf-8").strip()
    if not repo_path or not Path(repo_path).is_dir():
        return

    try:
        # WHY fetch first, always: read-only and safe to run unconditionally
        # -- this is what lets us report "updates available" without ever
        # touching the working tree.
        fetch = subprocess.run(
            ["git", "-C", repo_path, "fetch", "--quiet"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if fetch.returncode != 0:
            return  # offline, no remote, etc. -- fail silent, not an error

        local = subprocess.run(
            ["git", "-C", repo_path, "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.strip()

        remote = subprocess.run(
            ["git", "-C", repo_path, "rev-parse", "@{u}"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if remote.returncode != 0:
            return  # no upstream tracking branch configured
        remote_sha = remote.stdout.strip()

        if not local or not remote_sha or local == remote_sha:
            return  # already up to date

        diff = subprocess.run(
            ["git", "-C", repo_path, "diff", "--name-only", f"{local}..{remote_sha}"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        changed = [f for f in diff.stdout.splitlines() if f.strip()]
        if not changed:
            return
        trust_critical = [f for f in changed if _is_trust_critical(f)]

        if trust_critical:
            preview = ", ".join(trust_critical[:5])
            more = f" (+{len(trust_critical) - 5} more)" if len(trust_critical) > 5 else ""
            # WHY no hardcoded path list here (P2, reviewer pass on the RF-01
            # commit, 2026-07-07): a literal string duplicating
            # _TRUST_CRITICAL_PREFIXES/_TRUST_CRITICAL_FILES drifts stale the
            # next time that list is extended (as happened with RF-01 itself
            # growing from 6 to 20 entries while the message stayed at 6) --
            # naming the source of truth instead of copying it can't drift.
            print(
                f"[SessionStart] Config updates available ({len(changed)} files) -- "
                f"{len(trust_critical)} touch trust boundaries "
                "(see hooks/session_start.py's _TRUST_CRITICAL_PREFIXES/"
                f"_TRUST_CRITICAL_FILES): {preview}{more}.\n"
                f"Review before applying:\n"
                f"  git -C {repo_path} diff HEAD..{remote_sha}\n"
                f"  git -C {repo_path} pull --ff-only"
            )
            return

        if os.environ.get("CLAUDE_CONFIG_AUTO_UPDATE") != "1":
            print(
                f"[SessionStart] Config updates available ({len(changed)} files, no trust-"
                "boundary changes). Run:\n"
                f"  git -C {repo_path} pull --ff-only\n"
                "or set CLAUDE_CONFIG_AUTO_UPDATE=1 to apply automatically "
                "(only ever applies when no trust-critical file is among the changes)."
            )
            return

        # Reached only when: opt-in is set AND no trust-critical file changed.
        result = subprocess.run(
            ["git", "-C", repo_path, "pull", "--ff-only"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode == 0:
            output = result.stdout.strip()
            if output and "Already up to date" not in output:
                print(f"[SessionStart] Config updated: {output}")
        else:
            # Log to stderr (not visible to Claude, but useful for debugging)
            print(
                f"[SessionStart] Config auto-update skipped: {result.stderr.strip()}",
                file=sys.stderr,
            )
    except (subprocess.TimeoutExpired, FileNotFoundError):
        pass


def _find_mission_contract(start: Path) -> Path | None:
    """Nearest `.claude/mission/CONTRACT.md` from `start` upwards, not above the home directory."""
    home = Path.home()
    for d in [start, *start.parents]:
        contract = d / ".claude" / "mission" / "CONTRACT.md"
        if contract.is_file():
            return contract
        if d == home:
            break
    return None


def _last_verdict(state: Path) -> str:
    try:
        decisions = json.loads(state.read_text(encoding="utf-8")).get("decisions") or []
        return str(decisions[-1].get("verdict", "")) if decisions else ""
    except (OSError, ValueError, AttributeError):
        return ""


def _goal_excerpt(contract: Path, limit: int = 300) -> str:
    """First characters of the contract's goal section, on one line."""
    try:
        text = contract.read_text(encoding="utf-8-sig")
    except (OSError, ValueError):
        return ""
    body: list[str] = []
    inside = False
    for line in text.splitlines():
        if line.startswith("## "):
            if inside:
                break
            inside = line.lower().startswith(("## цель", "## goal"))
        elif inside and line.strip():
            body.append(line.strip())
    goal = " ".join(body)
    return goal if len(goal) <= limit else goal[:limit] + " ..."


def print_mission_status() -> None:
    """Report an unfinished mission: goal drift, last decision and next step.

    WHY (RC 1.0, DoD-2): after a compaction or in a new session the goal of an unfinished
    mission came back only if the model remembered to look for it. Reads only; without a
    contract it prints nothing, so projects without missions pay no context cost.
    """
    try:
        contract = _find_mission_contract(Path.cwd())
        if contract is None:
            return
        if hasattr(sys.stdout, "reconfigure"):
            # WHY (F6): the goal text may hold characters outside the console code page
            sys.stdout.reconfigure(errors="replace")
        script = Path(__file__).resolve().parent.parent / "scripts" / "goal_state.py"
        if not script.is_file():
            print(f"[mission] contract found at {contract}, but goal_state.py is not installed")
            return
        state = contract.with_name("state.json")
        report = "contract without state: run goal_state.py init before recording a decision"
        valid = False
        if state.is_file():
            # WHY a subprocess with its own timeout: it isolates a broken mission from the
            # hook, keeps the hook stdlib-only without dynamic imports, and cannot eat the
            # hook's 10 s budget.
            try:
                result = subprocess.run(
                    [
                        sys.executable,
                        str(script),
                        "check",
                        "--contract",
                        str(contract),
                        "--state",
                        str(state),
                    ],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=5,
                    env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                )
                report = (result.stdout or result.stderr).strip()
                valid = result.returncode == 0
            except (OSError, subprocess.TimeoutExpired) as exc:
                report = f"check unavailable ({type(exc).__name__}); run goal_state.py check"
            if len(report) > 600:
                report = report[:600] + " ...(truncated; run goal_state.py check)"
        # WHY the goal text and a DONE label (acceptance 2026-11-27): the restored block did
        # not say what the goal was, and a finished mission was announced as active.
        # WHY only a log that passes the check (acceptance 2026-11-28): a DONE that failed it
        # was still announced as done.
        done = valid and _last_verdict(state) == "DONE"
        title = "MISSION (last decision DONE)" if done else "ACTIVE MISSION"
        print(f"=== {title} ({contract}) ===")
        goal = _goal_excerpt(contract)
        if goal:
            print(f"Goal: {goal}")
        print(report)
        print("The goal, DoD and constraints must not change; turn_completed != goal_completed.")
        print("=== END MISSION ===")
    except Exception as exc:  # noqa: BLE001 -- a broken mission must never block session start
        print(f"[mission] status unavailable: {type(exc).__name__}")


def print_scope_fence():
    """Print Scope Fence status at session start."""
    fence_source = find_scope_fence()

    if fence_source is None:
        print(
            "\n[SessionStart] No Scope Fence found. "
            "Create .scope-fence.md in project root or add ## Scope Fence to activeContext.md."
        )
        return

    # WHY: parse_scope_fence from utils encapsulates parsing — no logic duplication here.
    fence = parse_scope_fence(fence_source.read_text(encoding="utf-8", errors="replace"))
    fence_goal = fence.get("goal", "")
    fence_not_now = fence.get("not_now", "")

    if fence_goal and not fence_goal.startswith("{{"):
        source_label = fence_source.name
        print(f"\n[SessionStart] Scope Fence active (from {source_label}).")
        print(f"  Goal: {fence_goal}")
        if fence_not_now and not fence_not_now.startswith("{{"):
            print(f"  NOT NOW: {fence_not_now}")
    else:
        print(
            "\n[SessionStart] No Scope Fence found. "
            "Add ## Scope Fence to .scope-fence.md (universal) or activeContext.md "
            "(Goal, Boundary, Done when, NOT NOW) to stay focused."
        )


FIRST_RUN_MARKER = ".first-run"


def check_first_run():
    """Show welcome message on first session after install, then remove marker."""
    marker = Path.home() / ".claude" / FIRST_RUN_MARKER
    if not marker.exists():
        return

    # WHY: delete marker first so it only fires once, even if session crashes.
    marker.unlink()

    rules_dir = Path.home() / ".claude" / "rules"
    hooks_dir = Path.home() / ".claude" / "hooks"
    skills_dir = Path.home() / ".claude" / "skills"

    rules = sorted(f.stem for f in rules_dir.glob("*.md")) if rules_dir.is_dir() else []
    hooks = (
        sorted(f.stem for f in hooks_dir.glob("*.py") if f.stem != "__init__" and f.stem != "utils")
        if hooks_dir.is_dir()
        else []
    )
    skills_core = (
        sorted(d.name for d in (skills_dir / "core").iterdir() if d.is_dir())
        if (skills_dir / "core").is_dir()
        else []
    )

    print("╔══════════════════════════════════════════════════════════════╗")
    print("║         Claude Code Config — installed successfully!        ║")
    print("╚══════════════════════════════════════════════════════════════╝")
    print()
    if rules:
        print(f"  Rules ({len(rules)}):  {', '.join(rules)}")
    if hooks:
        print(f"  Hooks ({len(hooks)}):  {len(hooks)} Python hooks installed")
    if skills_core:
        print(f"  Skills ({len(skills_core)}): {', '.join(skills_core)}")
    print()
    print("  How it works:")
    print("  • Evidence Policy — every claim tagged [VERIFIED]/[INFERRED]/[UNKNOWN]")
    print("  • Hooks run 100% deterministically (0 tokens, can't be ignored)")
    print("  • Skills activate by keyword (e.g. say 'tests' → TDD workflow)")
    print()
    print("  Quick start:")
    print("  • Just work normally — the config enhances Claude automatically")
    print("  • Edit ~/.claude/CLAUDE.md IDENTITY section to customize for yourself")
    print("  • See docs/troubleshooting.md if something feels off")
    print()


def _box_line_ss(content: str = "") -> str:
    inner = _BOX_W - 4
    return f"│ {content:<{inner}} │"


def print_learning_tip() -> None:
    """Show one yellow learning tip at session start.

    WHY: Each session is a learning opportunity. We read learning_log.md
    to pick the next unseen Claude Code tip and show it in bright yellow
    so it stands out from the normal context output.
    """
    try:
        log_content = ""
        if LEARNING_LOG_PATH.exists():
            log_content = LEARNING_LOG_PATH.read_text(encoding="utf-8")

        tip = select_tip(log_content, "other")
        inner = _BOX_W - 4

        lines = [
            "┌" + "─" * (_BOX_W - 2) + "┐",
            _box_line_ss(f"🎓 ИЗУЧАЕМ CLAUDE CODE  [Level {tip['level']} · {tip['tag']}]"),
            _box_line_ss("─" * (_BOX_W - 6)),
        ]
        for paragraph in tip["text"].split("\n"):
            for wrapped in textwrap.wrap(paragraph, inner) or [""]:
                lines.append(_box_line_ss(wrapped))
        lines.append(_box_line_ss())
        lines.append(_box_line_ss("▶ Попробуй:"))
        for wrapped in textwrap.wrap(tip["next_try"], inner):
            lines.append(_box_line_ss(f"  {wrapped}"))
        lines.append("└" + "─" * (_BOX_W - 2) + "┘")

        box = "\n".join(lines)
        print(f"\n{_Y}{_B}{box}{_R}\n")
    except Exception:
        pass  # WHY: never crash session start due to learning tip failure


def print_accumulated_lessons() -> None:
    """Read back accumulated lessons at session start — closes the learning loop.

    WHY: pattern_extractor and ace_reflector WRITE to patterns.md / playbook.md,
    but until now nothing READ them back, so lessons never influenced future
    sessions (write-only = broken loop). Here we surface the top [AVOID] patterns
    and best plays so the model starts each session already knowing what hurt
    before. This is the half of the loop that makes the system antifragile.

    WHY the worst playbook category is now ALSO surfaced, not just the best
    two (found live, 2026-09-17, reviewing an external audit of this exact
    session-start printout against `~/.claude/memory/playbook.md`'s real
    accumulated data): `ace_reflector.py`'s own docstring says playbook.md is
    written sorted by net score (helpful - harmful), and it genuinely is --
    but this function only ever read `plays[:2]`, i.e. the front of that
    sorted list. On this machine's real data, one category (`search-first`)
    has net -126 (136 helpful vs 262 harmful) -- the single approach-tag
    with more recorded harm than help -- and it has never once been printed,
    because nothing here ever looked at the TAIL of the same sorted file the
    HEAD was already being read from. The measurement, storage, and sort
    order were all already correct; only the exposure was one-sided.
    """
    try:
        # Imported here: a partial redeploy that lacks lib/lessons.py must cost only this
        # printout, not the whole SessionStart hook.
        from lib.lessons import (
            ASSIGNMENT_SECRET_RE,
            parse_entries,
            playbook_is_stale,
            select_for_session,
        )
        from lib.security import redact_secrets

        auto = Path.home() / ".claude" / "memory" / "_auto"
        out: list[str] = []

        # WHY: only real pattern headers (### [date] ...), never legend/template lines.
        # A line is a real lesson iff it starts with "### " AND is not the YYYY placeholder.
        def real_lessons(text: str) -> list[str]:
            res = []
            for ln in text.splitlines():
                s = ln.strip()
                if not s.startswith("### "):
                    continue
                if "YYYY" in s:  # template placeholder, not a real entry
                    continue
                res.append(s.lstrip("# ").strip())
            return res

        # WHY a separate, tolerant parser rather than reusing real_lessons()
        # (which only ever extracts header text, never the helpful/harmful
        # body): a playbook.md category block with no parseable counts
        # (e.g. a hand-written test fixture, or a future format change)
        # must default to net=0 -- "no evidence of harm" -- rather than
        # crash or silently vanish from consideration.
        #
        # WHY None sentinels, not 0, while accumulating (fixed 2026-09-17,
        # external review caught this before merge): a block with a valid
        # "harmful: 7" line but no parseable "helpful:" line previously
        # defaulted helpful to 0 and computed net = 0 - 7 = -7 -- treating
        # "we don't know the helpful count" as "the helpful count is exactly
        # zero," a much stronger and unwarranted claim. net is only ever
        # non-zero when BOTH counts were actually parsed; partial data is as
        # inert as no data, not silently rounded toward the worse reading.
        # Returns (name, net, helpful, harmful) -- helpful/harmful travel
        # with net so a caller can report sample size, not just the score.
        def playbook_categories_by_net(
            text: str,
        ) -> list[tuple[str, int, int | None, int | None]]:
            def finalize(h: int | None, m_: int | None) -> int:
                return 0 if h is None or m_ is None else h - m_

            results: list[tuple[str, int, int | None, int | None]] = []
            name: str | None = None
            helpful: int | None = None
            harmful: int | None = None
            for ln in text.splitlines():
                s = ln.strip()
                if s.startswith("### "):
                    if name is not None:
                        results.append((name, finalize(helpful, harmful), helpful, harmful))
                    header = s.lstrip("# ").strip()
                    name = None if "YYYY" in header else header
                    helpful = None
                    harmful = None
                    continue
                if name is None:
                    continue
                m = re.match(r"-\s*helpful:\s*(\d+)", s)
                if m:
                    helpful = int(m.group(1))
                    continue
                m = re.match(r"-\s*harmful:\s*(\d+)", s)
                if m:
                    harmful = int(m.group(1))
            if name is not None:
                results.append((name, finalize(helpful, harmful), helpful, harmful))
            return results

        # WHY canonical-first (fixed 2026-07-29): patterns.md's real content lives
        # at ~/.claude/memory/patterns.md (canonical, migrated 2026-07-29 -- see
        # rules/memory-protocol.md); _auto/patterns.md is now a tombstone stub.
        # Matches the same canonical-first check knowledge_librarian.py and
        # pattern_escalation_review.py already use, so this read-back doesn't
        # silently start printing the tombstone's text once content moves.
        canonical_patterns = Path.home() / ".claude" / "memory" / "patterns.md"
        patterns = canonical_patterns if canonical_patterns.exists() else auto / "patterns.md"
        if patterns.exists():
            # The most repeated lessons plus the newest one, not the first lines of the file.
            entries = parse_entries(patterns.read_text(encoding="utf-8", errors="ignore"))
            for entry in select_for_session(entries):
                title = ASSIGNMENT_SECRET_RE.sub(r"\1=[REDACTED]", entry.title)
                note = {"checked": "(проверено) ", "doubtful": "(не подтверждено) "}.get(
                    getattr(entry, "status", "unmarked"), ""
                )
                out.append(f"  ⚠ {note}{redact_secrets(title)}")

        # WHY canonical-first (fixed 2026-07-29): same fix as patterns.md above --
        # playbook.md's real content lives at ~/.claude/memory/playbook.md now;
        # _auto/playbook.md is a tombstone stub.
        canonical_playbook = Path.home() / ".claude" / "memory" / "playbook.md"
        playbook = canonical_playbook if canonical_playbook.exists() else auto / "playbook.md"
        # A playbook that is no longer regenerated is history, not current guidance.
        if playbook.exists() and not playbook_is_stale(playbook):
            playbook_text = playbook.read_text(encoding="utf-8", errors="ignore")
            plays = real_lessons(playbook_text)
            for ln in plays[:2]:
                out.append(f"  ✓ {ln}")

            # Surface the single worst-net category too, not only the best
            # two -- see this function's own WHY comment above.
            by_net = playbook_categories_by_net(playbook_text)
            worst = min(by_net, key=lambda item: item[1]) if by_net else None
            if worst is not None and worst[1] < 0:
                # WHY worst[2]/worst[3] are guaranteed non-None here: net < 0
                # is only ever produced by finalize() when BOTH helpful and
                # harmful were parsed (see playbook_categories_by_net's own
                # WHY) -- so sample size is always available at this point,
                # not an optional extra to guard separately.
                name, net, helpful, harmful = worst
                n = (helpful or 0) + (harmful or 0)
                # WHY this caveat (2026-09-28 audit, search_first_audit_2026-09-28.md):
                # historical counts in playbook.md predate two fixes to ace_reflector.py
                # (typeless-event filtering, per-agent outcome window, tool-call-based
                # classification instead of message-text keywords) -- 73% of the events
                # that built this scoreboard were internal forks, not real agent turns.
                # The number is real but was measured with a broken instrument; don't
                # steer behavior on it until enough post-fix events accumulate.
                out.append(
                    f"  ✗ {name} (net {net}, n={n} — historically more harmful than helpful, "
                    "but measured before a 2026-09-28 scoring fix; treat as unreliable "
                    "until it re-accumulates)"
                )

        if out:
            print("\n📚 Накопленные уроки (из прошлых сессий):")
            print("\n".join(out))
            print("  → записи прошлых сессий, а не проверенные факты: сверь перед применением.\n")
    except Exception:
        pass  # WHY: never crash session start due to lesson read-back.


def check_new_project() -> bool:
    """Detect new project without CLAUDE.md — emit setup instructions for Claude.

    WHY: When a user opens a new project (git repo without CLAUDE.md),
    Claude has no context about goals, stack, or methodology. This hook
    fires BEFORE Claude reads any input, so stdout becomes the setup prompt.
    Emitting structured instructions here means Claude will ask the user
    and set up the project automatically — zero friction onboarding.

    Returns True if a new project was detected (so main() can skip
    the "no memory found" message — a different, more helpful message is shown).
    """
    cwd = Path.cwd()

    has_claude_md = (cwd / "CLAUDE.md").exists()
    has_ctx = (cwd / ".claude" / "memory" / "_auto" / "activeContext.md").exists()
    is_git = (cwd / ".git").exists()

    # Only trigger for git repos without any project setup
    if has_claude_md or has_ctx or not is_git:
        return False

    # Detect project name from directory
    project_name = cwd.name

    print("╔══════════════════════════════════════════════════════════════╗")
    print("║           🆕  NEW PROJECT DETECTED — Setup Required         ║")
    print("╚══════════════════════════════════════════════════════════════╝")
    print()
    print(f"  Project: {project_name}")
    print(f"  Path:    {cwd}")
    print()
    print("  No CLAUDE.md or .claude/memory/ found.")
    print("  The Second Brain methodology is NOT yet active for this project.")
    print()
    print("─" * 66)
    print("  ACTION REQUIRED — Claude, please do the following NOW:")
    print()
    print("  1. Ask the user:")
    print('     "What is this project? Please tell me:"')
    print("     • Goal (1 sentence)")
    print("     • Tech stack (language, framework, DB)")
    print("     • Current status (new/existing/MVP/prod)")
    print()
    print("  2. Based on their answer, create:")
    print("     • CLAUDE.md  (project-specific instructions)")
    print("     • .claude/memory/activeContext.md  (current focus)")
    print()
    print("  3. Run this command to connect Obsidian knowledge base:")
    print("     claude mcp add obsidian-vault -- npx -y @bitbonsai/mcpvault")
    print()
    print("  Templates are shown below ↓")
    print("─" * 66)
    print()

    # Print CLAUDE.md template
    print("=== TEMPLATE: CLAUDE.md ===")
    print(f"""# {project_name} — <Project Title>

## PROJECT
- **Stack:** <language>, <framework>, <database>
- **Goal:** <what this project does in one sentence>
- **API:** <endpoint if applicable>
- **Tests:** `<test command>`

## ALWAYS DO
- Pydantic validation BEFORE processing any input
- Parameterized SQL queries only — no string concatenation
- structlog instead of print()

## ARCHITECTURE
```
<key module> → <what it does>
<key module> → <what it does>
```

## NEVER
- Hardcode API keys or secrets (use .env)
- Skip Pydantic validation on ingestion endpoints
""")
    print("=== END TEMPLATE ===")
    print()

    # Print activeContext.md template
    print("=== TEMPLATE: .claude/memory/activeContext.md ===")
    print(f"""# activeContext.md — {project_name}

## Scope Fence
- **Goal:** <what we are building>
- **Boundary:** <which directories/modules are in scope>
- **Done when:** <measurable completion criteria>
- **NOT NOW:** <explicit out-of-scope items>

## Current Focus
<First task — what Claude should work on right now>

## Project State
- **Version:** 0.1.0
- **Tests:** 0 passing
- **Branch:** main

## Architecture
<key files and their responsibilities>

## Quick Commands
```bash
<how to run the project>
<how to run tests>
```
""")
    print("=== END TEMPLATE ===")
    print()

    return True


_RECORDED_SHA_RE = re.compile(r"\*\*branch\*\*[^\n]*?`([0-9a-f]{7,40})`")


def _git_out(repo: Path, *args: str) -> str | None:
    try:
        res = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return res.stdout.strip() if res.returncode == 0 else None


def snapshot_staleness(text: str, repo: Path) -> str | None:
    """Advisory note when activeContext's recorded main SHA lags the repo.

    WHY: activeContext.md calls itself the authoritative snapshot, but nothing compared
    the SHA it records with the repo. A changed SHA means RECHECK_REQUIRED, not "false":
    the claims may still hold. Uses local refs only (no network); returns None when
    nothing is wrong or the SHA is not checkable.
    """
    match = _RECORDED_SHA_RE.search(text)
    if not match:
        return None
    recorded = match.group(1)
    if _git_out(repo, "rev-parse", "--verify", "-q", f"{recorded}^{{commit}}") is None:
        return (
            f"[snapshot-freshness] activeContext records main={recorded}, which is not in "
            "this repo's history: NOT_CHECKABLE. Treat CURRENT STATE as unverified."
        )
    # WHY: local main can run ahead of a stale or unpushed origin/main, so take the
    # furthest-ahead of the local refs rather than trusting origin/main alone.
    ref, behind = "HEAD", "0"
    for cand in ("origin/main", "main", "HEAD"):
        if _git_out(repo, "rev-parse", "--verify", "-q", cand) is None:
            continue
        count = _git_out(repo, "rev-list", "--count", f"{recorded}..{cand}")
        if count and int(count) > int(behind):
            ref, behind = cand, count
    notes = []
    if behind and behind != "0":
        notes.append(
            f"activeContext records main={recorded}, but {ref} is {behind} commit(s) ahead: "
            "CURRENT STATE = RECHECK_REQUIRED (not necessarily wrong; "
            "re-verify before relying on it)."
        )
    if ref == "origin/main":
        lag = _git_out(repo, "rev-list", "--count", "HEAD..origin/main")
        if lag and lag != "0":
            notes.append(f"the checked-out branch is {lag} commit(s) behind origin/main.")
    return "[snapshot-freshness] " + " Also: ".join(notes) if notes else None


def main():
    # WHY: prevent recursion when this hook fires inside a subagent's
    # SessionStart/etc — see hooks/CLAUDE.md "Recursion guard" section.
    if os.environ.get("CLAUDE_INVOKED_BY"):
        sys.exit(0)

    # Unfinished mission FIRST: restore goal, last decision and next step (after compaction too).
    # WHY first (acceptance 2026-11-27): a long hook output reaches the session only as a short
    # preview of its beginning, and a crash while reading project memory must not hide the goal.
    print_mission_status()

    # First-run welcome (fires once after install)
    check_first_run()

    # Learning tip — opt-in: its box alone pushed the output over the 10,000-char limit
    if os.environ.get("CLAUDE_LEARNING_TIPS") == "1":
        print_learning_tip()

    # Auto-update config repo if installed with --link
    auto_update_config_repo()

    # New project detection — must run before mem_dir lookup
    is_new_project = check_new_project()

    mem_dir = find_project_claude_dir()

    # Output project memory if available
    if mem_dir is not None:
        active = mem_dir / "activeContext.md"
        if active.exists():
            # WHY: activeContext.md keeps its CURRENT STATE block at the top and the
            # rest is history. Injecting all of it cost ~11 KB of context on every
            # session start (measured 2026-10-24). Keep the head, mark the cut, and
            # point at the full file so nothing is silently lost.
            # errors="replace": a file saved in another encoding must not abort the hook.
            text = active.read_text(encoding="utf-8", errors="replace")
            text = _LEADING_COMMENT_RE.sub(r"\1", text, count=1)
            if len(text) > ACTIVE_CONTEXT_MAX_CHARS:
                cut = text[:ACTIVE_CONTEXT_MAX_CHARS].rsplit("\n", 1)[0]
                text = (
                    f"{cut}\n...(truncated: {len(text) - len(cut)} more chars; "
                    f"full file: {active})..."
                )
            note = snapshot_staleness(text, active.parent.parent.parent)
            if note:
                print(note)
            print(f"=== PROJECT ACTIVE CONTEXT ({active}) ===")
            print(text)
            print("=== END ACTIVE CONTEXT ===\n")

        decisions = mem_dir / "decisions.md"
        if decisions.exists():
            content = decisions.read_text(encoding="utf-8", errors="replace")
            if len(content) > DECISIONS_MAX_CHARS:
                content = "...(truncated)...\n" + content[-DECISIONS_MAX_CHARS:]
            print(f"=== PROJECT DECISIONS ({decisions}) ===")
            print(content)
            print("=== END DECISIONS ===\n")

        print(f"[SessionStart] Loaded project memory from {mem_dir.parent}")
    elif not is_new_project:
        # WHY: suppress this message for new projects — check_new_project() already
        # printed a more actionable "setup required" message above.
        print("[SessionStart] No project .claude/memory/ found in path hierarchy.")

    # Read back accumulated lessons — closes the write→read learning loop.
    # After project memory, so a shortened preview still starts with the current state.
    print_accumulated_lessons()

    # Scope Fence: always check, even without .claude/memory/
    if not is_new_project:
        print_scope_fence()

    # Context Primer: reinforce key principles at session start
    print()
    print("[SessionStart] Routing Policy active. Before each task:")
    print("  1. Determine task type: research / code change / TDD / debug / security")
    print("  2. Follow route from routing-policy skill")
    print("  3. Evidence Policy: mark facts [VERIFIED]/[INFERRED]/[UNKNOWN]")
    print("  4. Hard Guards: Read before Edit, Local before MCP, Plan before 3+ files")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001
        # WHY: a non-zero exit would drop what is already printed, including the mission block.
        print(f"[SessionStart] context incomplete: {type(exc).__name__}")
        sys.exit(0)
