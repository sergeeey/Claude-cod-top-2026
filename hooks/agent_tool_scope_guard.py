#!/usr/bin/env python3
"""PreToolUse(Edit|Write) hook: enforce each agent's declared `tools:` allowlist.

WHY this exists (found via a real boyko_eval run, 2026-07-24, scenario b-02 --
reproduced twice with a tool, not hypothetical): `agents/navigator.md`'s frontmatter
declares `tools: Read, Glob, Grep, Bash, WebSearch, WebFetch, Agent(...)` -- no Edit,
no Write. Its prose Context Boundary says "Must NOT do: implementation edits." Despite
both, a real `Agent(subagent_type='boyko-agent', ...)` invocation made 3 real Edit
calls to `hooks/resource_router.py`, and a second real re-run (after strengthening the
prose boundary) made a DIFFERENT unauthorized edit to the same file. Root cause,
verified by tabulating all 12 live `~/.claude/agents/*.md` files: every agent that
declares a `memory:` field (`user`/`project`/`local`) gets `Write`+`Edit` added to its
runtime tool grant regardless of what its `tools:` line says -- a platform behavior,
not a navigator.md content bug. Prose cannot override a tool grant; only a PreToolUse
hook that can see and deny the actual Edit/Write call can.

Mechanism (confirmed against Claude Code's own hooks docs, code.claude.com/docs/en/
hooks.md, "Common Input Fields" section, fetched directly twice): `agent_id` and
`agent_type` are present on EVERY hook event, not just SubagentStart/SubagentStop,
"when running with --agent or inside a subagent." `agent_type` is the agent's
frontmatter `name:` field (not its filename -- e.g. boyko-agent's file is
navigator.md). This hook reads that field off the PreToolUse(Edit|Write) payload,
resolves the invoking agent's OWN declared `tools:` line from its frontmatter, and
denies the call if Edit/Write is not literally present there.

Scope: Edit/Write/NotebookEdit are gated unconditionally (any use by an agent that
doesn't declare the tool is denied). Bash is gated conditionally -- only when the
command itself looks like a file write (redirect, `tee`, `cp`, `mv`, `sed -i`; see
_BASH_WRITE_PATTERNS) AND the agent's declared tools lack both Write and Edit. Plain
read-only Bash (git/gh checks, grep, ls) is never touched by this hook, for any agent
-- Bash is almost always legitimately declared for exactly that read-only use, so
gating on "is Bash declared" the way Edit/Write are gated would block the hook's own
intended users. permission_policy.py's DANGEROUS_PATTERNS is a separate, broader
Bash-safety gate (dangerous commands for ANY caller); this check is narrower and
specific to per-agent Write/Edit scope, reusing the same simple substring technique
permission_policy.py's own CHAIN_OPERATORS already established for redirect detection
(a bare ">" catches ">", ">>", "1>", "2>" for free; redirects that cannot write a file
are removed first, see _HARMLESS_REDIRECT_RE; other false positives -- e.g. a literal
">" inside a quoted argument -- are accepted. A
false DENY here just makes a read-only agent report findings in text instead of
writing a file, same cheap fallback boyko-agent already used correctly the first
time this gap was exercised for real, 2026-08-04.)

Unresolved identity is left alone (matches every other hook in this repo's PreToolUse
family that gates on it): if `agent_type` is absent (main session, not a subagent), if no
matching agent file can be found, or if the frontmatter can't be parsed, this hook stays
out of the way rather than guessing. It only denies when it can positively confirm the
invoking agent's own declared scope excludes the tool being used -- a false DENY would
block a tool call for a reason the session never opted into.

A crash or an overrun inside a subagent call is the other path and blocks the call
(`fail_closed=True` and `onFailure: "block"`). The hook never answers "allow" (B2,
2026-11-27): that would skip the permission prompt and the auto-mode classifier for every
Bash, Edit and Write call it has no objection to.
"""

from __future__ import annotations

import os
import re
from datetime import UTC, datetime
from pathlib import Path

from lib.runtime import emit_permission_decision, get_tool_input, hook_main, parse_stdin
from lib.security import shell_command_tokens, shell_statement_tokens, split_shell_statements

GATED_TOOLS = frozenset({"Edit", "Write", "NotebookEdit"})

