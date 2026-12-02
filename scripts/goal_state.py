#!/usr/bin/env python3
"""Goal state: an explicit, checkable Decide step for a long mission.

WHY: the operating loop (PRODUCT_CONSTITUTION v2, section 4) ends every verify step with one
decision (DONE / CONTINUE / REPLAN / BLOCKED / STOPPED) and keeps the invariant
turn_completed != goal_completed. Before this script the decision lived only in prose, so
nothing stopped a session from calling a mission done without evidence for each criterion, and
nothing noticed when a restored session silently rewrote the goal (observed 2026-11-26: a program
contract was lost after context compaction).

The contract stays a Markdown file the owner can read. This script protects the sections that must
not change during a mission (goal, definition of done, constraints) by hash, and keeps a
decision log in a JSON state file next to it. `decide` only appends to the log; the file is
rewritten whole, so an edit made by hand to it (a removed decision, a changed hash) is not
detected. It never edits the contract. Limit: the hash covers the text of the three protected
sections as this script reads Markdown; a heading that only a renderer shows as `## Goal` (one to
three spaces of indent, a setext underline, look-alike letters) in an unprotected section is not
seen, and trailing spaces or a four-space indent on a first line change how a page looks, not the
hash.

Usage:
    python scripts/goal_state.py init   --contract .claude/mission/CONTRACT.md
    python scripts/goal_state.py init   --contract C.md --state S.json
    python scripts/goal_state.py check  --contract C.md --state S.json
    python scripts/goal_state.py decide --contract C.md --state S.json --verdict CONTINUE \
        --evidence "CI green on 1fd28f1" --next "run the install rehearsal"
    python scripts/goal_state.py decide ... --mission M2 --verdict BLOCKED --evidence "waits for X"
        (a program of several missions: `check` lists every mission whose latest decision is
         BLOCKED, whatever was decided about the others since; while the goal has drifted it
         prints the drift only. DONE needs evidence for every criterion of the one contract.)
    python scripts/goal_state.py decide ... --verdict DONE \
        --evidence "1: tests pass" --evidence "2: install verified"   (one per DoD criterion)

Without --state the log is `state.json` beside the contract, the file session start reads.

Exit codes: 0 ok, 1 drift or invalid decision, 2 usage, a missing file, a corrupt or unreadable
state, or a lock that could not be taken in time.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import unicodedata
from datetime import UTC, datetime
from pathlib import Path

# WHY: reuse the repository lock (O_CREAT|O_EXCL sentinel, bounded wait, stale reaping).
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "hooks"))
from lib.state import file_lock  # noqa: E402

LOCK_TIMEOUT = 15.0
MISSION_LABEL_MAX = 40

VERDICTS = ("DONE", "CONTINUE", "REPLAN", "BLOCKED", "STOPPED")
# Sections whose text must not change during a mission. Matched by heading prefix, any language.
PROTECTED_PREFIXES = (
    "## Цель",
    "## DoD",
    "## Ограничения",
    "## Goal",
    "## Definition of done",
    "## Constraints",
)


_PREFIXES_LOWER = tuple(p.lower() for p in PROTECTED_PREFIXES)
_DOD_PREFIXES_LOWER = ("## dod", "## definition of done")
_GOAL_PREFIXES_LOWER = ("## goal", "## цель")
# A list item at any indentation: a number (1. or 1)) or a bullet (-, *, +).
_LIST_ITEM_RE = re.compile(r"^(?P<indent> *)(?:(?P<number>\d+)[.)]|[-*+])(?: +|$)")
# A line under the list that is plainly a note: it starts with a word, possibly emphasised or
# quoted, and not with a letter or roman numeral used as a list marker.
_EMPHASIS_RE = re.compile(r"[*_`]")
_QUOTES = "\"'\u00ab\u201c"
_NOTE_RE = re.compile(r"^(?!(?:[^\W\d_]|[ivxIVX]{2,4})(?:\)|\.(?:\s|$)))[^\W\d_]")
_HEADING_RE = re.compile(r"^ {0,3}#{3,6} +(?=\S)")  # a sub-heading inside a section
_RULE_RE = re.compile(r"^ *([-*_])(?: *\1){2,} *$")
# indentation and one list marker with its spaces, plain characters only
_PREFIX_RE = re.compile(r"^ *(?:(?:\d+[.)]|[-*+]) *)?")
# Characters that are letters or symbols to Unicode and show nothing on screen.
_BLANK_CHARACTERS = frozenset("\u115f\u1160\u3164\uffa0\u2800")


def _is_protected(line: str) -> bool:
    # WHY case-insensitive: `## Dod` must not escape protection by a change of case.
    return line.lower().startswith(_PREFIXES_LOWER)


# Characters that `str.splitlines()` treats as a line end and Markdown, the Read tool and an editor
# do not: a heading hidden behind one is the same line to a reader.
_ODD_BREAKS = "\x0b\x0c\x1c\x1d\x1e\x85  "


def _split_lines(text: str) -> list[str]:
    """Lines as a reader sees them: only \\n, \\r\\n and a lone \\r end a line."""
    # WHY (acceptance 2026-12-02): `splitlines()` also split on the characters of _ODD_BREAKS, so
    # `Ship it.<FF>## Notes` read as a new unprotected section and the goal grew without drift.
    return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def _lines_with_fence(text: str):
    """Yield (line, inside_code_fence)."""
    # WHY (acceptance 2026-11-27): a "## ..." line inside a code block ended the protected
    # section, so edits below it went unnoticed.
    fence = ""
    for line in _split_lines(text):
        stripped = line.lstrip()
        if fence:
            yield line, True
            if stripped.startswith(fence):
                fence = ""
            continue
        if stripped.startswith(("```", "~~~")):
            fence = stripped[:3]
            yield line, True
            continue
        yield line, False


def protected_headings(text: str) -> list[str]:
    """Protected level-2 headings in order, duplicates included."""
    return [
        ln.strip()
        for ln, fenced in _lines_with_fence(text)
        if not fenced and ln.startswith("## ") and _is_protected(ln)
    ]


def duplicate_headings(text: str) -> list[str]:
    # WHY: sections are keyed by heading, so a second `## DoD` would silently replace the first;
    # a contract with a repeated protected heading is refused instead.
    seen: set[str] = set()
    dupes = []
    for h in protected_headings(text):
        key = h.lower()
        if key in seen:
            dupes.append(h)
        seen.add(key)
    return dupes


def _protected_blocks(text: str) -> list[tuple[str, list[str]]]:
    """(heading, lines) of every protected level-2 section, in order, indentation kept."""
    blocks: list[tuple[str, list[str]]] = []
    lines: list[str] | None = None
    for line, fenced in _lines_with_fence(text):
        if not fenced and line.startswith("## "):
            lines = [] if _is_protected(line) else None
            if lines is not None:
                blocks.append((line.strip(), lines))
        elif lines is not None:
            lines.append(line.rstrip())
    return blocks


def protected_sections(text: str) -> dict[str, str]:
    """Return {heading: body} for protected level-2 sections, bodies stripped of trailing space."""
    return {heading: "\n".join(lines).strip() for heading, lines in _protected_blocks(text)}


def _odd_start(line: str) -> bool:
    """True if a space or invisible character that Markdown does not treat as a space stands
    before the line's text: a reader and a counter may then see different items."""
    first = _PREFIX_RE.sub("", line, count=1)[:1]
    if not first:
        return False
    return first in _BLANK_CHARACTERS or unicodedata.category(first) in (
        "Zs",
        "Zl",
        "Zp",
        "Cf",
        "Cc",
    )


