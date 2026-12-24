#!/usr/bin/env python3
"""Pre-Vault Write Validation — enforce vault methodology.

WHY: Multiple Claude Code sessions can violate vault structure rules
(personal projects in repo-intel, metadata without Path, docs in wrong place).
This hook validates BEFORE writing to prevent structure drift.

WHEN: Pre-tool-use (Write, Edit, MultiEdit, and the write tools of an `obsidian` or
`obsidian-vault` MCP server) when target is in vault

NOT COVERED (this is not a guard for every write into the vault):
- writes by Bash, PowerShell or any other program;
- MCP tools other than the seven in `_OBSIDIAN_TOOL_RE`, including other servers (a filesystem
  server, an Obsidian server registered under another name);
- a server pointed at another vault, or started without a vault path. A hook cannot see the
  server's vault: MCP paths are read as relative to ~/.claude/memory, and only when that folder
  has `.obsidian`;
- a rule folder spelled with another casing (`_AUTO`, `Projects`) where the folder does not exist
  yet, or where the system does not restore the casing of an existing one;
- the content of a moved `.canvas` or `.base` file (only its location is checked).

SERVER COMPATIBILITY: the MCP branch models `@bitbonsai/mcpvault` 0.18.9. The tests encode that
reading of the server and cannot detect a change in it, and `npx -y @bitbonsai/mcpvault` is not
pinned, so a new release arrives without notice. After a version change, re-read in the server:
`normalizePath` (trimming, `~/`, vault prefix), the write modes, frontmatter merging,
`patch_note`, `manage_tags`, and the tool list (a new write tool would pass unchecked).
"""

import json
import re
from pathlib import Path

from lib.runtime import HookInputError, emit_permission_decision, get_tool_input, parse_stdin

# WHY frontmatter-anchored (external review, 2026-07-21): the old `re.search(r"type:\s*...",
# content)` scanned the WHOLE document body, so prose merely mentioning "type: plan" (e.g. a
# config example inside a code block) false-triggered Check 3. Restricting the match to the
# YAML frontmatter block (between the leading and closing "---") is what "documentation type"
# is actually supposed to mean here.
_FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---", re.DOTALL)
_DOC_TYPE_RE = re.compile(
    r"^type:\s*(roadmap|strategy|spec|report|plan)\s*$", re.IGNORECASE | re.MULTILINE
)


# WHY: a write through an MCP server never matched Edit|Write, so every rule below could be
# skipped by calling write_note instead of Write.
_OBSIDIAN_TOOL_RE = re.compile(
    r"^mcp__obsidian(?:-vault)?__"
    r"(write_note|patch_note|update_frontmatter|move_note|move_file|manage_tags|delete_note)$"
)
_NOTE_SUFFIXES = {".md", ".markdown", ".txt"}


