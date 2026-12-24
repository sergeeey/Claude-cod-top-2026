"""Unit tests for hooks/agent_tool_scope_guard.py.

WHY: this hook is the enforcement backstop for the memory:-field auto Write/Edit
grant (see hooks/agent_tool_scope_guard.py's own docstring) -- a bug here silently
lets a memory-bearing agent self-implement again, the exact class of failure this
hook exists to close.
"""

import io
import json
from pathlib import Path

import agent_tool_scope_guard
import pytest
from agent_tool_scope_guard import (
    _bash_looks_like_write,
    _find_declared_tools,
    _grants_unrestricted_access,
    main,
)

pytestmark = pytest.mark.security


@pytest.fixture(autouse=True)
def _no_installed_agents(monkeypatch, tmp_path_factory):
    # these tests read the repository's own agents/; definitions installed on the machine
    # outrank that folder (tests/test_agent_tool_scope_guard_discovery.py covers the order)
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    # the log path is fixed when the module is imported: without this, every denial below was
    # appended to the live ~/.claude/logs of whoever ran the tests (found 2026-12-01)
    monkeypatch.setattr(agent_tool_scope_guard, "LOG_PATH", home / "logs" / "scope.jsonl")


# a redirect that cannot write a file: the literal /dev/null target, or one numbered descriptor
# copied onto another. 76% of the real denials of Bash calls were only these.
HARMLESS = [
    "ls 2>/dev/null",
    "ls 2> /dev/null",
    "mytool >/dev/null",
    "mytool >>/dev/null",
    "mytool 1>/dev/null 2>&1",
    "mytool &>/dev/null; echo ok",
    "ruff check . 2>&1 | tail -5",
    "echo problem >&2",
    "find . -name a 2>/dev/null && ls",
    "(ls 2>/dev/null)",
    "cd repo && python -m pytest -q 2>&1",
    "mytool >/dev/null|head",
]

# everything that merely looks like one of those must stay a write
STILL_A_WRITE = [
    "echo x > report.md",
    "echo x >> report.md",
    "ls 2>errors.log",
    "echo x >/dev/nullx",
    "echo x >/dev/null/../tmp/x",
    "echo x >/dev/tcp/host/80",
    "echo x >&out.txt",
    "echo x >& out.txt",
    "echo x >&$fd",
    "echo x 2>&1>out",
    "echo x >&2>out",
    "echo x >&10x",
    "exec 3>trace.log",
    "cat >|out",
    "echo x &>out",
    'cat >"$target"',
    "cat >$(mktemp)",
    "cat > >(tee log)",
    "echo x >/dev/null$SUFFIX",
    "echo x >/dev/null'x'",
    'echo x >/dev/null"x"',
    "echo x >/dev/null{,x}",
    "echo x >/dev/null*",
    "echo x >/dev/null\\\nx",
    "echo x >/dev/null\rx",
    "echo x \\>/dev/null",
    "bash -c 'cat > out' 2>/dev/null",
    'sh -c "cat >out" 2>&1',
    "echo '>' x",
    "t'e'e out 2>/dev/null",
    "cp a b 2>/dev/null",
    "mv a b 2>&1",
    "sed -i s/a/b/ f >/dev/null",
    "dd of=out 2>/dev/null",
    "curl -o out url 2>/dev/null",
    "cat <<EOF >out 2>&1\nbody\nEOF",
    # removing the redirect must not turn the text before it into a heredoc that hides
    # the lines after it (found by the independent review, 2026-12-02)
    'echo "<<- >/dev/null EOF"\necho x > f',
    'echo "<< 2>&1 X"\ncp a b',
    # in cmd and PowerShell /dev/null is an ordinary path
    'cmd //c "echo x >/dev/null "',
    'powershell -c "echo x > /dev/null;"',
    'pwsh -Command "echo x >/dev/null"',
]


class TestHarmlessRedirects:
    @pytest.mark.parametrize("command", HARMLESS)
    def test_a_redirect_that_cannot_write_a_file_is_not_a_write(self, command):
        assert not _bash_looks_like_write(command)

    @pytest.mark.parametrize("command", STILL_A_WRITE)
    def test_anything_else_stays_a_write(self, command):
        assert _bash_looks_like_write(command)