def _count_items(lines: list[str]) -> tuple[int, str]:
    """(number of criteria, or why they cannot be told apart).

    A criterion is every numbered item, however deep, and every bullet that is not a sub-item,
    that is, not indented to the text of the criterion above it (the Markdown rule for nesting).
    A number must be the criterion's place in this count, or every number is written "1.".
    Any other line must be blank, indented under a criterion, a sub-heading or a note that
    starts with a word: whatever else stands there might be one more criterion, so the count is
    refused.
    """
    numbers: list[tuple[int, int]] = []  # (place, number as written)
    text_column: int | None = None  # where the text of the open criterion starts
    empty = False  # the open criterion has no text on its own line
    count = 0
    floor: int | None = None  # the open code block's lines must be indented at least this far
    mark = ""  # the fence that opened it
    paragraph = False  # a note that starts its own paragraph is still open
    blank = False  # a blank line stands since the last line with text
    for raw, fenced in _lines_with_fence("\n".join(lines)):
        line = raw.expandtabs(4)
        indent = len(line) - len(line.lstrip(" "))
        below = text_column is not None and indent >= text_column
        if fenced:
            if floor is None:
                if not below and indent > 3:
                    return 0, "a code fence is indented too far to be read as one"
                floor, mark = text_column if below else 0, line.strip()[:3]
                if not below:
                    text_column = None  # a block at this depth ends the list
                continue
            if line.strip() and indent < floor:
                return 0, "a code block inside a criterion has a line that is not indented with it"
            if line.strip().startswith(mark):
                if indent > floor + 3:
                    return 0, "a closing code fence is indented too far to close the block"
                floor = None
            continue
        if not line.strip():
            paragraph, blank = False, True
            if empty:
                text_column = None  # an empty item ends at a blank line
            continue
        after_blank, blank = blank, False
        if _odd_start(line):
            return 0, (
                "an unusual space or invisible character stands at the start of the line "
                f"{ascii(line.strip()[:40])}; use plain spaces"
            )
        if _RULE_RE.match(line):
            text_column = None
            continue
        if m := _LIST_ITEM_RE.match(line):
            if paragraph and (
                not line[m.end() :].strip() or (m["number"] is not None and int(m["number"]) != 1)
            ):
                return 0, (
                    "a line that reads as an item continues the note above it: "
                    f"{line.strip()[:60]!r}; leave a blank line before the list"
                )
            paragraph = False
            if m["number"] is None and below:
                continue
            count += 1
            empty = not line[m.end() :].strip()
            # without text the item's content starts one column after its marker
            text_column = len(m[0].rstrip()) + 1 if empty else m.end()
            if m["number"] is not None:
                numbers.append((count, int(m["number"])))
            continue
        if below:
            empty = False
            continue
        heading = _HEADING_RE.match(line)
        said = line[heading.end() :] if heading else line.strip()
        if not _NOTE_RE.match(_EMPHASIS_RE.sub("", said).lstrip(_QUOTES)):
            return 0, (
                f"this line may be a criterion that is not counted: {line.strip()[:60]!r}; "
                "write every criterion as a numbered or bullet item and indent what belongs to it"
            )
        # a note that is not indented under the item ends it; what follows is counted
        # after a blank line or outside the list it is a paragraph of its own, which a
        # following line cannot always interrupt; otherwise it wraps the item above
        paragraph = not heading and (paragraph or after_blank or text_column is None)
        text_column, empty = None, False
    if not all(number == 1 for _, number in numbers) and any(
        place != number for place, number in numbers
    ):
        return 0, (
            "a number does not match its place among the criteria; number them 1, 2, 3 and "
            "indent sub-bullets to the text of their criterion"
        )
    return count, ""


