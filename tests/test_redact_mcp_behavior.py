"""Regression test for scripts/redact.py's main() — the actual PreToolUse
stdin-to-stdout wiring, not just the pure redact()/clean() functions.

WHY this file exists: tests/test_redact.py only ever exercised redact(),
clean(), should_exclude() as pure functions. Nothing tested main()'s actual
stdin/stdout contract with Claude Code. A live behavioral probe against a
real Claude Code session (2026-07-01) proved the ORIGINAL main() — which
printed json.dumps(clean(data)) as a bare top-level object — never redacted
anything reaching the downstream MCP tool: a fake email and fake token
written through mcp__obsidian-vault__write_note came back completely raw.
This test pins the fixed behavior (hookSpecificOutput.updatedInput) so that
regression can never again reach production silently.
"""

import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from unittest import mock

import pytest
import redact

pytestmark = pytest.mark.security


def _run_main(tool_input: dict, extra_envelope: dict | None = None) -> tuple[int, str]:
    """Run redact.main() with a Claude Code PreToolUse-shaped stdin envelope."""
    stdin_data = {
        "tool_name": "mcp__obsidian-vault__write_note",
        "tool_input": tool_input,
        "session_id": "test-session",
        **(extra_envelope or {}),
    }
    captured_stdout = io.StringIO()
    exit_code = None
    with mock.patch("sys.stdin", io.StringIO(json.dumps(stdin_data))):
        with mock.patch("sys.stdout", captured_stdout):
            try:
                redact.main()
            except SystemExit as exc:
                exit_code = exc.code if isinstance(exc.code, int) else 0
    return exit_code, captured_stdout.getvalue()


class TestRedactMutationReachesUpdatedInput:
    """The exact scenario from the live probe: fake email + fake token."""

    def test_email_is_redacted_in_updated_input(self):
        exit_code, stdout = _run_main({"content": "contact: audit.redact.probe@example.com"})
        assert exit_code == 0
        output = json.loads(stdout)
        updated = output["hookSpecificOutput"]["updatedInput"]
        assert "[REDACTED:EMAIL]" in updated["content"]
        assert "audit.redact.probe@example.com" not in updated["content"]

    def test_secret_assignment_is_redacted_in_updated_input(self):
        exit_code, stdout = _run_main({"content": "token: sk-TESTMUTATIONPROBEAAAAAAAAAAAAAAAA"})
        assert exit_code == 0
        output = json.loads(stdout)
        updated = output["hookSpecificOutput"]["updatedInput"]
        assert "sk-TESTMUTATIONPROBEAAAAAAAAAAAAAAAA" not in updated["content"]
        assert "[REDACTED" in updated["content"]

    def test_clean_content_passes_through_unchanged(self):
        exit_code, stdout = _run_main({"content": "no secrets here"})
        assert exit_code == 0
        assert stdout == ""  # nothing to redact: no rewrite, no decision (B2/B3)


class TestOutputSchemaShape:
    """Pin the exact envelope shape — the bug was entirely about this shape."""

    def test_uses_hook_specific_output_not_bare_tool_input(self):
        _, stdout = _run_main({"content": "probe@example.com"})
        output = json.loads(stdout)
        assert "hookSpecificOutput" in output
        assert "tool_input" not in output  # the broken legacy shape

    def test_updated_input_does_not_include_envelope_noise(self):
        """The original bug: redact.py dumped the WHOLE envelope (session_id,
        tool_name, etc.) back out. updatedInput must contain ONLY the
        tool_input payload, not the surrounding envelope."""
        _, stdout = _run_main(
            {"content": "probe@example.com"}, extra_envelope={"hook_event_name": "PreToolUse"}
        )
        output = json.loads(stdout)
        updated = output["hookSpecificOutput"]["updatedInput"]
        assert "session_id" not in updated
        assert "tool_name" not in updated
        assert "hook_event_name" not in updated
        assert updated == {"content": "[REDACTED:EMAIL]"}

    def test_never_answers_the_permission_question(self):
        """redact.py rewrites; whether the call may run is not its decision (B2)."""
        _, stdout = _run_main({"content": "probe@example.com"})
        output = json.loads(stdout)
        assert "permissionDecision" not in output["hookSpecificOutput"]