class TestFindDeclaredTools:
    def test_boyko_agent_excludes_edit_write(self):
        declared = _find_declared_tools("boyko-agent")
        assert declared is not None
        assert "Edit" not in declared
        assert "Write" not in declared
        assert "Read" in declared

    def test_builder_includes_edit_write(self):
        declared = _find_declared_tools("builder")
        assert declared is not None
        assert "Edit" in declared
        assert "Write" in declared

    def test_reviewer_excludes_edit_write(self):
        declared = _find_declared_tools("reviewer")
        assert declared is not None
        assert "Edit" not in declared
        assert "Write" not in declared

    def test_unknown_agent_returns_none(self):
        assert _find_declared_tools("totally-unknown-agent-xyz") is None

    def test_agent_paren_syntax_not_counted_as_a_tool(self):
        # boyko-agent's tools: line includes "Agent(explorer, verifier, ...)" --
        # none of those sub-agent names must leak into the declared tool set.
        declared = _find_declared_tools("boyko-agent")
        assert "explorer" not in declared
        assert "verifier" not in declared


class TestGrantsUnrestrictedAccess:
    """Real bug (found 2026-09-02, cross-project Adversarial Verification
    Benchmark run): `tools: All tools` (no comma) parses to the single-element
    set {"all tools"}, which fails a literal `"Write" in declared` check --
    every Edit/Write call from an agent declaring unrestricted access was
    denied unconditionally. 15 of 16 parallel skeptic sub-calls in that
    benchmark hit this exact denial.
    """

    def test_all_tools_shorthand_is_unrestricted(self):
        assert _grants_unrestricted_access({"All tools"})

    def test_bare_all_is_unrestricted(self):
        assert _grants_unrestricted_access({"All"})

    def test_asterisk_is_unrestricted(self):
        assert _grants_unrestricted_access({"*"})

    def test_case_and_whitespace_insensitive(self):
        assert _grants_unrestricted_access({"  ALL TOOLS  "})

    def test_enumerated_allowlist_is_not_unrestricted(self):
        assert not _grants_unrestricted_access({"Read", "Edit", "Write"})

    def test_empty_set_is_not_unrestricted(self):
        assert not _grants_unrestricted_access(set())


class TestBashLooksLikeWrite:
    """Direct tests for the pattern detector, isolated from agent-scope logic --
    catches a regex/substring regression without needing a full main() call."""

    def test_redirect_variants(self):
        assert _bash_looks_like_write("echo hi > file.txt")
        assert _bash_looks_like_write("echo hi >> file.txt")
        assert _bash_looks_like_write("mytool 1> out.log")
        assert _bash_looks_like_write("cmd 2> err.log")

    def test_tee_cp_mv_sed(self):
        assert _bash_looks_like_write("git log | tee out.txt")
        assert _bash_looks_like_write("cp a.txt b.txt")
        assert _bash_looks_like_write("mv a.txt b.txt")
        assert _bash_looks_like_write("sed -i 's/x/y/' file.txt")

    def test_plain_read_only_commands_do_not_match(self):
        # Negative control -- the whole point of the conditional gate is that
        # ordinary read-only Bash (exactly what boyko-agent needs for its real
        # job) must never trip this.
        assert not _bash_looks_like_write("git log --oneline -5")
        assert not _bash_looks_like_write("git status --short")
        assert not _bash_looks_like_write("gh pr checks 251")
        assert not _bash_looks_like_write("grep -rn pattern file.py")
        assert not _bash_looks_like_write("ls -la")
        assert not _bash_looks_like_write("git diff --stat")

    def test_quote_split_tee_cp_mv_sed_still_match(self):
        # Regression (falsification-pilot 20260824, follow-up sweep): bash
        # concatenates adjacent quoted/unquoted fragments into one word, so
        # these execute identically to their unquoted forms in
        # test_tee_cp_mv_sed above -- but the raw substring scan missed all
        # four, which meant main() would allow the write with NO scope check
        # at all (structurally the same full-bypass shape as the
        # permission_policy.py sensitive-path finding this fix is modeled
        # on). Independently reproduced before this fix.
        assert _bash_looks_like_write("t'e'e /tmp/x.txt")
        assert _bash_looks_like_write("c'p' secret.txt /tmp/leak.txt")
        assert _bash_looks_like_write("m'v' a.txt b.txt")
        assert _bash_looks_like_write("sed -'i' 's/a/b/' file.py")

    def test_curl_wget_rsync_perl_now_match(self):
        """Regression for bottleneck #3 (/boyko-project-radar autonomy-
        subsystem scan, 2026-08-29, independently confirmed by two scanners):
        these four were a full bypass of this hook's scope check before the
        pattern expansion -- an agent without Write/Edit could exfiltrate or
        overwrite a file with any of them and this function returned False,
        same full-bypass shape as the tee/cp/mv/sed quote-split gap above.
        (dd is covered separately in TestDdWritesFile below -- it needs a
        structural check, not a substring, see that class's docstring.)"""
        assert _bash_looks_like_write("curl -o /tmp/out.txt https://example.com")
        assert _bash_looks_like_write("curl --output out.txt https://example.com")
        assert _bash_looks_like_write("wget -O /tmp/out.txt https://example.com")
        assert _bash_looks_like_write("wget --output-document out.txt https://example.com")
        assert _bash_looks_like_write("rsync -a src/ dest/")
        assert _bash_looks_like_write("perl -i -pe 's/x/y/' file.py")

    def test_package_manager_install_is_not_a_false_positive(self):
        """Negative control for the SPECIFIC risk the new patterns had to
        avoid: `install` was deliberately NOT added as a bare pattern
        because it collides with pip/npm/apt's `install` subcommand, which
        is not a file-scope write this hook is meant to gate. If this ever
        starts failing, someone added a bare "install" substring back in --
        that would false-positive-block every agent's dependency install."""
        assert not _bash_looks_like_write("pip install requests")
        assert not _bash_looks_like_write("npm install --save-dev jest")
        assert not _bash_looks_like_write("apt install -y curl")