def _odd_fence(text: str) -> str:
    """Why a code fence of the text cannot be read the same way by everyone, or ""."""
    open_mark, opened_at = "", 0
    for line in _split_lines(text):
        stripped = line.strip()
        # WHY (acceptance 2026-12-02): a fence opened four or more columns in is indented code or
        # a fence inside a list item, which a reader ends at the first line that is not indented;
        # this script kept it open and read a column-0 heading below it as text. Refused.
        if open_mark and opened_at >= 4 and line.startswith("#"):
            return "a heading follows a code fence that is indented too far to be read as one"
        if not stripped.startswith(("```", "~~~")):
            continue
        mark, rest = stripped[:3], stripped[3:]
        if line[: len(line) - len(line.lstrip())].strip(" \t"):
            return "an unusual space stands before a code fence; use plain spaces"
        if open_mark and mark != open_mark:
            continue  # the other kind of fence inside a block is its content
        if rest.startswith(mark[0]) or (open_mark and rest) or "`" in rest:
            return f"a code fence is written in a way that may hide text: {stripped[:40]!r}"
        indent = len(line.expandtabs(4)) - len(line.expandtabs(4).lstrip(" "))
        if open_mark and indent > opened_at + 3:
            return f"a closing code fence is indented too far to close its block: {stripped[:40]!r}"
        open_mark, opened_at = ("", 0) if open_mark else (mark, indent)
    return "a code block is never closed, so the text after it cannot be read" if open_mark else ""


