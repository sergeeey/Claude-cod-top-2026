"""The skill fields that act once read are a reviewed list, not an accident.

Claude Code reads a skill's frontmatter only when `---` is the first line (see
tests/test_structure.py). Once it is read, `allowed-tools` pre-approves tools while the skill is
active, `effort` sets the reasoning effort and `paths` makes the skill conditional. 32 skills had
their frontmatter hidden behind a comment, and moving it brought these fields to life unnoticed
(2026-12-02). tests/skill_acting_fields.json is the reviewed list; changing a grant means changing
that file in the same commit.
"""

import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
FIELDS = ("allowed-tools", "effort", "paths")
REVIEWED = ROOT / "tests" / "skill_acting_fields.json"


def acting_fields() -> dict[str, dict]:
    found = {}
    for path in sorted(ROOT.glob("skills/*/*/SKILL.md")):
        raw = path.read_text(encoding="utf-8").lstrip("﻿")
        # the frontmatter ends at the first line that is exactly `---`, not at any `---` in text
        block = re.match(r"---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)", raw, re.S)
        head = yaml.safe_load(block.group(1)) if block else {}
        acting = {k: (head or {})[k] for k in FIELDS if k in (head or {})}
        if acting:
            found[path.parent.name] = acting
    return found


def test_the_acting_fields_are_the_reviewed_ones():
    reviewed = json.loads(REVIEWED.read_text(encoding="utf-8"))

    assert acting_fields() == reviewed, (
        "a skill gained or lost allowed-tools, effort or paths: review it, then update "
        "tests/skill_acting_fields.json in the same commit"
    )


def test_no_skill_pre_approves_an_unscoped_shell_unless_reviewed():
    # `Bash` without a pattern allows every command while the skill is active
    reviewed = json.loads(REVIEWED.read_text(encoding="utf-8"))
    unscoped = sorted(
        name
        for name, fields in reviewed.items()
        if any(t.strip() == "Bash" for t in str(fields.get("allowed-tools", "")).split(","))
    )

    assert unscoped == sorted(UNSCOPED_BASH_REVIEWED), unscoped


# the skills that already pre-approved a bare Bash before the hidden ones were fixed
UNSCOPED_BASH_REVIEWED = [
    "boyko-goal-expansion-100",
    "boyko-hypothesis-revival",
]