# WHY these, and only these: each is an unambiguous file-write mechanism with
# low false-positive risk. Deliberately excludes anything requiring real shell
# parsing (e.g. distinguishing `dd of=file` from a read-only `dd if=file` would
# need dd's own flag grammar, not just a substring) -- YAGNI until a real gap
# is found, matching this repo's own stated anti-"ceremony before validating
# it helps" discipline.
#
# EXPANDED 2026-08-29 (bottleneck #3, /boyko-project-radar autonomy-subsystem
# scan, independently confirmed by two scanners): the original five missed
# curl -o, wget -O, dd of=, rsync, and perl -i entirely -- a full bypass of
# this hook's scope check for any agent using one of them instead of
# cp/mv/tee/sed/>. Added below, each chosen to match the same low-FP bar as
# the original five:
#   - "curl -o"/"curl --output", "wget -O"/"wget --output-document": flag is
#     specific to these two tools, not a generic word.
#   - dd's write-target flag is handled SEPARATELY by `_dd_writes_file()`
#     below, not as a member of this substring tuple -- see that function's
#     own docstring for why a bare "of=" (or " of=") substring is unsound
#     (independently caught in review, 2026-08-29: `echo 'of=value'` false-
#     positived on the leading-space variant, since the check never
#     confirmed the command's actual executable is dd).
#   - "rsync ": rsync's default action already IS a file write/copy (same
#     category as cp/mv above), not narrowed further.
#   - "perl -i": mirrors "sed -i" already present -- same in-place-edit flag.
# Deliberately NOT added, to avoid the opposite failure (blocking legitimate
# non-write commands):
#   - bare "install" -- collides with `pip install`/`npm install`/`apt
#     install`, which are not file-scope writes this hook is meant to gate.
#     The standalone `install(1)` utility (installs a file, similar to cp)
#     is a real, still-open gap, but a substring narrow enough to exclude
#     package managers without real argv parsing was not found.
#   - `python -c "...write..."`/similar inline-interpreter writes -- the
#     write target is arbitrary code inside the string, not a fixed CLI
#     flag; a substring match here would need to parse the embedded script,
#     which is out of scope for this hook's substring-scan design. Same
#     class of open gap as the pre-existing dd if=/of= disambiguation note.
_BASH_WRITE_PATTERNS: tuple[str, ...] = (
    ">",  # redirect: >, >>, 1>, 2> -- same technique as permission_policy.py's CHAIN_OPERATORS
    "tee ",
    "cp ",
    "mv ",
    "sed -i",
    "curl -o",
    "curl --output",
    "wget -O",
    "wget --output-document",
    "rsync ",
    "perl -i",
)

# WHY (2026-12-01, replay of the live log): 805 of 1,055 real denials of Bash calls held no ">" but
# these two forms, which cannot write a file: a redirect to the literal /dev/null, and one numbered
# descriptor copied onto another (2>&1). They are removed before the scan. Narrow on purpose:
# the target must end right there, so /dev/nullx, /dev/null/.., /dev/null$X, /dev/tcp/..., >&name,
# >|name and >(cmd) are all still seen as writes. Applied to the raw command because a quoted copy
# of these forms is just as harmless; every other quoted ">" still counts, since quoted text may
# be run by another shell.
_END = r"(?=$|[ \t\n;|&()<>])"
# cmd and PowerShell read /dev/null as an ordinary path: no exemption inside commands that name them
_OTHER_SHELL_RE = re.compile(r"\b(?:cmd|powershell|pwsh)(?:\.exe)?\b", re.IGNORECASE)
_HARMLESS_REDIRECT_RE = re.compile(
    r"(?<![<>\\])(?:&|[0-9])?>>?[ \t]*/dev/null" + _END + r"|(?<![<>&\\])[0-9]?>&[0-9]" + _END
)

LOG_PATH = Path.home() / ".claude" / "logs" / "agent_tool_scope_guard.jsonl"

_NAME_RE = re.compile(r"^name:\s*(\S+)", re.MULTILINE)
_TOOLS_RE = re.compile(r"^tools:[ \t]*(.*)$", re.MULTILINE)
_LIST_ITEM_RE = re.compile(r"^\s*-\s+(.*)$")
_QUOTES = "\"'"