def criteria(text: str) -> tuple[int, str]:
    """(number of DoD criteria of a contract, or why it cannot be established)."""
    # WHY (acceptance 2026-11-28): indented items were not counted, so DONE passed with evidence
    # for a part of the criteria. A contract that can be read in two ways is refused.
    if any(ch in text for ch in _ODD_BREAKS):
        return 0, "the contract has a line separator that a reader does not see; use plain newlines"
    # WHY (acceptance 2026-12-02): a code fence written inside an HTML comment or a <pre> block is
    # text to a reader and a fence to this script, so a heading could hide behind it.
    if "<!--" in text or re.search(r"<pre[\s>]", text, re.I):
        return 0, "the contract has an HTML comment or <pre> block; write it as plain Markdown"
    if problem := _odd_fence(text):
        return 0, problem
    blocks = [
        lines
        for heading, lines in _protected_blocks(text)
        if heading.lower().startswith(_DOD_PREFIXES_LOWER)
    ]
    if len(blocks) > 1:
        return 0, "more than one definition-of-done section"
    return _count_items(blocks[0]) if blocks else (0, "")


def visible(text: str) -> bool:
    """True if the text shows at least one character on screen."""
    return any(unicodedata.category(c)[0] not in "CZM" and c not in _BLANK_CHARACTERS for c in text)


# Evidence for a criterion starts with its number: "2: install verified on both shells".
_CRITERION_EVIDENCE_RE = re.compile(r"^\s*(\d+)\s*:(.*)", flags=re.DOTALL)


def says_something(item: str) -> bool:
    """True if an evidence item shows text beyond its criterion number."""
    m = _CRITERION_EVIDENCE_RE.match(item)
    return visible(m.group(2) if m else item)


def covered_criteria(evidence: list[str]) -> set[int]:
    return {
        int(m.group(1))
        for e in evidence
        if isinstance(e, str) and (m := _CRITERION_EVIDENCE_RE.match(e)) and visible(m.group(2))
    }


def digest(sections: dict[str, str]) -> dict[str, str]:
    return {h: hashlib.sha256(b.encode("utf-8")).hexdigest() for h, b in sections.items()}