class TestDdWritesFile:
    """dd needed a structural check, not a substring, because dd's write
    flag (`of=`) collides with any other command that merely has a token
    starting with "of=". Caught in independent review, 2026-08-29: this
    file's FIRST dd fix used a bare "dd of=" substring (missed `dd if=x
    of=y`, the more common flag ordering -- dd's flags are unordered); the
    SECOND fix used a leading-space " of=" token-boundary match (fixed the
    ordering bug, but then false-positived on `echo 'of=value'`, since it
    never confirmed the command's actual executable is dd at all). This
    third version splits into statements (pipe/chain-aware, same splitter
    the rest of this file's checks use) and requires the statement's own
    first token to actually BE dd (bare or path-qualified) before treating
    an `of=` argument in that same statement as a write."""

    def test_dd_write_detected_of_after_if(self):
        assert _bash_looks_like_write("dd if=input.img of=output.img")

    def test_dd_write_detected_of_before_if(self):
        """dd's flags are unordered -- of= first must match just as well as
        if= first. This exact ordering was the bug in the first fix."""
        assert _bash_looks_like_write("dd of=output.img if=input.img")

    def test_dd_read_only_no_of_flag_allowed(self):
        assert not _bash_looks_like_write("dd if=input.img status=progress")

    def test_dd_read_only_piped_allowed(self):
        assert not _bash_looks_like_write("dd if=/dev/sda bs=1M count=1 | md5sum")

    def test_curl_url_containing_of_equals_allowed(self):
        """The exact false-positive the leading-space " of=" version
        introduced: a URL query string containing "of=" is not a dd
        invocation and must not match."""
        assert not _bash_looks_like_write("curl 'https://host/?of=value'")

    def test_echo_of_equals_allowed(self):
        """The second exact false-positive independently caught in review:
        `echo 'of=value'` has a token starting with "of=" but the command
        is echo, not dd -- must not match."""
        assert not _bash_looks_like_write("echo 'of=value'")

    def test_unrelated_proof_flag_allowed(self):
        """A flag that merely CONTAINS "of=" as a substring (--pro-of=) but
        isn't dd's own of= flag at all -- must not match regardless."""
        assert not _bash_looks_like_write("python tool.py --proof=value")

    def test_dd_piped_from_another_command_still_detected(self):
        """dd as the SECOND command in a pipe (not the first token of the
        whole line) must still be recognized -- split_shell_statements
        splits on | too, so dd's own statement starts fresh at "dd"."""
        assert _bash_looks_like_write("cat input.img | dd of=/dev/sdb")

    def test_quote_split_does_not_break_ordinary_quoted_commands(self):
        # WHY: the dequote-before-scan fix must not become a new source of
        # false positives on everyday quoted commands with no write pattern.
        assert not _bash_looks_like_write("git commit -m 'fix: something'")
        assert not _bash_looks_like_write("echo 'hello world'")