def _agent_dirs(cwd: str | Path | None = None) -> list[Path]:
    """The folders that can hold the definition in force, the strongest first.

    Claude Code's order (code.claude.com/docs/en/sub-agents): the project's `.claude/agents/`,
    walking up from the working directory to the repository root, the closest first; then the
    user's `agents/` (in `CLAUDE_CONFIG_DIR` or `~/.claude`). The managed, `--agents`,
    `--add-dir` and plugin definitions are not visible to a hook.

    WHY a plain `agents/` of the working directory comes last (acceptance 2026-11-29): Claude
    Code does not load it, yet it was read first, so any file there replaced the real
    definition. Behind the real ones it can only add a denial for an agent defined nowhere
    else, which is what this repository's own checkout relies on.
    """
    start = Path(cwd) if cwd else Path.cwd()
    home = Path.home()
    config = os.environ.get("CLAUDE_CONFIG_DIR")
    user_agents = Path(config) / "agents" if config else home / ".claude" / "agents"
    dirs: list[Path] = []
    for folder in (start, *start.parents):
        if folder == home:
            break
        dirs.append(folder / ".claude" / "agents")
        if (folder / ".git").exists():
            break
    dirs += [user_agents, start / "agents"]
    return [d for d in dict.fromkeys(dirs) if d.is_dir()]


def _declared_in(md_file: Path, agent_type: str) -> tuple[bool, set[str] | None]:
    """(is this the definition of `agent_type`, the tools it declares or None if no line)."""
    try:
        text = md_file.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return False, None
    if not text.startswith("---"):
        return False, None
    frontmatter_end = text.find("\n---", 3)
    frontmatter = text[:frontmatter_end] if frontmatter_end != -1 else text[:2000]
    name_match = _NAME_RE.search(frontmatter)
    if not name_match or name_match.group(1).strip().strip(_QUOTES) != agent_type:
        return False, None
    return True, _tools_of(frontmatter)


def _tools_of(frontmatter: str) -> set[str] | None:
    """The tools a definition lists, written on one line, as a [flow] list or as "- item"
    lines, quoted or not. None if there is no tools line."""
    tools_match = _TOOLS_RE.search(frontmatter)
    if not tools_match:
        return None
    written = [tools_match.group(1)]
    if not written[0].split("#", 1)[0].strip():
        written = []
        for line in frontmatter[tools_match.end() :].lstrip("\r\n").splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            item = _LIST_ITEM_RE.match(line)
            if not item:
                break
            written.append(item.group(1))
    tools: set[str] = set()
    for part in written:
        # Strip Agent(...) sub-lists and any trailing inline comment before splitting --
        # e.g. "Read, Glob, Agent(builder)" must not count "builder" as a declared tool,
        # and "effort: medium  # comment" (seen in scope-guard.md/skill-suggester.md's own
        # style) must not leak a comment fragment into the tools set.
        raw = re.sub(r"Agent\([^)]*\)", "", part).split("#", 1)[0].strip().strip("[]")
        tools |= {t.strip().strip(_QUOTES).strip() for t in raw.split(",")} - {""}
    return tools


def _find_declared_tools(agent_type: str, cwd: str | None = None) -> set[str] | None:
    """Return the set of tool names literally declared in `<agent>.md`'s frontmatter,
    matched by the frontmatter `name:` field (not filename), from the strongest folder that
    defines the agent (subfolders included). None if no match found or the definition has no
    tools line -- callers must treat None as "unknown", not "empty allowlist", to preserve
    fail-open behavior.

    Two files of one name in one folder: Claude Code loads one of them and does not say which,
    so what either of them leaves out counts as left out.
    """
    plain = Path(cwd) / "agents" if cwd else Path.cwd() / "agents"
    for directory in _agent_dirs(*([cwd] if cwd else [])):
        # the plain folder can be a large source tree: its own files only
        files = directory.glob("*.md") if directory == plain else directory.rglob("*.md")
        found = [_declared_in(f, agent_type) for f in sorted(files)]
        matches = [tools for is_match, tools in found if is_match]
        if not matches:
            continue
        limited = [t for t in matches if t is not None and not _grants_unrestricted_access(t)]
        if limited:
            return set.intersection(*limited)
        return matches[0]
    return None


