"""Parsing of lesson entries in patterns.md, shared by the hooks that read them.

WHY one module: four hooks each had their own reading of the same file, and three of them did not
understand the fused counter form ``[AVOID×7]``. On live data that hid every lesson seen two or
more times from the "top recurring" list (found 2026-12-04).

A lesson is a past record written by a person or a model. Nothing here verifies it; callers present
it as something to check, not as a fact.

Status of a whole lesson (rules/memory-protocol.md, "Lesson status"):
- ``checked``  a [VERIFIED] or [CONFIRMED] tag at the start of the entry AND a ``Verified-by:`` /
  ``Проверено:`` line in its block. It records that a check was written down, not that it was run.
- ``refuted``  a [FALSIFIED] / [REFUTED] / [RETRACTED] / [SUPERSEDED] / [DISMISSED] tag there.
  Callers no longer offer the entry; the text stays in the file.
- ``doubtful`` an explicit [HYPOTHESIS] / [UNKNOWN] / [WEAK] / [CONFLICTING] style marker.
- ``unmarked`` everything else, including all older entries: neither confirmed nor wrong.
A marker inside the body belongs to one statement there and does not set the status.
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
    r"\[(?:UNKNOWN|WEAK(?:ENED)?|HYPOTHESIS|UNVERIFIED|CONFLICTING|SPECULATIVE"
    r"|NEEDS-REAL-DATA|VERIFIED-SYNTHETIC)\b[^\]]*\]",
    re.IGNORECASE,
)
# Status tags count only inside the run of [tags] that opens the entry line, so a title that
# merely mentions [FALSIFIED] does not hide the lesson. They are matched case-sensitively:
# "[Superseded deps]" and "[Verified builds]" are category tags, not statuses.
_OPENING_TAGS_RE = re.compile(r"^[\s#>*+-]*(?:\d+[.)]\s+)?((?:\[[^\]\n]*\][\s*]*)+)")
# A refutation written after the title is not trusted enough to hide the lesson, nor ignored.
_CLOSING_TAGS_RE = re.compile(r"((?:\[[^\]\n]*\][\s*.:]*)+)$")
_CHECKED_TAGS = frozenset({"VERIFIED", "VERIFIED-REAL", "CONFIRMED", "CONFIRMED-REAL"})
_REFUTED_PREFIXES = ("FALSIFIED", "REFUTED", "RETRACTED", "SUPERSEDED", "DISMISSED")
# Past tense on purpose: the "Проверка:" line of the error-to-lesson template says HOW to check.
_CHECK_LINE_RE = re.compile(
    r"^\s*(?:[-*]\s+)?(?:\*\*)?(?:Verified-by|Проверено)(?:\*\*)?\s*[:：].*\d{4}-\d{2}-\d{2}",
    re.IGNORECASE,
)
# A line that opens with tags, dates or punctuation and then the kind, in any list form. It may be
# another lesson, so a check line below it is not credited to the entry above. It only limits that
# search: which lines are entries, and what contradicts them, does not depend on it.
_OTHER_LESSON_RE = re.compile(
    r"^(?:\s*(?:\+|\d+[.)]))?(?:\[[^\]\n]*\]|\d{4}-\d{2}-\d{2}|[\s>*_`:—–-])*?"
    r"\[(?:AVOID|REPEAT)(?:×\d+\+?)?\]"
)
_ANY_HEADING_RE = re.compile(r"^(#{1,6})\s")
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
    status: str = "unmarked"  # "checked", "refuted", "doubtful" or "unmarked"
    start: int = 0  # line numbers of the entry block: [start, end)
    end: int = 0


def _tag_words(text: str) -> list[str]:
    inner = re.findall(r"\[([^\]\n]*)\]", text)
    return [re.split(r"[\s:]", tag.strip(), maxsplit=1)[0] for tag in inner]


def header_status(line: str) -> str:
    """Status that the entry line alone claims: "refuted", "doubtful", "checked" or "unmarked".

    "checked" here is a claim; parse_entries also requires a recorded check line.
    """
    run = _OPENING_TAGS_RE.match(line)
    tags = _tag_words(run.group(1)) if run else []
    if any(tag.startswith(_REFUTED_PREFIXES) for tag in tags):
        return "refuted"
    checked = any(tag in _CHECKED_TAGS for tag in tags)
    # A refutation written after the title cannot be told apart from a mention of the tag. At
    # the end of the line it makes any entry doubtful; elsewhere it only revokes "checked".
    closing = _CLOSING_TAGS_RE.search(line.rstrip())
    late = _tag_words(line if checked else closing.group(1) if closing else "")
    # a conflict outweighs an earlier [VERIFIED]
    if _UNCONFIRMED_RE.search(line) or any(t.startswith(_REFUTED_PREFIXES) for t in late):
        return "doubtful"
    return "checked" if checked else "unmarked"


def _section_end(lines: list[str], start: int, fenced: set[int]) -> int:
    """First heading of the same or a higher level after the heading at `start`."""
    level = len(lines[start].split()[0])
    for number in range(start + 1, len(lines)):
        heading = _ANY_HEADING_RE.match(lines[number])
        if number not in fenced and heading and len(heading.group(1)) <= level:
            return number
    return len(lines)


def _block_end(lines: list[str], start: int, fenced: set[int]) -> int:
    own = _ANY_HEADING_RE.match(lines[start])
    level = len(own.group(1)) if own else 6
    for number in range(start + 1, len(lines)):
        if number in fenced:  # a "# comment" inside a code block is not a heading
            continue
        heading = _ANY_HEADING_RE.match(lines[number])
        # A deeper, untagged heading ("#### Details") is part of the entry.
        if heading and (len(heading.group(1)) <= level or _TAG_RE.search(lines[number])):
            return number
        if _LEADING_TAG_RE.match(lines[number]):
            return number
    return len(lines)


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
    refuted_until = 0  # end of the section opened by a refuted header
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
        end = _block_end(lines, number, fenced)
        status = header_status(line)
        if status == "checked":
            # an example in a code block is not a record
            body = [lines[n] for n in range(number + 1, end) if n not in fenced]
            own = next((i for i, text in enumerate(body) if _OTHER_LESSON_RE.match(text)), None)
            if not any(_CHECK_LINE_RE.match(text) for text in body):
                status = "unmarked"  # a bare tag is a claim
            elif any(
                tag.startswith((*_REFUTED_PREFIXES, "CONFLICTING"))
                for text in body
                for tag in _tag_words(text)
            ):
                status = "doubtful"  # a later line contradicts the recorded check
            elif not any(_CHECK_LINE_RE.match(text) for text in body[:own]):
                status = "unmarked"  # the only check belongs to another lesson
        if number < refuted_until and status != "refuted":
            status = "doubtful"  # nothing under a refuted header is trusted on its own
        elif status == "refuted" and _HEADER_RE.match(line):
            refuted_until = max(refuted_until, _section_end(lines, number, fenced))
        entries.append(
            Lesson(
                kind=tag.group(1),
                times=recurrence_count(line),
                severity=severity.group(1) if severity else "",
                date=date.group(1) if date else "",
                unconfirmed=status == "doubtful",
                title=line.strip().lstrip("-*# ").strip(),
                status=status,
                start=number,
                end=end,
            )
        )
    return entries


def status_note(status: str) -> str:
    """Prefix shown before a lesson. Unmarked entries get none: neither confirmed nor wrong."""
    return {"checked": "(checked) ", "doubtful": "(unconfirmed) "}.get(status, "")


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
    Unconfirmed entries are used only when nothing else is left; refuted ones never.
    At equal severity a checked lesson outranks a repeated unchecked one: the counter says how
    often something was seen, not that it is true.
    """
    remaining = [e for e in entries if e.kind == "AVOID" and e.status != "refuted"]
    rules = (
        lambda e: (
            not e.unconfirmed,
            severity_weight(e.severity),
            e.status == "checked",
            e.times,
            e.date,
        ),
        lambda e: (
            not e.unconfirmed,
            e.times,
            severity_weight(e.severity),
            e.status == "checked",
            e.date,
        ),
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