class TestMain:
    def _call_main(self, monkeypatch, data: dict) -> dict:
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(data)))
        from io import StringIO

        buf = StringIO()
        monkeypatch.setattr("sys.stdout", buf)
        main()
        # silence means: no decision, the native permission flow decides (B2)
        return json.loads(buf.getvalue()) if buf.getvalue().strip() else {}

    def test_boyko_agent_edit_denied(self, monkeypatch):
        result = self._call_main(
            monkeypatch, {"agent_type": "boyko-agent", "tool_name": "Edit", "tool_input": {}}
        )
        assert result["hookSpecificOutput"]["permissionDecision"] == "deny"
        assert "boyko-agent" in result["hookSpecificOutput"]["permissionDecisionReason"]

    def test_boyko_agent_write_denied(self, monkeypatch):
        result = self._call_main(
            monkeypatch, {"agent_type": "boyko-agent", "tool_name": "Write", "tool_input": {}}
        )
        assert result["hookSpecificOutput"]["permissionDecision"] == "deny"

    def test_builder_edit_allowed(self, monkeypatch):
        result = self._call_main(
            monkeypatch, {"agent_type": "builder", "tool_name": "Edit", "tool_input": {}}
        )
        assert result == {}

    def test_no_agent_type_allowed(self, monkeypatch):
        # Main session, not a subagent -- must never be gated.
        result = self._call_main(monkeypatch, {"tool_name": "Edit", "tool_input": {}})
        assert result == {}

    def test_all_tools_frontmatter_allows_edit_end_to_end(self, monkeypatch, tmp_path):
        """Hermetic reproduction of the real 2026-09-02 incident: an agent
        whose frontmatter says `tools: All tools` (no comma -- unlike an
        enumerated list) must have Edit/Write allowed, not denied. Uses a
        synthetic agent file + monkeypatched _agent_dirs rather than a real
        personal agent (e.g. skeptic.md), which is not tracked in this repo
        and would make the test machine-dependent."""
        agent_file = tmp_path / "unrestricted-test-agent.md"
        agent_file.write_text(
            "---\nname: unrestricted-test-agent\ntools: All tools\n---\nBody.\n",
            encoding="utf-8",
        )
        monkeypatch.setattr(agent_tool_scope_guard, "_agent_dirs", lambda: [tmp_path])
        result = self._call_main(
            monkeypatch,
            {"agent_type": "unrestricted-test-agent", "tool_name": "Edit", "tool_input": {}},
        )
        assert result == {}

    def test_bash_with_no_command_allowed(self, monkeypatch):
        # Empty tool_input (no command field) must not crash or false-positive.
        result = self._call_main(
            monkeypatch, {"agent_type": "boyko-agent", "tool_name": "Bash", "tool_input": {}}
        )
        assert result == {}

    def test_bash_readonly_command_allowed_for_readonly_agent(self, monkeypatch):
        # THE critical negative control: boyko-agent's real, legitimate use of
        # Bash (git/gh checks) must still pass through untouched.
        result = self._call_main(
            monkeypatch,
            {
                "agent_type": "boyko-agent",
                "tool_name": "Bash",
                "tool_input": {"command": "git log --oneline -20"},
            },
        )
        assert result == {}

    def test_bash_redirect_denied_for_readonly_agent(self, monkeypatch):
        # The gap this whole change closes: echo/redirect from an agent with no
        # declared Write/Edit must now be denied, not silently pass through.
        result = self._call_main(
            monkeypatch,
            {
                "agent_type": "boyko-agent",
                "tool_name": "Bash",
                "tool_input": {"command": "echo findings > report.md"},
            },
        )
        assert result["hookSpecificOutput"]["permissionDecision"] == "deny"
        assert "Write/Edit" in result["hookSpecificOutput"]["permissionDecisionReason"]

    def test_bash_tee_denied_for_readonly_agent(self, monkeypatch):
        result = self._call_main(
            monkeypatch,
            {
                "agent_type": "reviewer",
                "tool_name": "Bash",
                "tool_input": {"command": "git log | tee /tmp/out.txt"},
            },
        )
        assert result["hookSpecificOutput"]["permissionDecision"] == "deny"

    def test_bash_write_pattern_allowed_for_agent_with_write(self, monkeypatch):
        # An agent that DOES declare Write/Edit (e.g. builder) must not be
        # blocked from Bash-based file writes -- the gate is about Write/Edit
        # capability, not about banning redirects universally.
        result = self._call_main(
            monkeypatch,
            {
                "agent_type": "builder",
                "tool_name": "Bash",
                "tool_input": {"command": "echo done > status.txt"},
            },
        )
        assert result == {}

    def test_unknown_agent_fails_open(self, monkeypatch):
        result = self._call_main(
            monkeypatch,
            {"agent_type": "totally-unknown-agent-xyz", "tool_name": "Edit", "tool_input": {}},
        )
        assert result == {}

    def test_reviewer_edit_denied(self, monkeypatch):
        result = self._call_main(
            monkeypatch, {"agent_type": "reviewer", "tool_name": "Edit", "tool_input": {}}
        )
        assert result["hookSpecificOutput"]["permissionDecision"] == "deny"

    def test_empty_stdin_no_crash(self, monkeypatch):
        monkeypatch.setattr("sys.stdin", io.StringIO("{}"))
        main()  # must not raise