def validate_vault_write(file_path: str, content: str, op: str = "write") -> dict:
    """Validate write operation against vault methodology.

    op: "write" | "edit" check content and location; "move" | "delete" check location only.

    Returns:
        dict with {allowed: bool, reason: str, suggestion: str}
    """

    vault_root = Path.home() / ".claude" / "memory"

    # Normalize path
    # WHY .resolve() on BOTH sides (HIGH, cross-model audit): without it,
    # a file_path like "<vault_root>/projects/../_auto/foo.md" keeps its
    # literal ".." segment through relative_to(), producing rel_path =
    # "projects/../_auto/foo.md" -- which does NOT start with "_auto/", so
    # Check 4 below never fires, even though the OS will actually resolve
    # the ".." and write into the read-only _auto/ folder. Resolving first
    # normalizes the traversal before any prefix check runs.
    try:
        rel_path = Path(file_path).resolve().relative_to(vault_root.resolve())
    except ValueError:
        # Not in vault — skip validation
        return {"allowed": True}

    rel_path_str = str(rel_path).replace("\\", "/")
    has_content = op in ("write", "edit")

    # Check 1: Personal project in repo-intel?
    if has_content and "repo-intel/" in rel_path_str:
        if "sergeeey" in content.lower() or "github.com/sergeeey" in content:
            return {
                "allowed": False,
                "reason": "Personal project detected in repo-intel/ folder",
                "suggestion": "Move to projects/ — repo-intel is for external repos only",
                "rule": "CLAUDE.md § Hard Rules #1",
            }

    # Check 2: Project metadata without Path?
    # WHY path-component matching, not substring (external review, 2026-07-21): the old
    # `s in file_path` check false-positived on any path merely CONTAINING one of these
    # as a substring -- e.g. "projects/not_auto_but_contains_auto/x.md" contains the
    # literal substring "_auto" (inside "not_auto"), silently skipping the ## Path:
    # requirement for a file that isn't actually special. Checking normalized path
    # components (and the filename specifically for "Dashboard"/"CLAUDE.md") is the
    # portable, correct check.
    if (
        has_content
        and rel_path_str.startswith("projects/")
        and Path(file_path).suffix.lower() == ".md"
    ):
        rel_parts = rel_path.parts
        is_special = (
            rel_path.name == "CLAUDE.md"
            or rel_path.name.startswith("Dashboard")
            or any(part in {"_docs", "_archive", "_auto"} for part in rel_parts)
        )
        if not is_special:
            if "## Path:" not in content:
                return {
                    "allowed": False,
                    "reason": "Project metadata file missing ## Path: field",
                    "suggestion": "Add '## Path: Drive:/Folder Name/' after title",
                    "rule": "CLAUDE.md § Hard Rules #2",
                }

    # Check 3: Documentation in projects root (not _docs/)?
    if (
        has_content
        and rel_path_str.startswith("projects/")
        and not rel_path_str.startswith("projects/_")
    ):
        # Check frontmatter type only (see _FRONTMATTER_RE/_DOC_TYPE_RE WHY above)
        fm_match = _FRONTMATTER_RE.match(content)
        type_match = _DOC_TYPE_RE.search(fm_match.group(1)) if fm_match else None
        if type_match:
            doc_type = type_match.group(1)
            return {
                "allowed": False,
                "reason": f"Documentation (type={doc_type}) in projects/ root instead of _docs/",
                "suggestion": f"Move to projects/_docs/[project-name]/{Path(file_path).name}",
                "rule": "CLAUDE.md § Hard Rules #3",
            }

    # Check 4: Editing _auto/?
    if rel_path_str.startswith("_auto/"):
        return {
            "allowed": False,
            "reason": "_auto/ folder is read-only (auto-generated content)",
            "suggestion": "Edit raw/ instead — changes will auto-sync to _auto/wiki/",
            "rule": "CLAUDE.md § Hard Rules #4",
        }

    # All checks passed
    return {"allowed": True}


def _reconstruct_content(file_path: str, tool_input: dict) -> str:
    """Best-effort reconstruction of the file's content AFTER this write.

    WHY (mirrors promotion_gate_guard.py's _reconstruct_content, same
    reasoning): Write's `content` IS the full proposed file. Edit only
    carries old_string/new_string, so checking new_string alone can miss
    an already-present violation elsewhere in the file (e.g. a "## Path:"
    field the edit doesn't touch) or wrongly flag a violation the edit
    doesn't actually introduce. Reconstructing against the CURRENT on-disk
    content gives validate_vault_write() the same full-file view Write gets.
    """
    if "content" in tool_input:
        return str(tool_input.get("content", ""))

    old_string = str(tool_input.get("old_string", ""))
    new_string = str(tool_input.get("new_string", ""))
    try:
        current = Path(file_path).read_text(encoding="utf-8")
    except OSError:
        return new_string  # file doesn't exist yet -- best available guess

    # WHY replace_all (external review, 2026-07-21): a hardcoded count=1 undercounts when
    # the real Edit call used replace_all=True, giving validate_vault_write() a
    # reconstruction that doesn't match what the tool will actually write -- a violation
    # introduced only in a 2nd+ occurrence of old_string would be invisible to this check.
    if old_string and old_string in current:
        count = -1 if tool_input.get("replace_all") else 1
        return current.replace(old_string, new_string, count)
    return current


def _str(value: object) -> str:
    return value if isinstance(value, str) else ""


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, ValueError):  # missing or not text
        return ""


