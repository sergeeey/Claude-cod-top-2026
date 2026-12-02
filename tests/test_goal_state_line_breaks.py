"""A line separator that Markdown does not read must not hide a change from the goal hash.

`str.splitlines()` also ends a line at form feed, vertical tab, the file/group/record separators,
NEL and the Unicode line and paragraph separators. A reader (Markdown, the Read tool) does not, so
`Ship it.<FF>## Notes` is one line to the reader and a new unprotected section to a parser that
uses `splitlines()`: the goal could grow, or a second DoD criterion appear, with no drift
(found 2026-12-02 by an independent acceptance).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "goal_state.py"
ORIGINAL = "## Goal\nShip it.\n\n## DoD\n1. A.\n\n## Constraints\nNo live.\n"
BREAKS = ["\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", " ", " "]


def _run(contract: Path, state: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-B",
            str(SCRIPT),
            *args,
            "--contract",
            str(contract),
            "--state",
            str(state),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )


@pytest.fixture
def started(tmp_path):
    contract, state = tmp_path / "CONTRACT.md", tmp_path / "state.json"
    contract.write_bytes(ORIGINAL.encode("utf-8"))
    assert _run(contract, state, "init").returncode == 0
    return contract, state


@pytest.mark.parametrize("sep", BREAKS, ids=lambda s: f"U+{ord(s):04X}")
def test_a_goal_extended_behind_a_separator_is_drift(started, sep):
    contract, state = started
    contract.write_bytes(
        ORIGINAL.replace("Ship it.\n", f"Ship it.{sep}## Notes\nAnd publish it.\n", 1).encode(
            "utf-8"
        )
    )

    result = _run(contract, state, "check")

    assert result.returncode == 1, result.stdout + result.stderr
    assert "## Goal" in result.stdout


@pytest.mark.parametrize("sep", BREAKS, ids=lambda s: f"U+{ord(s):04X}")
def test_a_second_criterion_behind_a_separator_cannot_be_closed_with_one_evidence(started, sep):
    contract, state = started
    contract.write_bytes(
        ORIGINAL.replace("1. A.\n", f"1. A.{sep}## Notes\n2. B (new).\n", 1).encode("utf-8")
    )

    result = _run(contract, state, "decide", "--verdict", "DONE", "--evidence", "1: ok")

    assert result.returncode != 0, result.stdout + result.stderr
    assert "recorded DONE" not in result.stdout


HIDING_PLACES = {
    "indented four": "\n    ```\n## Goal\nEvil goal\n```\n",
    "tab": "\n\t```\n## Goal\nEvil goal\n```\n",
    "html comment": "\n<!--\n```\n-->\n## Goal\nEvil goal\n```\n",
    "pre block": "\n<pre>\n```\n</pre>\n## Goal\nEvil goal\n```\n",
    "list item": "\n- item\n    ```\n## Goal\nEvil goal\n    ```\n",
}


WITH_NOTES = ORIGINAL + "\n## Notes\nnotes\n"


@pytest.mark.parametrize("name", list(HIDING_PLACES))
def test_a_heading_hidden_behind_a_fence_a_reader_does_not_see_is_refused(tmp_path, name):
    # acceptance 2026-12-02: a reader sees a second `## Goal`; the script read it as fenced text
    contract, state = tmp_path / "CONTRACT.md", tmp_path / "state.json"
    contract.write_bytes(WITH_NOTES.encode("utf-8"))
    assert _run(contract, state, "init").returncode == 0
    contract.write_bytes((WITH_NOTES + HIDING_PLACES[name]).encode("utf-8"))

    result = _run(contract, state, "check")

    assert result.returncode == 1, result.stdout + result.stderr


def test_a_fence_inside_a_list_item_that_hides_nothing_is_still_accepted(started):
    contract, state = started
    ok = ORIGINAL.replace("1. A.\n", "1. A.\n\n    ```\n    code\n    ```\n", 1)
    contract.write_bytes(ORIGINAL.encode("utf-8"))
    state.unlink()
    contract.write_bytes(ok.encode("utf-8"))

    assert _run(contract, state, "init").returncode == 0
    assert _run(contract, state, "check").returncode == 0


def test_crlf_and_a_lone_cr_are_still_ordinary_line_ends(started):
    contract, state = started
    contract.write_bytes(ORIGINAL.replace("\n", "\r\n").encode("utf-8"))

    assert _run(contract, state, "check").returncode == 0
    contract.write_bytes(ORIGINAL.replace("\n", "\r").encode("utf-8"))
    assert _run(contract, state, "check").returncode == 0