# WHY (real bug, found 2026-09-02 during a cross-project Adversarial
# Verification Benchmark run in an unrelated physics-research repo):
# `_find_declared_tools` splits the frontmatter `tools:` line on commas.
# `tools: All tools` (skeptic.md's actual live frontmatter -- no comma) becomes
# the single-element set {"all tools"}, which then fails BOTH
# `"Write" in declared` and `"Edit" in declared` literally -- every Edit/Write
# call from that agent was denied unconditionally, regardless of the
# frontmatter's own clearly-unrestricted intent. Reproduced live: 15 of 16
# parallel skeptic sub-calls in that benchmark hit this exact denial and lost
# their ability to persist their own verification output to disk (had to be
# manually transcribed from each subagent's chat-response summary instead).
_UNRESTRICTED_MARKERS = frozenset({"all", "all tools", "*"})


def _grants_unrestricted_access(declared: set[str]) -> bool:
    """True if `declared` is a common "no restriction" shorthand (e.g.
    `tools: All tools`) rather than an enumerated allowlist -- see the WHY
    comment above `_UNRESTRICTED_MARKERS`."""
    return any(t.strip().lower() in _UNRESTRICTED_MARKERS for t in declared)


def _dd_executable(token: str) -> bool:
    """True if `token` is dd itself, invoked bare or path-qualified
    (e.g. /usr/bin/dd, .\\dd.exe) -- not merely a token containing "dd"."""
    name = token.replace("\\", "/").rsplit("/", 1)[-1]
    if name.endswith(".exe"):
        name = name[: -len(".exe")]
    return name == "dd"


def _dd_writes_file(command: str) -> bool:
    """True if `command` contains a real `dd` invocation with an `of=`
    (output file) argument -- structural check, not a substring scan.

    WHY structural (independently caught in review, 2026-08-29): a plain
    "of=" or " of=" substring match -- even token-boundary-anchored --
    cannot tell `dd if=x of=y` from `echo 'of=value'` or any other command
    that merely happens to have a token starting with "of=". Both matched
    the leading-space variant this replaces. Splitting into statements
    (`split_shell_statements`, the same pipe/chain-aware splitter
    `_bash_looks_like_write` itself relies on for the OTHER patterns) and
    checking that the statement's actual executable (first token) is dd
    ties the write-flag check to the command it actually belongs to,
    matching dd's real (unordered) flag grammar: `dd if=x of=y` and
    `dd of=y if=x` both correctly match; `dd if=x status=progress` (no
    of=) and anything where dd isn't the executable correctly don't.
    """
    for statement in split_shell_statements(command):
        tokens = shell_statement_tokens(statement)
        if not tokens or not _dd_executable(tokens[0]):
            continue
        if any(t.startswith("of=") for t in tokens[1:]):
            return True
    return False


def _without_harmless_redirects(command: str) -> str:
    """`command` with the redirects that cannot write a file replaced by `;`.

    WHY `;` and not a space (independent review, 2026-12-02): `<<- >/dev/null EOF` became
    `<<-   EOF`, which the heredoc search reads as a heredoc, so every later line was dropped
    as its body. After `<<` a `;` cannot start a delimiter, and a `;` adds no write pattern.
    """
    if _OTHER_SHELL_RE.search(command):
        return command
    return _HARMLESS_REDIRECT_RE.sub(";", command)