def load(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not (
        isinstance(data, dict)
        and isinstance(data.get("protected"), dict)
        and isinstance(data.get("decisions"), list)
        and isinstance(data.get("dod_count"), int)
    ):
        raise ValueError("state file lacks protected/dod_count/decisions")
    return data


def read_contract(path: Path) -> str:
    # WHY utf-8-sig: Windows PowerShell writes a BOM; with it the first heading did not start
    # with "## " and lost its protection.
    return path.read_text(encoding="utf-8-sig")


def save(path: Path, state: dict) -> None:
    # WHY temp file + replace: a crash mid-write must not leave a truncated decision log.
    tmp = path.with_name(f"{path.name}.tmp-{os.getpid()}")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    # WHY a bounded retry: on Windows a concurrent reader blocks the replace for an instant.
    for attempt in range(20):
        try:
            tmp.replace(path)
            return
        except PermissionError:
            if attempt == 19:
                tmp.unlink(missing_ok=True)
                raise
            time.sleep(0.05)


def cmd_init(contract: Path, state_path: Path) -> int:
    if state_path.exists():
        print(f"state already exists: {state_path} (refusing to overwrite the decision log)")
        return 1
    text = read_contract(contract)
    sections = protected_sections(text)
    if not sections:
        print("contract has no protected sections (## Цель / ## DoD / ## Ограничения)")
        return 1
    if not any(h.lower().startswith(_GOAL_PREFIXES_LOWER) for h in sections):
        # WHY (F5): with `## Objective` the goal itself was not protected and could be rewritten.
        print("refused: no goal section (## Goal or ## Цель)")
        return 1
    dupes = duplicate_headings(text)
    if dupes:
        print(f"refused: repeated protected headings {dupes}")
        return 1
    count, unreadable = criteria(text)
    if unreadable:
        print(f"refused: the DoD criteria cannot be counted: {unreadable}")
        return 1
    if count == 0:
        # WHY: with zero criteria every DONE would pass the coverage check.
        print(
            "refused: no countable DoD criteria (numbered 1. / 1) or bullet - items under ## DoD)"
        )
        return 1
    save(
        state_path,
        {
            "contract": contract.name,
            "protected": digest(sections),
            "dod_count": count,
            "decisions": [],
        },
    )
    print(f"initialised: {len(sections)} protected sections, {count} DoD criteria")
    return 0


def drift(contract: Path, state: dict) -> list[str]:
    text = read_contract(contract)
    now = digest(protected_sections(text))
    then = state["protected"]
    problems = [f"repeated heading: {h}" for h in duplicate_headings(text)]
    problems += [f"changed: {h}" for h in then if h in now and now[h] != then[h]]
    problems += [f"removed: {h}" for h in then if h not in now]
    problems += [f"added: {h}" for h in now if h not in then]
    return problems


def count_problem(contract: Path, state: dict) -> str:
    """Why DONE cannot be judged against this contract and log, or ""."""
    # WHY recounted, not trusted: with a lowered count in the log, DONE needed less evidence.
    count, unreadable = criteria(read_contract(contract))
    if unreadable:
        return f"the DoD criteria cannot be counted: {unreadable}"
    if count == 0:
        return "the contract has no countable DoD criteria"
    if count != state["dod_count"]:
        return f"the log counts {state['dod_count']} DoD criteria, the contract has {count}"
    return ""


def open_blockers(state: dict) -> str:
    """`; blocked: M2 (reason); ...` for every labelled mission whose latest decision is BLOCKED.

    WHY (2026-12-02, M6): the status showed only the last decision, so a mission blocked on one
    day vanished behind progress on another. Decisions without a mission label behave as before.
    """
    latest: dict[str, dict] = {}
    for d in state["decisions"]:
        if isinstance(d, dict) and d.get("mission"):
            latest[d["mission"]] = d
    parts = []
    for mission, d in latest.items():
        if d.get("verdict") == "BLOCKED":
            reason = " / ".join(str(e) for e in d.get("evidence", [])[:2])
            parts.append(f"blocked: {mission} ({reason[:120]})")
    return "".join("; " + p for p in parts)


def cmd_check(contract: Path, state_path: Path) -> int:
    state = load(state_path)
    problems = drift(contract, state)
    if unjudged := count_problem(contract, state):
        problems.append(unjudged)
    count = criteria(read_contract(contract))[0]
    for i, d in enumerate(state["decisions"], 1):
        if d.get("verdict") not in VERDICTS:
            problems.append(f"invalid verdict in log: {d.get('verdict')!r}")
        elif d["verdict"] == "DONE":
            evidence = d.get("evidence") if isinstance(d.get("evidence"), list) else []
            gap = set(range(1, count + 1)) - covered_criteria(evidence)
            if gap:
                problems.append(f"decision {i}: DONE without evidence for criteria {sorted(gap)}")
    last = state["decisions"][-1] if state["decisions"] else None
    if problems:
        print("GOAL DRIFT OR INVALID STATE:")
        for p in problems:
            print("  -", p)
        return 1
    status = last["verdict"] if last else "NO_DECISION_YET"
    nxt = last.get("next", "") if last else ""
    print(f"ok: goal unchanged; last decision {status}; next: {nxt or '-'}{open_blockers(state)}")
    return 0


def cmd_decide(
    contract: Path,
    state_path: Path,
    verdict: str,
    evidence: list[str],
    dod: list[int],
    nxt: str,
    note: str,
    mission: str = "",
) -> int:
    # WHY the lock: two concurrent decisions both read the same log and one was lost.
    lock = state_path.with_name(state_path.name + ".lock")
    with file_lock(lock, timeout=LOCK_TIMEOUT) as held:
        if not held:
            print("refused: could not lock the state file; another decision is in progress")
            return 2
        return _decide_locked(contract, state_path, verdict, evidence, dod, nxt, note, mission)


def _decide_locked(
    contract: Path,
    state_path: Path,
    verdict: str,
    evidence: list[str],
    dod: list[int],
    nxt: str,
    note: str,
    mission: str = "",
) -> int:
    state = load(state_path)
    problems = drift(contract, state)
    if problems:
        print("refused: the protected goal sections changed since init:", "; ".join(problems))
        return 1
    if verdict not in VERDICTS:
        print(f"refused: verdict must be one of {', '.join(VERDICTS)}")
        return 1
    # a label that was given must say something: blank, multi-line or long ones are mistakes
    label = mission.strip()
    if mission and (not label or len(label) > MISSION_LABEL_MAX or "\n" in label):
        print(f"refused: a mission label is one line of 1 to {MISSION_LABEL_MAX} characters")
        return 1
    mission = label
    evidence = [e.strip() for e in evidence if says_something(e)]
    if not evidence:
        print("refused: every decision needs at least one non-empty evidence item")
        return 1
    valid = set(range(1, state["dod_count"] + 1))
    out_of_range = sorted((set(dod) | covered_criteria(evidence)) - valid)
    if out_of_range:
        print(f"refused: no such criteria {out_of_range}; this contract has {state['dod_count']}")
        return 1
    if verdict == "DONE":
        if unjudged := count_problem(contract, state):
            print(f"refused: {unjudged}")
            return 1
        # WHY per criterion (acceptance 2026-11-27): DONE passed with one evidence "ok" and
        # a list of numbers.
        missing = sorted(valid - covered_criteria(evidence))
        if missing:
            print(
                f"refused: DONE needs evidence for every DoD criterion, written as "
                f"'<number>: <evidence>'; missing {missing}"
            )
            return 1
        dod = sorted(covered_criteria(evidence))
    nxt = nxt.strip()
    if verdict in ("CONTINUE", "REPLAN") and not visible(nxt):
        print(f"refused: {verdict} needs a next action")
        return 1
    entry = {
        "ts": datetime.now(UTC).isoformat(timespec="seconds"),
        "verdict": verdict,
        "dod_met": sorted(set(dod)),
        "evidence": evidence,
        "next": nxt,
        "note": note,
    }
    if mission:
        entry["mission"] = mission
    state["decisions"].append(entry)
    save(state_path, state)
    print(f"recorded {verdict} ({len(state['decisions'])} decisions)")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", choices=("init", "check", "decide"))
    ap.add_argument("--contract", required=True, type=Path)
    ap.add_argument("--state", type=Path, help="default: state.json beside the contract")
    ap.add_argument("--verdict", default="")
    ap.add_argument("--evidence", action="append", default=[])
    ap.add_argument("--dod", action="append", type=int, default=[])
    ap.add_argument("--next", default="")
    ap.add_argument("--note", default="")
    ap.add_argument("--mission", default="", help="label of the mission this decision is about")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        # WHY (F6): a goal with characters outside the console code page must not fail the check
        sys.stdout.reconfigure(errors="replace")
    a.state = a.state or a.contract.with_name("state.json")
    if not a.contract.exists() or (a.command != "init" and not a.state.exists()):
        print("missing contract or state file")
        return 2
    try:
        if a.command == "init":
            return cmd_init(a.contract, a.state)
        if a.command == "check":
            return cmd_check(a.contract, a.state)
        return cmd_decide(
            a.contract, a.state, a.verdict, a.evidence, a.dod, a.next, a.note, a.mission
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
        # ValueError covers JSONDecodeError and UnicodeDecodeError. The state file is not touched.
        print(f"error: invalid state or contract ({type(exc).__name__}: {exc})")
        return 2


if __name__ == "__main__":
    sys.exit(main())
