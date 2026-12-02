"""redact.py either masks within the hook's time limit or blocks the call.

Found by the acceptance of 1646c55: 150 KB of repeated "eyJ" took 21 s against a 10 s timeout,
and a timed-out hook does not block, so the e-mail address went out unmasked.
"""

from __future__ import annotations

import io
import json
import random
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest
import redact

pytestmark = pytest.mark.security

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "redact.py"
# the two forms as the previous release wrote them: the new ones must mask exactly the same
OLD_JWT = r"eyJ[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]{10,}"
OLD_SLACK = r"\b(xoxb-[a-zA-Z0-9-]{50,})\b"


def _pattern(label: str) -> str:
    return next(p for p, replacement in redact.PATTERNS if replacement == label)


def _new(label: str, text: str) -> str:
    return re.sub(_pattern(label), lambda m: (m.groupdict().get("keep") or "") + label, text)


@pytest.mark.parametrize(
    ("label", "old", "pieces"),
    [
        (
            "[REDACTED:JWT]",
            OLD_JWT,
            ["eyJ", "yJ", ".", ".", "a" * 9, "b" * 11, "-", "_", " ", "[", "eyJ" + "c" * 10],
        ),
        (
            "[REDACTED:SLACK_TOKEN]",
            OLD_SLACK,
            ["xoxb-", "xo", "xb-", "-", "_", "a" * 23, "1" * 31, " ", ".", "é", "\n"],
        ),
    ],
)
def test_the_rewritten_forms_mask_exactly_what_the_old_ones_did(label, old, pieces):
    rng = random.Random(20261129)
    matched = 0
    for _ in range(20_000):
        text = "".join(rng.choice(pieces) for _ in range(rng.randint(1, 22)))
        expected = re.sub(old, lambda _m: label, text)
        matched += expected != text
        assert _new(label, text) == expected, repr(text)
    assert matched > 200, "the corpus must exercise real matches"


@pytest.mark.parametrize(
    "unit",
    [
        "eyJ",
        "xoxb-",
        "eyJ-",
        "a@",
        "a.a@a.",
        "aaaa@" + "a." * 130,
        "x",
        "+7",
        "sk-",
        "token=",
        "9999 ",
        "-xoxb",
    ],
)
def test_the_largest_accepted_input_is_masked_well_inside_the_timeout(unit):
    text = (unit * (redact.MAX_TOTAL_CHARS // len(unit)))[: redact.MAX_TOTAL_CHARS]

    started = time.perf_counter()
    redact.redact(text)
    elapsed = time.perf_counter() - started

    assert elapsed < 6.0, f"{unit!r}: {elapsed:.1f} s"


def _run(payload: dict) -> tuple[dict, float]:
    started = time.perf_counter()
    done = subprocess.run(
        [sys.executable, str(SCRIPT)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        timeout=60,
    )
    elapsed = time.perf_counter() - started
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)["hookSpecificOutput"] if done.stdout.strip() else {}
    return out, elapsed


@pytest.mark.parametrize("where", ["one-string", "many-strings", "keys"])
def test_an_input_over_the_limit_is_blocked_not_sent(where):
    half = redact.MAX_TOTAL_CHARS // 2 + 1
    tool_input = {
        "one-string": {"note": "x" * (redact.MAX_TOTAL_CHARS + 1)},
        "many-strings": {"notes": ["x" * half, "y" * half]},
        "keys": {"x" * half: "y" * half},
    }[where]

    out, elapsed = _run({"tool_name": "mcp__x__y", "tool_input": tool_input})

    assert out["permissionDecision"] == "deny"
    assert "too large" in out["permissionDecisionReason"]
    assert "updatedInput" not in out
    assert elapsed < 8


def test_the_case_the_acceptance_found_is_masked_in_time():
    note = "eyJ" * 50_000 + " owner@example.com"

    out, elapsed = _run({"tool_name": "mcp__x__y", "tool_input": {"note": note}})

    assert elapsed < 8, f"{elapsed:.1f} s"
    assert "owner@example.com" not in out["updatedInput"]["note"]


def test_an_input_at_the_limit_is_still_masked(monkeypatch):
    note = "a" * (redact.MAX_TOTAL_CHARS - 40) + " owner@example.com"
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"tool_input": {"note": note}})))
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)

    with pytest.raises(SystemExit):
        redact.main()

    assert "REDACTED:EMAIL" in out.getvalue()