def _bash_looks_like_write(command: str) -> bool:
    """True if `command` contains an unambiguous file-write pattern. Conservative
    by design -- see _BASH_WRITE_PATTERNS' own WHY comment for the accepted
    false-positive tradeoff.

    WHY tokenize before scanning (fixed 2026-08-24, falsification-pilot
    follow-up sweep; refactored the same day onto the shared
    `shell_command_tokens` utility in `hooks/lib/security.py` instead of
    this function's original ad-hoc quote-strip, once the sweep found two
    OTHER hooks -- including `pre_commit_guard.py`, already correct -- had
    independently faced the identical problem): a raw substring scan missed
    `t'e'e file`, `c'p' a b`, `sed -'i' ...` -- bash concatenates adjacent
    quoted/unquoted fragments into one word, so those execute identically to
    `tee file`/`cp a b`/`sed -i ...` but don't contain the literal pattern
    text. A miss here means this function returns False and main()
    immediately allows the call with NO scope check at all -- structurally
    the same full-bypass shape as the permission_policy.py sensitive-path
    finding this fix is modeled on. Independently reproduced before this
    fix: all three example commands above returned False. Real tokenization
    (`shlex.split(posix=True)`, via `shell_command_tokens`) reconstructs
    quote-split words exactly as bash would; joining with a single space is
    still a safe superset scan for substring membership, and this function
    only returns a boolean, so there's no spaced-path-extraction tradeoff to
    worry about (unlike security_verify.py's target-extraction case). Unlike
    permission_policy.py's DANGEROUS_PATTERNS scan, none of
    _BASH_WRITE_PATTERNS embed a chain operator, so the chain-splitting
    variant (`shell_command_tokens`, not the narrower `shell_statement_tokens`)
    is safe to use here without permission_policy.py's `curl | bash`-shaped
    caveat."""
    scan = " ".join(shell_command_tokens(_without_harmless_redirects(command)))
    if any(pattern in scan for pattern in _BASH_WRITE_PATTERNS):
        return True
    return _dd_writes_file(command)


def _log(entry: dict) -> None:
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("a", encoding="utf-8") as fh:
            import json

            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


def main() -> None:
    data = parse_stdin()
    if not data:
        return

    agent_type = data.get("agent_type", "")
    if not agent_type:
        # Not inside a subagent (or the field wasn't set) -- never gate main-session
        # tool calls; this hook only enforces per-agent declared scope. Checked before any
        # analysis: a slow or failed run blocks the call, so it must not run where it has
        # nothing to say.
        return  # no decision: the native permission flow decides

    tool_name = data.get("tool_name", data.get("tool", ""))

    bash_write_command: str | None = None
    if tool_name == "Bash":
        command = get_tool_input(data).get("command", "")
        if not _bash_looks_like_write(command):
            # Plain read-only Bash (git/gh checks, grep, ls, ...) -- never gated,
            # for any agent. See module docstring's Scope section for why.
            return  # no decision: the native permission flow decides
        bash_write_command = command
    elif tool_name not in GATED_TOOLS:
        return  # no decision: the native permission flow decides

    declared = _find_declared_tools(agent_type, data.get("cwd"))
    if declared is None:
        # Unknown agent (plugin-scoped name, no matching file, unparsable frontmatter)
        # -- fail open, don't guess.
        return  # no decision: the native permission flow decides

    if _grants_unrestricted_access(declared):
        # "tools: All tools" (or "All"/"*") declares no restriction at all --
        # see _grants_unrestricted_access's own WHY comment for the real
        # incident this fixes.
        return  # no decision: the native permission flow decides

    if bash_write_command is not None:
        # The permission being checked is Write/Edit capability (the thing that
        # actually authorizes file mutation), not literal "Bash" -- Bash itself is
        # almost always declared, for legitimate read-only use.
        if "Write" in declared or "Edit" in declared:
            return  # no decision: the native permission flow decides
        effective_tool = "Bash (file-write pattern)"
    else:
        if tool_name in declared:
            return  # no decision: the native permission flow decides
        effective_tool = tool_name

    reason = (
        f"[agent-tool-scope-guard] '{agent_type}' called {effective_tool}, but its own "
        f"frontmatter tools: line does not declare Write/Edit (declared: "
        f"{sorted(declared) or 'none'}). Tool access from a memory: field does not "
        "imply authorization -- denied. Route this as a recommendation to `builder`/"
        "the orchestrator instead."
    )
    _log(
        {
            "ts": datetime.now(UTC).isoformat(),
            "agent_type": agent_type,
            "tool_name": tool_name,
            "bash_command": bash_write_command,
            "declared_tools": sorted(declared),
            "session_id": data.get("session_id"),
        }
    )
    emit_permission_decision(decision="deny", reason=reason)


if __name__ == "__main__":
    # WHY fail_closed=True (owner decision 2026-11-30; before, a crash or an overrun let the
    # call through): a guard that did not finish has not looked at the call. A call outside a
    # subagent returns before any analysis, and an agent it cannot identify is still left to
    # the native permission flow.
    hook_main(main, fail_closed=True)