def _run_raw(payload: str) -> str:
    captured = io.StringIO()
    with mock.patch("sys.stdin", io.StringIO(payload)), mock.patch("sys.stdout", captured):
        try:
            redact.main()
        except SystemExit as exc:
            assert exc.code in (0, None)
    return captured.getvalue()


class TestMalformedInput:
    def test_what_cannot_be_read_is_not_sent(self):
        """An envelope that cannot be parsed cannot be redacted, so the call is blocked."""
        decision = json.loads(_run_raw("not valid json {{{"))["hookSpecificOutput"]
        assert decision["permissionDecision"] == "deny"
        assert "not sent" in decision["permissionDecisionReason"]

    def test_input_too_deep_to_parse_is_not_sent(self):
        deep = '{"tool_input": ' + "[" * 200_000 + "]" * 200_000 + "}"
        decision = json.loads(_run_raw(deep))["hookSpecificOutput"]
        assert decision["permissionDecision"] == "deny"

    def test_a_byte_order_mark_does_not_disable_redaction(self):
        payload = "\ufeff" + json.dumps({"tool_input": {"content": "probe@example.com"}})
        output = json.loads(_run_raw(payload))["hookSpecificOutput"]
        assert output["updatedInput"] == {"content": "[REDACTED:EMAIL]"}


class TestNestedToolInput:
    def test_nested_dict_and_list_values_are_redacted(self):
        exit_code, stdout = _run_main(
            {
                "notes": [
                    {"body": "email me at leaked.probe@example.com"},
                    {"body": "no pii"},
                ]
            }
        )
        assert exit_code == 0
        output = json.loads(stdout)
        notes = output["hookSpecificOutput"]["updatedInput"]["notes"]
        assert "[REDACTED:EMAIL]" in notes[0]["body"]
        assert notes[1]["body"] == "no pii"


class TestRedactionFailureBlocksTheCall:
    def test_input_that_cannot_be_redacted_is_not_sent(self):
        deep: object = "probe@example.com"
        for _ in range(800):
            deep = [deep]
        with mock.patch("redact.clean", side_effect=RecursionError):
            exit_code, stdout = _run_main({"content": deep})
        assert exit_code in (0, None)
        decision = json.loads(stdout)["hookSpecificOutput"]
        assert decision["permissionDecision"] == "deny"
        assert "RecursionError" in decision["permissionDecisionReason"]


def test_the_script_runs_without_the_hook_library_and_keeps_non_latin_text(tmp_path):
    # review 2026-11-27: an upgraded installation can hold an older hooks/lib; and without
    # PYTHONUTF8 the console code page corrupted Cyrillic input
    alone = tmp_path / "scripts" / "redact.py"
    alone.parent.mkdir()
    alone.write_bytes(Path(redact.__file__).read_bytes())
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}
    name = "\u0418\u0432\u0430\u043d"
    payload = {"tool_input": {"content": f"{name} probe@example.com"}}

    result = subprocess.run(
        [sys.executable, "-S", "-X", "utf8=0", str(alone)],
        input=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        capture_output=True,
        env=env,
        cwd=tmp_path,
        timeout=30,
    )

    assert result.returncode == 0, result.stderr
    output = json.loads(result.stdout)["hookSpecificOutput"]
    assert output["updatedInput"] == {"content": f"{name} [REDACTED:EMAIL]"}


def test_long_dotted_text_is_redacted_well_inside_the_hook_timeout():
    text = "a.b-c." * 40_000 + " probe@example.com"
    started = time.monotonic()

    redacted = redact.redact(text)

    assert time.monotonic() - started < 5
    assert redacted.endswith(" [REDACTED:EMAIL]")


@pytest.mark.parametrize("length", [64, 65, 300])
def test_an_over_long_address_still_loses_its_domain(length):
    redacted = redact.redact("to " + "a" * length + "@example.com now")

    assert "@example.com" not in redacted
    assert "[REDACTED:EMAIL] now" in redacted