def _frontmatter_dict(value: object) -> dict:
    """Frontmatter may arrive as an object or as a JSON string; anything else is ignored."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return value if isinstance(value, dict) else {}


def _with_frontmatter(current: str, updates: dict, merge: bool = True) -> str:
    """`current` with `updates` written into its frontmatter, as the server would leave it."""
    match = _FRONTMATTER_RE.match(current)
    body = current[match.end() :] if match else "\n" + current
    lines = match.group(1).splitlines() if match and merge else []
    kept = [ln for ln in lines if ln.partition(":")[0].strip() not in updates]
    added = [
        f"{k}: {v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)}"
        for k, v in updates.items()
    ]
    return "---\n" + "\n".join(kept + added) + "\n---" + body


def _server_path(value: object) -> str:
    """The path trimmed as the server trims it (JavaScript trim also removes U+FEFF)."""
    return re.sub(r"\A[\s\ufeff]+|[\s\ufeff]+\Z", "", _str(value))


def _vault_file(path: str) -> Path:
    """The file the server would touch: `~/` expanded, the vault's own prefix removed, a
    leading slash meaning the vault root (mirrors mcpvault's normalizePath)."""
    root = Path.home() / ".claude" / "memory"
    if path == "~" or path.startswith("~/"):
        path = str(Path.home()) + path[1:]
    slashed = path.replace("\\", "/")
    for vault in (root.resolve(), root):
        prefix = str(vault).replace("\\", "/") + "/"
        if slashed.startswith(prefix):
            return root / slashed[len(prefix) :].lstrip("/")
    if Path(path).drive:
        return Path(path)
    return root / path.lstrip("/\\")


def _written_text(note: Path, tool_input: dict) -> str:
    """The note as write_note would leave it."""
    body = _str(tool_input.get("content"))
    mode = tool_input.get("mode") or "overwrite"
    existing_header = False
    if mode != "overwrite":
        current = _read(note)
        match = _FRONTMATTER_RE.match(current)
        existing_header = match is not None
        end = match.end() if match else 0
        if match and current[end : end + 1] == "\n":
            end += 1
        head, rest = current[:end], current[end:]
        # The server treats every mode other than "overwrite" and "append" as prepend, and
        # keeps the existing frontmatter above the added text.
        body = head + (rest + body if mode == "append" else body + rest)
    frontmatter = _frontmatter_dict(tool_input.get("frontmatter"))
    if not frontmatter:
        return body
    if existing_header:
        return _with_frontmatter(body, frontmatter)
    # Otherwise the server puts the new header above the text, and a "---" block inside the
    # text stays text.
    return _with_frontmatter("", frontmatter) + body


def _patched_text(note: Path, tool_input: dict) -> str:
    """The note as patch_note would leave it. The server matches the raw bytes, so line
    endings are not translated before the replacement."""
    old, new = _str(tool_input.get("oldString")), _str(tool_input.get("newString"))
    try:
        with note.open(encoding="utf-8", newline="") as handle:
            current = handle.read()
    except (OSError, ValueError):
        return new
    if old and old in current:
        current = current.replace(old, new, -1 if tool_input.get("replaceAll") else 1)
    return current.replace("\r\n", "\n")


def _tagged_text(note: Path, tool_input: dict) -> str:
    """The note plus the tags an "add" would write into it. Appended rather than merged into the
    frontmatter: the content rules search the whole text, and appending hides nothing that is
    already there. A removal is checked against the note as it is now."""
    current = _read(note)
    if tool_input.get("operation") != "add":
        return current
    tags = tool_input.get("tags")
    added = tags if isinstance(tags, list) else [tags]
    return "\n".join([current, *(tag for tag in added if isinstance(tag, str))])


def _mcp_targets(operation: str, tool_input: dict) -> list[tuple[str, str, str]]:
    """(absolute path, text after the call, op) for every file an MCP write would touch."""
    if operation in ("move_note", "move_file"):
        old = _server_path(tool_input.get("oldPath"))
        new = _server_path(tool_input.get("newPath"))
        if not old or not new:
            return []
        source, target = _vault_file(old), _vault_file(new)
        # A move changes the destination: check the content where it lands. Only a text note
        # is read, so moving a large attachment does not run into the hook's time limit.
        if target.suffix.lower() in _NOTE_SUFFIXES and source.is_file():
            return [(str(source), "", "move"), (str(target), _read(source), "write")]
        return [(str(source), "", "move"), (str(target), "", "move")]

    path = _server_path(tool_input.get("path"))
    if not path:
        return []
    note = _vault_file(path)

    if operation == "delete_note":
        return [(str(note), "", "delete")]
    if operation == "write_note":
        return [(str(note), _written_text(note, tool_input), "write")]
    if operation == "patch_note":
        return [(str(note), _patched_text(note, tool_input), "edit")]
    if operation == "update_frontmatter":
        updates = _frontmatter_dict(tool_input.get("frontmatter"))
        merge = bool(tool_input.get("merge", True))
        return [(str(note), _with_frontmatter(_read(note), updates, merge), "edit")]
    # The server writes the note for every tag operation except "list".
    if operation == "manage_tags" and tool_input.get("operation") != "list":
        return [(str(note), _tagged_text(note, tool_input), "edit")]
    return []


def _targets(tool_name: str, tool_input: dict) -> list[tuple[str, str, str]]:
    """Files this call would change. A field of the wrong type is treated as absent."""
    mcp = _OBSIDIAN_TOOL_RE.match(tool_name)
    if mcp:
        if not (Path.home() / ".claude" / "memory" / ".obsidian").is_dir():
            return []
        return _mcp_targets(mcp.group(1), tool_input)

    file_path = _str(tool_input.get("file_path"))
    if not file_path:
        return []
    if tool_name == "Write":
        return [(file_path, _reconstruct_content(file_path, tool_input), "write")]
    if tool_name == "Edit":
        return [(file_path, _reconstruct_content(file_path, tool_input), "edit")]
    if tool_name == "MultiEdit":
        text = _read(Path(file_path))
        edits = tool_input.get("edits")
        for edit in edits if isinstance(edits, list) else []:
            if not isinstance(edit, dict):
                continue
            old, new = _str(edit.get("old_string")), _str(edit.get("new_string"))
            if old and old in text:
                text = text.replace(old, new, -1 if edit.get("replace_all") else 1)
            elif not text:
                text = new  # MultiEdit creating a new file
        return [(file_path, text, "edit")]
    return []


def main() -> None:
    """Hook entry point.

    WHY get_tool_input(), not hook_input["parameters"] (HIGH, external
    re-audit 2026-07-07): the real Claude Code PreToolUse envelope carries
    the tool's arguments under `tool_input`, not `parameters` -- every other
    hook in this repo uses get_tool_input() for exactly this reason. Reading
    the wrong field meant file_path was always "", so this hook silently
    allowed every write regardless of vault methodology violations, AND
    (separately) was never even registered in settings.json -- dead code
    that looked like a working guard.

    WHY silent on allow, not an explicit emit_permission_decision("allow")
    call: matches this repo's established convention (security_verify.py) --
    a PreToolUse hook that has no objection stays silent rather than printing
    a redundant "allow" every single Write/Edit call.
    """
    # WHY strict=True + explicit deny (issue #195, external audit 2026-07-15
    # follow-up): parse_stdin()'s default {} return on malformed JSON was
    # indistinguishable from "nothing to check", so `if not hook_input:
    # return` silently bypassed hook_main(fail_closed=True) entirely -- no
    # exception ever propagated for fail_closed's crash handling to catch.
    # A malformed tool_input means this hook could not check for a vault
    # methodology violation, which is not evidence the write is safe.
    try:
        hook_input = parse_stdin(strict=True)
    except HookInputError:
        emit_permission_decision(
            decision="deny",
            reason="[pre-vault-write] Malformed tool_input JSON — cannot check vault "
            "methodology, failing closed.",
        )
        return
    if not hook_input:
        return

    tool_name = _str(hook_input.get("tool_name"))
    tool_input = get_tool_input(hook_input)
    if not isinstance(tool_input, dict):
        return

    # WHY no separate "/.claude/memory" substring pre-check here (second bug
    # found alongside the schema fix): that literal forward-slash check
    # never matches a Windows-style file_path (backslashes), which would
    # make this hook a no-op on this repo's primary dev OS even after fixing
    # the schema above. validate_vault_write() already does the correct,
    # portable check via Path(...).resolve().relative_to(vault_root) and
    # returns {"allowed": True} for anything outside the vault -- it's the
    # single source of truth for "is this even in scope", not duplicated here.
    for file_path, content, op in _targets(tool_name, tool_input):
        result = validate_vault_write(file_path, content, op=op)
        if not result["allowed"]:
            reason = (
                f"🚫 Vault Methodology Violation\n\n"
                f"{result['reason']}\n\n"
                f"💡 Suggestion: {result['suggestion']}\n\n"
                f"📖 Rule: {result.get('rule', 'CLAUDE.md')}\n\n"
                f"See: {Path.home() / '.claude' / 'memory' / 'CLAUDE.md'} for details"
            )
            emit_permission_decision(decision="deny", reason=reason)
            return


if __name__ == "__main__":
    from lib.runtime import hook_main

    # WHY fail_closed=True (F-10, external audit 2026-07-15): this hook can
    # genuinely DENY a vault write (PreToolUse) — a
    # timeout/crash must not silently allow the write it exists to gate.
    hook_main(main, fail_closed=True)
