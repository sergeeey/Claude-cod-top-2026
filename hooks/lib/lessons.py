"""Parsing of lesson entries in patterns.md, shared by the hooks that read them.

WHY one module: four hooks each had their own reading of the same file, and three of them did not
understand the fused counter form ``[AVOID×7]``. On live data that hid every lesson seen two or
more times from the "top recurring" list (found 2026-12-04).

A lesson is a past record written by a person or a model. Nothing here verifies it; callers present
it as something to check, not as a fact.
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import NamedTuple

# Counter forms seen in real files: [×3], [×3+], [AVOID×7], [REPEAT×2].
COUNT_RE = re.compile(r"\[(?:AVOID|REPEAT)?×(\d+)\+?\]")
_TAG_RE = re.compile(r"\[(AVOID|REPEAT)(?:×\d+\+?)?\]")
_DATE_RE = re.compile(r"\[(\d{4}-\d{2}-\d{2})\]")
_SEVERITY_RE = re.compile(r"\[(CRITICAL|HIGH)\]")
# Only explicit bracketed markers of this repository's evidence policy. Prose words such as
# "hypothesis" are not matched: many lessons are ABOUT hypotheses.
_UNCONFIRMED_RE = re.compile(
    r"\[(?:UNKNOWN|WEAK|HYPOTHESIS|UNVERIFIED|CONFLICTING|SPECULATIVE)\b[^\]]*\]", re.IGNORECASE
)
# An entry is a header carrying a tag, or a line that STARTS with the tag. A sentence that merely
# mentions [AVOID] is not an entry.
_HEADER_RE = re.compile(r"^#{2,4}\s+")
_LEADING_TAG_RE = re.compile(
    r"^\s*(?:[-*]\s+)?(?:\*\*)?(?:\[\d{4}-\d{2}-\d{2}\]\s*)?\[(?:AVOID|REPEAT)(?:×\d+\+?)?\]"
)

# Lesson lines are written by hand and often contain `api_key=...` or `db_password=...` in
# lowercase. redact_secrets matches assignments only for UPPER_CASE env names, so this narrow
# pass covers the lesson path without changing the shared redaction library for other callers.
# No leading \b: an underscore counts as a word character, so `\b` would miss `db_password=`
# and `client_secret=`. A quoted value is taken whole, so a space inside it cannot leave a tail.
ASSIGNMENT_SECRET_RE = re.compile(
    r"(?i)(api[_-]?key|access[_-]?key|secret|token|password|passwd)\s*=\s*"
    r"(?:\"[^\"\n]*(?:\"|$)|'[^'\n]*(?:'|$)|\S+)"
)

_SEVERITY_WEIGHT = {"CRITICAL": 2, "HIGH": 1, "": 0}

PLAYBOOK_MAX_AGE_DAYS = 14


class Lesson(NamedTuple):
    kind: str  # "AVOID" or "REPEAT"
    times: int
    severity: str  # "CRITICAL", "HIGH" or ""
    date: str  # YYYY-MM-DD, or "" when the entry carries none
    unconfirmed: bool
    title: str


def recurrence_count(line: str) -> int:
    """Return the recurrence counter written on the line, 1 when there is none."""
    match = COUNT_RE.search(line)
    return int(match.group(1)) if match else 1


def severity_weight(severity: str) -> int:
    return _SEVERITY_WEIGHT.get(severity, 0)


def _fenced_lines(lines: list[str]) -> set[int]:
    """Line numbers inside closed ``` blocks.

    WHY closed only: a single unmatched fence must not hide every later entry.
    """
    marks = [i for i, line in enumerate(lines) if line.lstrip().startswith("```")]
    inside: set[int] = set()
    for start, end in zip(marks[::2], marks[1::2], strict=False):
        inside.update(range(start, end + 1))
    return inside


def first_tag(line: str) -> str:
    """The kind of a lesson line: its first AVOID/REPEAT tag, or ""."""
    match = _TAG_RE.search(line)
    return match.group(1) if match else ""


def parse_entries(content: str) -> list[Lesson]:
    """Return the lesson entries of a patterns.md text, in file order."""
    entries: list[Lesson] = []
    lines = content.splitlines()
    fenced = _fenced_lines(lines)
    for number, line in enumerate(lines):
        if number in fenced or "[YYYY" in line:  # template blocks and rows
            continue
        if not (_HEADER_RE.match(line) or _LEADING_TAG_RE.match(line)):
            continue
        tag = _TAG_RE.search(line)
        if not tag:
            continue
        date = _DATE_RE.search(line)
        severity = _SEVERITY_RE.search(line)
        entries.append(
            Lesson(
                kind=tag.group(1),
                times=recurrence_count(line),
                severity=severity.group(1) if severity else "",
                date=date.group(1) if date else "",
                unconfirmed=bool(_UNCONFIRMED_RE.search(line)),
                title=line.strip().lstrip("-*# ").strip(),
            )
        )
    return entries


def is_unconfirmed(line: str) -> bool:
    return bool(_UNCONFIRMED_RE.search(line))


def line_date(line: str) -> str:
    match = _DATE_RE.search(line)
    return match.group(1) if match else ""


def select_for_session(entries: list[Lesson], limit: int = 3) -> list[Lesson]:
    """Pick the most severe lesson, then the most repeated one, then the newest one.

    WHY three different rules: showing the first entries of the file meant an appended lesson
    was never shown; ranking by count alone pushes a CRITICAL lesson seen once out of sight,
    and ranking by severity alone does the same to a lesson that keeps recurring.
    Unconfirmed entries are used only when nothing else is left.
    """
    remaining = [e for e in entries if e.kind == "AVOID"]
    rules = (
        lambda e: (not e.unconfirmed, severity_weight(e.severity), e.times, e.date),
        lambda e: (not e.unconfirmed, e.times, severity_weight(e.severity), e.date),
        lambda e: (not e.unconfirmed, e.date),
    )
    chosen: list[Lesson] = []
    for rule in rules[:limit]:
        if not remaining:
            break
        best = max(remaining, key=rule)
        chosen.append(best)
        remaining.remove(best)
    return chosen


def playbook_is_stale(path: Path, max_age_days: int = PLAYBOOK_MAX_AGE_DAYS) -> bool:
    """True when the generated playbook has not been rewritten recently.

    WHY: playbook.md is regenerated by its writer hook. When the writer is switched off the file
    freezes, and printing it as the current best approach misleads. Age is a proxy, not proof.
    """
    try:
        age = time.time() - path.stat().st_mtime
    except OSError:
        return True
    return age > max_age_days * 86400
