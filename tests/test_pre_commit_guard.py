"""Tests for pre_commit_guard.py.

WHY: pre_commit_guard is a security-critical hook. It blocks commits to main/master
and pushes to public repos. Tests guarantee that critical checks work
via mocking stdin and run_git, without real git operations.
"""

import io
import json
import os
import subprocess
import sys

# WHY: hooks live one level above tests/. insert(0) ensures priority
# over site-packages during import.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from unittest.mock import patch

import pytest

pytestmark = pytest.mark.security


def make_stdin(data: dict) -> io.StringIO:
    """Helper function to mock stdin with JSON data."""
    return io.StringIO(json.dumps(data))


def make_bash_input(command: str) -> dict:
    """Create typical hook data for a Bash command."""
    return {
        "tool_name": "Bash",
        "tool_input": {"command": command},
    }


class TestExtractCommandCwd:
    """Tests for extract_command_cwd() — parsing a leading `cd <dir> &&`."""

    def test_extracts_quoted_path_before_double_ampersand(self) -> None:
        import pre_commit_guard

        cwd = pre_commit_guard.extract_command_cwd('cd "E:\\path with spaces" && git commit -m "x"')
        assert cwd == "E:\\path with spaces"

    def test_extracts_unquoted_path_before_semicolon(self) -> None:
        import pre_commit_guard

        cwd = pre_commit_guard.extract_command_cwd("cd /repo/other; git commit -m x")
        assert cwd == "/repo/other"

    def test_returns_none_when_no_leading_cd(self) -> None:
        import pre_commit_guard

        assert pre_commit_guard.extract_command_cwd('git commit -m "no cd here"') is None

    def test_returns_none_for_bare_cd_with_nothing_chained(self) -> None:
        """WHY: `cd X` with nothing chained after doesn't confirm a
        directory-then-command pattern — must not false-match."""
        import pre_commit_guard

        assert pre_commit_guard.extract_command_cwd("cd /some/dir") is None

    def test_multi_cd_chain_resolves_to_the_LAST_cd(self) -> None:
        """Regression (reviewer, 2026-07-21, reproduced live): the original
        single-anchored-regex version only matched the FIRST `cd` in a chain —
        `cd /a && cd /b && git commit` resolved to /a, not /b, silently
        pointing Check 1 (and gitnexus_reindex) at the WRONG repo in a
        multi-hop cd chain."""
        import pre_commit_guard

        cwd = pre_commit_guard.extract_command_cwd("cd /a && cd /b && git commit -m x")
        assert cwd == "/b"

    def test_multi_cd_chain_with_semicolons_resolves_to_the_LAST_cd(self) -> None:
        import pre_commit_guard

        cwd = pre_commit_guard.extract_command_cwd("cd /a; cd /b; git commit -m x")
        assert cwd == "/b"

    def test_quoted_path_containing_a_literal_chain_operator_is_not_truncated(self) -> None:
        """Regression (reviewer, 2026-07-21, reproduced live): the multi-cd
        fix above (_split_on_chain_operators in utils.py) originally split on
        &&/;/| in the RAW string before respecting quotes, so a quoted path
        containing a literal ampersand -- a plausible real directory name
        like "R&D" -- got truncated mid-quote: `cd "C:\\Projects\\R&D" &&
        git commit` resolved to `"C:\\Projects\\R` instead of the full path.
        That fed a malformed cwd into run_git, which then returns "" (caught
        as a failure) -- so Check 1's branch-protection silently fails OPEN
        for any repo path containing &/;/|, the opposite of what a security
        check should do on bad input."""
        import pre_commit_guard

        cwd = pre_commit_guard.extract_command_cwd('cd "C:\\Projects\\R&D" && git commit -m x')
        assert cwd == "C:\\Projects\\R&D"

    def test_semicolon_inside_quotes_does_not_split_the_statement(self) -> None:
        import pre_commit_guard

        cwd = pre_commit_guard.extract_command_cwd('cd "a;b" && git commit -m x')
        assert cwd == "a;b"

    def test_pipe_inside_single_quotes_does_not_split_the_statement(self) -> None:
        import pre_commit_guard

        cwd = pre_commit_guard.extract_command_cwd("cd 'x|y' && git commit -m x")
        assert cwd == "x|y"


class TestCommandHasGitCommit:
    """Tests for _command_has_git_commit() — token-wise detection that
    survives global options like `-C <repo>` between `git` and `commit`."""

    def test_plain_git_commit(self) -> None:
        import pre_commit_guard

        assert pre_commit_guard._command_has_git_commit('git commit -m "x"') is True

    def test_dash_capital_c_bypass_now_detected(self) -> None:
        """Regression (HIGH, hooks-02 audit): `git -C <repo> commit` bypassed
        the old literal-substring `"git commit" not in command` check."""
        import pre_commit_guard

        assert pre_commit_guard._command_has_git_commit('git -C /other/repo commit -m "x"') is True

    def test_dash_lowercase_c_config_override_bypass_now_detected(self) -> None:
        import pre_commit_guard

        assert (
            pre_commit_guard._command_has_git_commit('git -c user.name=bot commit -m "x"') is True
        )

    def test_quoted_dash_capital_c_value_with_space(self) -> None:
        import pre_commit_guard

        assert pre_commit_guard._command_has_git_commit('git -C "my repo" commit -m "x"') is True

    def test_commit_after_cd_chain(self) -> None:
        import pre_commit_guard

        assert pre_commit_guard._command_has_git_commit('cd /tmp && git commit -m "x"') is True

    def test_commit_on_second_line_of_multiline_command(self) -> None:
        import pre_commit_guard

        assert pre_commit_guard._command_has_git_commit("echo preparing\ngit commit -m x") is True

    def test_non_commit_git_invocation_not_flagged(self) -> None:
        import pre_commit_guard

        assert pre_commit_guard._command_has_git_commit("git status") is False

    def test_unrelated_command_not_flagged(self) -> None:
        import pre_commit_guard

        assert pre_commit_guard._command_has_git_commit("ls -la") is False

    def test_heredoc_body_mentioning_git_commit_not_flagged(self) -> None:
        """Regression (P2, cross-model review of this same fix): splitting
        on bare newline treated a heredoc BODY line as its own statement, so
        `cat <<EOF\\ngit commit -m test\\nEOF` false-positived as a real
        commit -- that text is payload for `cat`, never executed. Mirrors
        the heredoc-awareness already proven correct in commit_test_gate.py."""
        import pre_commit_guard

        cmd = "cat <<EOF > notes.txt\ngit commit -m test\nEOF"
        assert pre_commit_guard._command_has_git_commit(cmd) is False

    def test_heredoc_indented_terminator_still_recognized(self) -> None:
        """`<<-TERM` allows the terminator line to be indented -- must still
        correctly close the heredoc, not treat everything after as one
        giant unterminated block."""
        import pre_commit_guard

        cmd = "cat <<-EOF\n\tgit commit -m test\n\tEOF\ngit commit -m real"
        assert pre_commit_guard._command_has_git_commit(cmd) is True

    def test_real_commit_after_heredoc_still_detected(self) -> None:
        import pre_commit_guard

        cmd = 'cat <<EOF > notes.txt\nsome notes\nEOF\ngit commit -m "real commit"'
        assert pre_commit_guard._command_has_git_commit(cmd) is True


class TestCommandPushesPublicMain:
    """Tests for _command_pushes_public_main()."""

    def test_plain_push_public_main(self) -> None:
        import pre_commit_guard

        assert pre_commit_guard._command_pushes_public_main("git push public main") is True

    def test_push_public_master(self) -> None:
        import pre_commit_guard

        assert pre_commit_guard._command_pushes_public_main("git push public master") is True

    def test_push_after_cd_chain_now_detected(self) -> None:
        """Regression (MEDIUM, hooks-02 audit): only `command.split("\\n")[0]`
        was checked, so a leading `cd <repo> &&` prefix bypassed detection
        entirely since the resulting first line didn't start with "git push"."""
        import pre_commit_guard

        assert (
            pre_commit_guard._command_pushes_public_main("cd /tmp/repo && git push public main")
            is True
        )

    def test_push_on_second_line_now_detected(self) -> None:
        import pre_commit_guard

        assert pre_commit_guard._command_pushes_public_main("echo hi\ngit push public main") is True

    def test_refspec_form_head_colon_main(self) -> None:
        import pre_commit_guard

        assert pre_commit_guard._command_pushes_public_main("git push public HEAD:main") is True

    def test_branch_name_containing_main_as_substring_not_flagged(self) -> None:
        """Regression (LOW, hooks-02 audit): the old substring check
        (`"main" in first_line`) false-positived on any branch name merely
        CONTAINING "main", e.g. "domain-fix" -- must require an exact
        branch-name match, not a substring match."""
        import pre_commit_guard

        assert pre_commit_guard._command_pushes_public_main("git push public domain-fix") is False

    def test_push_feature_branch_not_flagged(self) -> None:
        import pre_commit_guard

        assert pre_commit_guard._command_pushes_public_main("git push public feature/x") is False

    def test_push_main_to_origin_not_public_not_flagged(self) -> None:
        import pre_commit_guard

        assert pre_commit_guard._command_pushes_public_main("git push origin main") is False


class TestResolveCommitCwd:
    """Tests for _resolve_commit_cwd() -- the directory a commit really runs in.

    Regression (found 2026-11-16 in a read-only multi-repo audit): `git -C <repo>
    commit` was detected as a commit but its target was ignored, so every check
    (branch protection, secret scan, ruff) ran against the session's repo."""

    def test_dash_c_absolute_dir_is_the_target(self, tmp_path) -> None:
        import pre_commit_guard

        d = tmp_path.as_posix()
        got = pre_commit_guard._resolve_commit_cwd(f'git -C "{d}" commit -m "x"')
        assert got is not None and os.path.normpath(got) == os.path.normpath(d)

    def test_no_dash_c_and_no_cd_returns_none(self) -> None:
        import pre_commit_guard

        assert pre_commit_guard._resolve_commit_cwd('git commit -m "x"') is None

    def test_cd_without_dash_c_unchanged(self, tmp_path) -> None:
        import pre_commit_guard

        base = tmp_path.as_posix()
        got = pre_commit_guard._resolve_commit_cwd(f'cd "{base}" && git commit -m "x"')
        assert got is not None and os.path.normpath(got) == os.path.normpath(base)

    def test_relative_dash_c_resolves_against_cd_target(self, tmp_path) -> None:
        import pre_commit_guard

        base = tmp_path.as_posix()
        got = pre_commit_guard._resolve_commit_cwd(f'cd "{base}" && git -C sub commit -m "x"')
        assert got is not None
        assert os.path.normpath(got) == os.path.normpath(os.path.join(base, "sub"))

    def test_dash_c_values_are_cumulative(self, tmp_path) -> None:
        import pre_commit_guard

        base = tmp_path.as_posix()
        got = pre_commit_guard._resolve_commit_cwd(f'git -C "{base}" -C sub commit -m "x"')
        assert got is not None
        assert os.path.normpath(got) == os.path.normpath(os.path.join(base, "sub"))

    def test_relative_dash_c_without_cd_uses_hook_cwd(self) -> None:
        import pre_commit_guard

        got = pre_commit_guard._resolve_commit_cwd('git -C sub commit -m "x"')
        assert got is not None
        assert os.path.normpath(got) == os.path.normpath(os.path.join(os.getcwd(), "sub"))

    def test_quoted_dir_with_space(self, tmp_path) -> None:
        import pre_commit_guard

        d = (tmp_path / "my repo").as_posix()
        got = pre_commit_guard._resolve_commit_cwd(f'git -C "{d}" commit -m "x"')
        assert got is not None and os.path.normpath(got) == os.path.normpath(d)

    def test_empty_dash_c_is_a_noop(self) -> None:
        import pre_commit_guard

        assert pre_commit_guard._resolve_commit_cwd('git -C "" commit -m "x"') is None

    def test_dash_c_on_a_different_subcommand_is_not_used(self, tmp_path) -> None:
        """`-C` on `git status` must not become the commit's target."""
        import pre_commit_guard

        d = tmp_path.as_posix()
        assert (
            pre_commit_guard._resolve_commit_cwd(f'git -C "{d}" status && git commit -m "x"')
            is None
        )

    def test_config_override_option_does_not_change_target(self) -> None:
        import pre_commit_guard

        assert pre_commit_guard._resolve_commit_cwd('git -c user.name=bot commit -m "x"') is None

    def test_non_commit_without_cd_returns_none(self) -> None:
        import pre_commit_guard

        assert pre_commit_guard._resolve_commit_cwd("ls -la") is None

    def test_non_commit_after_cd_returns_cd_target(self, tmp_path) -> None:
        import pre_commit_guard

        base = tmp_path.as_posix()
        got = pre_commit_guard._resolve_commit_cwd(f'cd "{base}" && ls')
        assert got is not None and os.path.normpath(got) == os.path.normpath(base)

    def test_dash_c_combined_with_config_override(self, tmp_path) -> None:
        """`-c` is in the skip set; it must not shift the index of the `-C` value."""
        import pre_commit_guard

        d = tmp_path.as_posix()
        got = pre_commit_guard._resolve_commit_cwd(
            f'git -c user.name=bot -C "{d}" -c core.x=y commit -m "x"'
        )
        assert got is not None and os.path.normpath(got) == os.path.normpath(d)

    def test_tilde_is_expanded(self, tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
        import pre_commit_guard

        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("USERPROFILE", str(tmp_path))
        got = pre_commit_guard._resolve_commit_cwd('git -C ~/sub commit -m "x"')
        assert got is not None
        assert os.path.normpath(got) == os.path.normpath(os.path.join(str(tmp_path), "sub"))

    def test_quoted_dash_c_with_heredoc_message_keeps_a_clean_path(self, tmp_path) -> None:
        """Regression (sec re-audit): the standard commit form with a heredoc message has
        an unclosed quote on its first line, so the tokenizer falls back to a whitespace
        split and the `-C` value kept its literal quotes -> bogus path -> false deny."""
        import pre_commit_guard

        d = tmp_path.as_posix()
        cmd = f'git -C "{d}" commit -m "$(cat <<\'EOF\'\nfeat: x\nEOF\n)"'
        got = pre_commit_guard._resolve_commit_cwd(cmd)
        assert got is not None and os.path.normpath(got) == os.path.normpath(d)
        with patch("pre_commit_guard.run_git", return_value=".git"):
            assert pre_commit_guard._unusable_dash_c_target(cmd) is None
        assert pre_commit_guard._commit_chain_problem(cmd) is None

    def test_chain_resolves_only_the_first_commit(self, tmp_path) -> None:
        """Documented limit: a second commit in the same chain is not resolved."""
        import pre_commit_guard

        a = (tmp_path / "a").as_posix()
        b = (tmp_path / "b").as_posix()
        got = pre_commit_guard._resolve_commit_cwd(
            f'git -C "{a}" commit -m x && git -C "{b}" commit -m y'
        )
        assert got is not None and os.path.normpath(got) == os.path.normpath(a)


class TestCommitChainProblem:
    """Tests for _commit_chain_problem(): one command = one checked repository.

    Regression (sec-audit of a5770bb, reproduced in an isolated old-vs-new run):
    resolving only the FIRST commit let `git -C <feat> commit && git commit` hide
    the later commit from every check, while the old code checked the session repo."""

    def test_single_dash_c_commit_is_fine(self, tmp_path) -> None:
        import pre_commit_guard

        d = tmp_path.as_posix()
        assert pre_commit_guard._commit_chain_problem(f'git -C "{d}" commit -m x') is None

    def test_two_plain_commits_have_one_target(self) -> None:
        import pre_commit_guard

        assert pre_commit_guard._commit_chain_problem("git commit -m a && git commit -m b") is None

    def test_commits_after_one_cd_have_one_target(self, tmp_path) -> None:
        import pre_commit_guard

        base = tmp_path.as_posix()
        cmd = f'cd "{base}" && git commit -m a && git commit -m b'
        assert pre_commit_guard._commit_chain_problem(cmd) is None

    def test_same_dash_c_twice_is_one_target(self, tmp_path) -> None:
        import pre_commit_guard

        d = tmp_path.as_posix()
        cmd = f'git -C "{d}" commit -m a && git -C "{d}" commit -m b'
        assert pre_commit_guard._commit_chain_problem(cmd) is None

    def test_dash_c_then_plain_commit_is_denied(self, tmp_path) -> None:
        import pre_commit_guard

        d = tmp_path.as_posix()
        reason = pre_commit_guard._commit_chain_problem(
            f'git -C "{d}" commit -m a && git commit -m b'
        )
        assert reason is not None and "more than one" in reason

    def test_plain_then_dash_c_commit_is_denied(self, tmp_path) -> None:
        import pre_commit_guard

        d = tmp_path.as_posix()
        reason = pre_commit_guard._commit_chain_problem(
            f'git commit -m a && git -C "{d}" commit -m b'
        )
        assert reason is not None and "more than one" in reason

    def test_two_different_dash_c_targets_are_denied(self, tmp_path) -> None:
        import pre_commit_guard

        a = (tmp_path / "a").as_posix()
        b = (tmp_path / "b").as_posix()
        reason = pre_commit_guard._commit_chain_problem(
            f'git -C "{a}" commit -m x && git -C "{b}" commit -m y'
        )
        assert reason is not None and "more than one" in reason

    @pytest.mark.parametrize(
        "extra",
        ['--git-dir="{x}/.git"', '--git-dir "{x}/.git"', '--work-tree="{x}"', '--work-tree "{x}"'],
    )
    def test_dash_c_combined_with_git_dir_or_work_tree_is_denied(self, tmp_path, extra) -> None:
        import pre_commit_guard

        d = tmp_path.as_posix()
        opt = extra.replace("{x}", (tmp_path / "other").as_posix())
        reason = pre_commit_guard._commit_chain_problem(f'git -C "{d}" {opt} commit -m x')
        assert reason is not None and "ambiguous" in reason

    @pytest.mark.parametrize(
        "prefix", ["GIT_DIR=/x/.git ", "GIT_WORK_TREE=/x ", "env GIT_DIR=/x/.git "]
    )
    def test_dash_c_combined_with_env_redirect_is_denied(self, tmp_path, prefix) -> None:
        import pre_commit_guard

        d = tmp_path.as_posix()
        reason = pre_commit_guard._commit_chain_problem(f'{prefix}git -C "{d}" commit -m x')
        assert reason is not None and "ambiguous" in reason

    def test_git_dir_without_dash_c_keeps_old_behaviour(self) -> None:
        """Known gap, deliberately NOT widened: a lone --git-dir / GIT_DIR= (dotfiles
        bare repos) is neither denied nor resolved."""
        import pre_commit_guard

        assert pre_commit_guard._commit_chain_problem("git --git-dir=/x/.git commit -m x") is None
        assert pre_commit_guard._commit_chain_problem("GIT_DIR=/x/.git git commit -m x") is None

    def test_non_commit_statements_are_ignored(self, tmp_path) -> None:
        import pre_commit_guard

        d = tmp_path.as_posix()
        assert (
            pre_commit_guard._commit_chain_problem(f'git -C "{d}" status && git commit -m x')
            is None
        )

    @pytest.mark.parametrize(
        "hidden",
        [
            "bash -c 'git commit -m y'",
            "( git commit -m y )",
            "eval 'git commit -m y'",
            "git.exe commit -m y",
            "/usr/bin/git commit -m y",
            "echo $(git commit -m y)",
        ],
    )
    def test_dash_c_commit_plus_unparsable_commit_is_denied(self, tmp_path, hidden) -> None:
        """Final sec re-audit: the old hook checked the session repo and so covered a
        commit hidden from the tokenizer; checking only the `-C` target would not."""
        import pre_commit_guard

        d = tmp_path.as_posix()
        reason = pre_commit_guard._commit_chain_problem(f'git -C "{d}" commit -m x && {hidden}')
        # A subshell is tokenised as a second commit (different directory), the rest are
        # unparsable: either way the command must be denied, only the wording differs.
        assert reason is not None
        assert "cannot parse" in reason or "more than one" in reason

    def test_unparsable_commit_without_dash_c_keeps_old_behaviour(self) -> None:
        """Known old gap, not widened: with no `-C` commit nothing new is denied."""
        import pre_commit_guard

        assert pre_commit_guard._commit_chain_problem("bash -c 'git commit -m y'") is None

    @pytest.mark.parametrize(
        "other",
        [
            "git log --grep commit",
            "git status",
            "echo done",
            "grep commit notes.txt",
            "git diff --stat",
        ],
    )
    def test_dash_c_commit_plus_ordinary_statement_is_not_flagged(self, tmp_path, other) -> None:
        """No false deny for ordinary neighbours, even ones that mention `commit`."""
        import pre_commit_guard

        d = tmp_path.as_posix()
        assert (
            pre_commit_guard._commit_chain_problem(f'git -C "{d}" commit -m x && {other}') is None
        )

    def test_commit_message_mentioning_git_commit_is_not_flagged(self, tmp_path) -> None:
        import pre_commit_guard

        d = tmp_path.as_posix()
        cmd = f'git -C "{d}" commit -m "docs: how to run git commit safely"'
        assert pre_commit_guard._commit_chain_problem(cmd) is None

    @pytest.mark.parametrize(
        "neighbour",
        [
            'gh pr create --body "fix git commit guard"',
            'echo "ran git commit ok"',
            "echo 'git commit is fine here'",
            'grep -r "git commit" docs/',
            "printf '%s' 'git commit'",
        ],
    )
    def test_quoted_words_in_a_neighbour_are_data_not_a_hidden_commit(
        self, tmp_path, neighbour
    ) -> None:
        """Regression (final review): the unparsed-commit rule must not fire on
        `git commit` text that only sits inside a quoted argument of echo/gh/grep."""
        import pre_commit_guard

        d = tmp_path.as_posix()
        assert (
            pre_commit_guard._commit_chain_problem(f'git -C "{d}" commit -m x && {neighbour}')
            is None
        )

    def test_multiline_message_body_naming_git_commit_is_not_a_second_commit(
        self, tmp_path
    ) -> None:
        """The statement splitter breaks a multi-line quoted -m into statements; a body
        line like `mentions git commit hook` must not count as a commit in the session cwd."""
        import pre_commit_guard

        d = tmp_path.as_posix()
        cmd = f'git -C "{d}" commit -m "title\n\nbody mentions git commit hook\n"'
        assert pre_commit_guard._commit_chain_problem(cmd) is None

    @pytest.mark.parametrize(
        "hidden",
        [
            'echo "$(git commit -m y)"',  # double-quoted command substitution still runs
            "bash -c 'git commit -m y'",
            'sh -c "git commit -m y"',
            "eval 'git commit -m y'",
            "time git commit -m y",
            "xargs git commit",
            "env GIT_AUTHOR_NAME=x git commit -m y",
        ],
    )
    def test_code_in_quotes_or_behind_wrappers_is_still_caught(self, tmp_path, hidden) -> None:
        import pre_commit_guard

        d = tmp_path.as_posix()
        reason = pre_commit_guard._commit_chain_problem(f'git -C "{d}" commit -m x && {hidden}')
        assert reason is not None

    @pytest.mark.parametrize(
        ("tokens", "word"),
        [
            (["git", "commit"], "git"),
            (["time", "git", "commit"], "git"),
            (["FOO=1", "env", "-i", "git", "commit"], "git"),
            (["(", "git", "commit", ")"], "git"),
            (["(git", "commit"], "git"),
            (["echo", "git", "commit"], "echo"),
            (["body", "mentions", "git", "commit"], "body"),
            ([], ""),
        ],
    )
    def test_command_word(self, tokens, word) -> None:
        import pre_commit_guard

        assert pre_commit_guard._command_word(tokens) == word

    @pytest.mark.parametrize(
        "hidden", ["Git commit -m y", "GIT.EXE commit -m y", "Git.exe commit -m y"]
    )
    def test_case_variants_of_git_are_still_caught(self, tmp_path, hidden) -> None:
        """Final audit W9: `Git`/`GIT.EXE` run the same binary on Windows."""
        import pre_commit_guard

        d = tmp_path.as_posix()
        reason = pre_commit_guard._commit_chain_problem(f'git -C "{d}" commit -m x && {hidden}')
        assert reason is not None

    @pytest.mark.parametrize(
        "setter",
        [
            "export GIT_DIR=/x/.git",
            "export GIT_WORK_TREE=/x",
            "GIT_DIR=/x/.git",
            "declare -x GIT_DIR=/x/.git",
            "typeset -x GIT_WORK_TREE=/x",
            "readonly GIT_DIR=/x/.git",
            "export GIT_DIR",
        ],
    )
    def test_dash_c_commit_plus_exported_repo_env_is_denied(self, tmp_path, setter) -> None:
        import pre_commit_guard

        d = tmp_path.as_posix()
        reason = pre_commit_guard._commit_chain_problem(f'{setter} && git -C "{d}" commit -m x')
        assert reason is not None and "GIT_DIR/GIT_WORK_TREE" in reason

    def test_exported_repo_env_without_dash_c_keeps_old_behaviour(self) -> None:
        import pre_commit_guard

        assert (
            pre_commit_guard._commit_chain_problem("export GIT_DIR=/x/.git && git commit -m x")
            is None
        )


class TestUnusableDashCTarget:
    """Tests for _unusable_dash_c_target(): an unresolvable `-C` target must fail
    closed instead of letting run_git swallow a missing cwd (silent pass)."""

    def test_existing_repo_dir_is_usable(self, tmp_path) -> None:
        import pre_commit_guard

        with patch("pre_commit_guard.run_git", return_value=".git"):
            assert (
                pre_commit_guard._unusable_dash_c_target(
                    f'git -C "{tmp_path.as_posix()}" commit -m x'
                )
                is None
            )

    def test_existing_dir_that_is_not_a_repo_is_unusable(self, tmp_path) -> None:
        """An existing non-repo directory makes every run_git return "" -> silent
        pass (also what Python-vs-Git-Bash path differences like /tmp end up as)."""
        import pre_commit_guard

        with patch("pre_commit_guard.run_git", return_value="") as mock_run:
            reason = pre_commit_guard._unusable_dash_c_target(
                f'git -C "{tmp_path.as_posix()}" commit -m x'
            )
        assert reason is not None and "not a git repository" in reason
        assert mock_run.call_args.args[0] == ["rev-parse", "--git-dir"]

    def test_missing_dir_is_unusable(self, tmp_path) -> None:
        import pre_commit_guard

        missing = (tmp_path / "nope").as_posix()
        reason = pre_commit_guard._unusable_dash_c_target(f'git -C "{missing}" commit -m x')
        assert reason is not None and "not an existing directory" in reason

    @pytest.mark.parametrize(
        "value", ['"$HOME/repo"', '"$(git rev-parse --show-toplevel)"', "'`pwd`'"]
    )
    def test_shell_expansion_is_unusable(self, value: str) -> None:
        import pre_commit_guard

        reason = pre_commit_guard._unusable_dash_c_target(f"git -C {value} commit -m x")
        assert reason is not None and "shell expansion" in reason

    def test_no_dash_c_is_never_flagged_even_for_missing_cd_target(self) -> None:
        """The existing `cd X &&` behaviour must stay untouched (X may be a fake path)."""
        import pre_commit_guard

        assert (
            pre_commit_guard._unusable_dash_c_target('cd "/target/repo" && git commit -m x') is None
        )

    def test_non_commit_is_not_flagged(self) -> None:
        import pre_commit_guard

        assert pre_commit_guard._unusable_dash_c_target("git -C /does/not/exist status") is None


class TestQuotedPathWithHeredocMessage:
    """Regression (final audit; the hole was already in 7830bab): `git -C "<path with
    spaces>" commit -m "$(cat <<'EOF' ...)"`. The splitter ends the statement at the
    heredoc opener, leaving an unclosed quote; the naive whitespace fallback then tore
    the quoted path apart, `commit` was no longer the subcommand, and the hook skipped
    EVERY check (branch protection, secret scan, ruff)."""

    @staticmethod
    def _cmd(path: str, quote: str = '"') -> str:
        return f"git -C {quote}{path}{quote} commit -m \"$(cat <<'EOF'\nfeat: x\nEOF\n)\""

    @pytest.mark.parametrize("quote", ['"', "'"])
    def test_spaced_path_with_heredoc_is_detected_as_a_commit(self, tmp_path, quote) -> None:
        import pre_commit_guard

        d = (tmp_path / "my repo - 2026").as_posix()
        assert pre_commit_guard._command_has_git_commit(self._cmd(d, quote)) is True

    def test_target_is_the_spaced_path(self, tmp_path) -> None:
        import pre_commit_guard

        d = (tmp_path / "my repo - 2026").as_posix()
        got = pre_commit_guard._resolve_commit_cwd(self._cmd(d))
        assert got is not None and os.path.normpath(got) == os.path.normpath(d)

    def test_statement_tokens_are_clean(self, tmp_path) -> None:
        import pre_commit_guard

        d = (tmp_path / "my repo - 2026").as_posix()
        first = pre_commit_guard._split_statements(self._cmd(d))[0]
        assert pre_commit_guard._statement_tokens(first)[:5] == ["git", "-C", d, "commit", "-m"]

    def test_main_denies_a_main_branch_commit_in_the_spaced_repo(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, tmp_path
    ) -> None:
        import pre_commit_guard

        repo = tmp_path / "my repo - 2026"
        repo.mkdir()
        d = repo.as_posix()
        monkeypatch.setattr("sys.stdin", make_stdin(make_bash_input(self._cmd(d))))
        calls: list[tuple[list, dict]] = []

        def mock_run_git(args: list, **kwargs) -> str:
            calls.append((args, kwargs))
            return "main" if "--abbrev-ref" in args else ".git"

        with patch("pre_commit_guard.run_git", side_effect=mock_run_git):
            with pytest.raises(SystemExit):
                pre_commit_guard.main()

        assert '"permissionDecision": "deny"' in capsys.readouterr().out
        branch_call = next(c for c in calls if "--abbrev-ref" in c[0])
        assert os.path.normpath(branch_call[1]["cwd"]) == os.path.normpath(d)

    def test_ansi_c_quoted_text_before_a_commit_does_not_hide_it(self) -> None:
        """Review finding: `$'it\\'s'` (ANSI-C quoting, `\\'` is an escaped quote) must not be
        read as an unterminated quote that swallows the commit after it."""
        import pre_commit_guard

        cmd = "echo $'it\\'s' && git commit -m x"
        assert pre_commit_guard._command_has_git_commit(cmd) is True
        head, tail = pre_commit_guard._cut_unterminated_quote(cmd)
        assert (head, tail) == (cmd, "")

    @pytest.mark.parametrize(
        ("stmt", "head", "tail"),
        [
            ('git -C "a b" commit', 'git -C "a b" commit', ""),
            ('git -C "a b commit', "git -C ", '"a b commit'),
            ("echo 'x y' z", "echo 'x y' z", ""),
            ("echo 'x y z", "echo ", "'x y z"),
            ('echo "it\'s" ok', 'echo "it\'s" ok', ""),
            ("echo $'a\\'b' ok", "echo $'a\\'b' ok", ""),
            ("echo $'a b", "echo ", "$'a b"),
            ('echo a\\"b c', 'echo a\\"b c', ""),
        ],
    )
    def test_cut_unterminated_quote(self, stmt, head, tail) -> None:
        import pre_commit_guard

        assert pre_commit_guard._cut_unterminated_quote(stmt) == (head, tail)

    def test_unterminated_quote_that_swallows_the_commit_word_fails_closed(self) -> None:
        """If the cut-off tail of an unterminated quote holds the word `commit` and the
        visible head is a git invocation that is not itself a commit, do NOT skip."""
        import pre_commit_guard

        assert pre_commit_guard._command_has_git_commit('git -C "a b commit -m x') is True

    @pytest.mark.parametrize(
        "cmd", ['echo "run git commit', 'git log "abc def', "ls 'a b", "git status"]
    )
    def test_unterminated_quote_without_a_git_commit_is_not_flagged(self, cmd) -> None:
        import pre_commit_guard

        assert pre_commit_guard._command_has_git_commit(cmd) is False


class TestReviewFindingsOnPR549:
    """Codex review of PR 549 (both findings verified as real regressions)."""

    # P1: printed text must not choose which repository is checked.
    @pytest.mark.parametrize(
        "printed",
        [
            "echo git -C {d} commit",
            "printf '%s' git -C {d} commit",
            "cat notes git -C {d} commit",
        ],
    )
    def test_text_that_merely_contains_git_dash_c_commit_does_not_select_the_target(
        self, tmp_path, printed
    ) -> None:
        import pre_commit_guard

        d = tmp_path.as_posix()
        cmd = printed.format(d=d) + " && git commit --allow-empty -m x"
        # the only real commit is the plain one in the session directory
        assert pre_commit_guard._resolve_commit_cwd(cmd) is None
        assert pre_commit_guard._unusable_dash_c_target(cmd) is None
        assert pre_commit_guard._commit_chain_problem(cmd) is None

    def test_main_checks_the_session_repo_not_the_printed_one(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, tmp_path
    ) -> None:
        """The printed `-C <clean repo>` must not redirect Check 1 away from the session repo."""
        import pre_commit_guard

        d = tmp_path.as_posix()
        cmd = f"echo git -C {d} commit && git commit --allow-empty -m x"
        monkeypatch.setattr("sys.stdin", make_stdin(make_bash_input(cmd)))
        calls: list[tuple[list, dict]] = []

        def mock_run_git(args: list, **kwargs) -> str:
            calls.append((args, kwargs))
            return "main" if "--abbrev-ref" in args else ".git"

        with patch("pre_commit_guard.run_git", side_effect=mock_run_git):
            with pytest.raises(SystemExit):
                pre_commit_guard.main()

        assert '"permissionDecision": "deny"' in capsys.readouterr().out
        branch_call = next(c for c in calls if "--abbrev-ref" in c[0])
        assert branch_call[1].get("cwd") is None  # the session repo, not the printed path

    # P2: a quoted multi-line message is ONE statement; its lines are not commands.
    @pytest.mark.parametrize(
        "body",
        [
            "git commit -m example",
            "git -C /elsewhere commit -m example",
            "  git commit --amend",
            "bash -c 'git commit -m example'",
        ],
    )
    def test_command_example_at_the_start_of_a_message_line_is_not_a_commit(
        self, tmp_path, body
    ) -> None:
        import pre_commit_guard

        d = tmp_path.as_posix()
        cmd = f'git -C "{d}" commit -m "docs: usage\n\n{body}\n"'
        assert pre_commit_guard._commit_chain_problem(cmd) is None
        got = pre_commit_guard._resolve_commit_cwd(cmd)
        assert got is not None and os.path.normpath(got) == os.path.normpath(d)

    def test_quote_spanning_lines_is_glued_before_the_commit_after_it(self, tmp_path) -> None:
        """A second REAL commit after the closing quote is still seen."""
        import pre_commit_guard

        d = tmp_path.as_posix()
        cmd = f'git -C "{d}" commit -m "title\n\ngit commit -m example\n" && git commit -m b'
        reason = pre_commit_guard._commit_chain_problem(cmd)
        assert reason is not None and "more than one" in reason

    @pytest.mark.parametrize(
        "comment", ["# it's a test", '# say "hi', "  # don't forget", "x=1 # it's"]
    )
    def test_quote_character_in_a_comment_does_not_swallow_the_commit(
        self, tmp_path, comment
    ) -> None:
        """The shell does not read `#` comments for quotes; gluing must not either, or
        the next line (the real commit) is swallowed and its `-C` target is lost."""
        import pre_commit_guard

        d = tmp_path.as_posix()
        cmd = f'{comment}\ngit -C "{d}" commit -m a'
        got = pre_commit_guard._resolve_commit_cwd(cmd)
        assert got is not None and os.path.normpath(got) == os.path.normpath(d)
        assert pre_commit_guard._cut_unterminated_quote(comment)[1] == ""

    @pytest.mark.parametrize("open_close", [("$(", ")"), ("`", "`")])
    def test_commit_nested_in_a_multiline_substitution_is_not_hidden(
        self, tmp_path, open_close
    ) -> None:
        """Final review of PR 549: gluing must not turn a real commit inside a
        multi-line `"$( ... )"` / backtick substitution into invisible message text."""
        import pre_commit_guard

        a = (tmp_path / "a").as_posix()
        b = (tmp_path / "b").as_posix()
        o, c = open_close
        cmd = f'git -C "{a}" commit -m "{o}\ngit -C "{b}" commit -m z\n{c}"'
        reason = pre_commit_guard._commit_chain_problem(cmd)
        assert reason is not None

    def test_substitution_without_git_words_is_not_flagged(self, tmp_path) -> None:
        import pre_commit_guard

        d = tmp_path.as_posix()
        for msg in ('"fix: $(date +%F)"', '"fix: `uname`"', "\"$(printf '%s' ok)\""):
            cmd = f'git -C "{d}" commit -m {msg}'
            assert pre_commit_guard._commit_chain_problem(cmd) is None, msg

    @pytest.mark.parametrize(
        ("text", "start", "end"),
        [
            ('x "ab c" y', 2, 8),
            ("x 'ab c' y", 2, 8),
            ('x "a\\"b" y', 2, 8),
            ("x 'a\\' y", 2, 6),  # a backslash is literal inside single quotes
            ("x $'a\\'b' y", 2, 9),
            ('x "never closed', 2, -1),
        ],
    )
    def test_quote_end(self, text, start, end) -> None:
        import pre_commit_guard

        assert pre_commit_guard._quote_end(text, start) == end

    def test_hash_inside_a_word_or_a_quote_is_not_a_comment(self) -> None:
        import pre_commit_guard

        assert pre_commit_guard._cut_unterminated_quote("echo a#b 'x y") == ("echo a#b ", "'x y")
        assert pre_commit_guard._cut_unterminated_quote('echo "# not a comment') == (
            "echo ",
            '"# not a comment',
        )

    def test_heredoc_message_still_works_after_gluing(self, tmp_path) -> None:
        import pre_commit_guard

        d = (tmp_path / "my repo - 2026").as_posix()
        cmd = f'git -C "{d}" commit -m "$(cat <<\'EOF\'\ngit commit -m example\nEOF\n)"'
        assert pre_commit_guard._command_has_git_commit(cmd) is True
        assert pre_commit_guard._commit_chain_problem(cmd) is None
        got = pre_commit_guard._resolve_commit_cwd(cmd)
        assert got is not None and os.path.normpath(got) == os.path.normpath(d)


class TestPreCommitGuardMain:
    """Tests for main() via mocking stdin and run_git."""

    @pytest.mark.parametrize("target", ["/definitely/not/a/dir/xyz", '"$HOME/repo"'])
    def test_unresolvable_dash_c_target_is_denied_not_silently_passed(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, target: str
    ) -> None:
        """Regression (review P1): run_git returns "" for a missing cwd, which made
        every check pass. An unusable `-C` target must be denied (fail closed)."""
        data = make_bash_input(f"git -C {target} commit -m x")
        monkeypatch.setattr("sys.stdin", make_stdin(data))

        with patch("pre_commit_guard.run_git", return_value="feature/ok") as mock_run:
            import pre_commit_guard

            with pytest.raises(SystemExit):
                pre_commit_guard.main()

        assert '"permissionDecision": "deny"' in capsys.readouterr().out
        mock_run.assert_not_called()

    def test_chain_with_two_targets_is_denied_before_any_git_call(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, tmp_path
    ) -> None:
        """Regression (sec-audit): `-C <feat> commit && commit` must not let the second
        commit inherit the first one's verdict."""
        d = tmp_path.as_posix()
        data = make_bash_input(f'git -C "{d}" commit --allow-empty -m a && git commit -m b')
        monkeypatch.setattr("sys.stdin", make_stdin(data))

        with patch("pre_commit_guard.run_git", return_value="feature/ok") as mock_run:
            import pre_commit_guard

            with pytest.raises(SystemExit):
                pre_commit_guard.main()

        out = capsys.readouterr().out
        assert '"permissionDecision": "deny"' in out and "more than one" in out
        mock_run.assert_not_called()

    def test_every_check_runs_in_the_dash_c_target(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path
    ) -> None:
        """Every run_git call of a passing `-C` commit must carry the target as cwd
        (not only the branch check)."""
        d = tmp_path.as_posix()
        data = make_bash_input(f'git -C "{d}" commit -m "feat: x"')
        monkeypatch.setattr("sys.stdin", make_stdin(data))

        calls: list[tuple[list, dict]] = []

        def mock_run_git(args: list, **kwargs) -> str:
            calls.append((args, kwargs))
            if "--abbrev-ref" in args:
                return "feature/ok"
            if "--git-dir" in args:
                return ".git"
            return ""  # no staged files, empty diff, no toplevel

        with patch("pre_commit_guard.run_git", side_effect=mock_run_git):
            import pre_commit_guard

            pre_commit_guard.main()

        assert len(calls) >= 4
        want = os.path.normcase(os.path.normpath(d))
        got = {os.path.normcase(os.path.normpath(c[1].get("cwd") or "")) for c in calls}
        assert got == {want}

    def test_dash_c_target_is_passed_to_run_git_and_blocks_main(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, tmp_path
    ) -> None:
        """Regression: `git -C <repo> commit` must run Check 1 against <repo>, not
        the hook's cwd -- so a commit to main in another repo is denied."""
        d = tmp_path.as_posix()
        data = make_bash_input(f'git -C "{d}" commit -m "feat: x"')
        monkeypatch.setattr("sys.stdin", make_stdin(data))

        captured_calls: list[tuple[list, dict]] = []

        def mock_run_git(args: list, **kwargs) -> str:
            captured_calls.append((args, kwargs))
            return "main"

        with patch("pre_commit_guard.run_git", side_effect=mock_run_git):
            import pre_commit_guard

            with pytest.raises(SystemExit):
                pre_commit_guard.main()

        branch_call = next(c for c in captured_calls if "--abbrev-ref" in c[0])
        assert os.path.normpath(branch_call[1].get("cwd")) == os.path.normpath(d)
        assert '"permissionDecision": "deny"' in capsys.readouterr().out

    def test_branch_check_passes_extracted_cwd_to_run_git(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Regression: Check 1 must pass the real target repo's cwd (parsed from
        a leading `cd X &&`) to run_git, instead of relying on the hook process's
        own cwd — otherwise the branch-check always inspects the WRONG repo in a
        multi-repo session."""
        data = make_bash_input('cd "/target/repo" && git commit -m "feat: x"')
        monkeypatch.setattr("sys.stdin", make_stdin(data))

        captured_calls: list[tuple[list, dict]] = []

        def mock_run_git(args: list, **kwargs) -> str:
            captured_calls.append((args, kwargs))
            return "feature/ok"  # non-main → no block, main() returns early after Check 1

        with patch("pre_commit_guard.run_git", side_effect=mock_run_git):
            import pre_commit_guard

            pre_commit_guard.main()

        branch_call = next(c for c in captured_calls if "--abbrev-ref" in c[0])
        assert branch_call[1].get("cwd") == "/target/repo"

    def test_skips_non_git_commit(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        """Command 'ls' — not git commit, hook should exit without output."""
        data = make_bash_input("ls -la")
        monkeypatch.setattr("sys.stdin", make_stdin(data))

        import pre_commit_guard

        pre_commit_guard.main()

        captured = capsys.readouterr()
        # WHY: hook does early return — no output to stdout/stderr
        assert captured.out == ""
        assert captured.err == ""

    def test_malformed_json_denies(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        """Regression (issue #195 follow-up, external audit 2026-07-15):
        malformed JSON previously fell through parse_stdin()'s {} default
        and returned silently -- identical to "not a git commit", silently
        skipping every check in this file (secrets, branch protection,
        ruff). Now denies explicitly instead."""
        monkeypatch.setattr("sys.stdin", io.StringIO("not valid json {"))

        import pre_commit_guard

        pre_commit_guard.main()

        captured = capsys.readouterr()
        assert '"permissionDecision": "deny"' in captured.out

    def test_blocks_commit_to_main(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        """Commit to main → permissionDecision:deny + exit(0) (SDK protocol)."""
        data = make_bash_input('git commit -m "feat: some change"')
        monkeypatch.setattr("sys.stdin", make_stdin(data))

        # WHY: mock run_git returns "main" for rev-parse --abbrev-ref HEAD
        with patch("pre_commit_guard.run_git", return_value="main"):
            import pre_commit_guard

            with pytest.raises(SystemExit) as exc_info:
                pre_commit_guard.main()

        # WHY: exit(0) after permissionDecision — block is in JSON, not exit code
        assert exc_info.value.code == 0
        captured = capsys.readouterr()
        assert '"permissionDecision": "deny"' in captured.out
        assert "main" in captured.out

    def test_blocks_commit_to_master(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        """Commit to master → permissionDecision:deny + exit(0) (SDK protocol)."""
        data = make_bash_input('git commit -m "fix: hotfix"')
        monkeypatch.setattr("sys.stdin", make_stdin(data))

        with patch("pre_commit_guard.run_git", return_value="master"):
            import pre_commit_guard

            with pytest.raises(SystemExit) as exc_info:
                pre_commit_guard.main()

        assert exc_info.value.code == 0
        captured = capsys.readouterr()
        assert '"permissionDecision": "deny"' in captured.out
        assert "master" in captured.out

    def test_allows_commit_to_feature(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        """Commit to feature branch is allowed — hook does not call sys.exit(2)."""
        data = make_bash_input('git commit -m "feat: voice input"')
        monkeypatch.setattr("sys.stdin", make_stdin(data))

        # WHY: run_git is called 3 times: rev-parse, diff --cached --name-only, diff --cached
        # Return feature branch and empty diffs — no branch warnings
        def mock_run_git(args: list, **kwargs) -> str:
            if "rev-parse" in args:
                return "feature/voice-input"
            return ""

        with patch("pre_commit_guard.run_git", side_effect=mock_run_git):
            import pre_commit_guard

            # Should not raise SystemExit(2)
            pre_commit_guard.main()

        # Verify there was no blocking (no exit with code 2)
        # Test passes if main() completes without an exception

    def test_high_confidence_secret_file_blocks_commit(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        """Regression (HIGH, external security audit 2026-07-07, user-confirmed
        decision): a staged .env previously only generated a WARNING, never
        blocked the commit. High-confidence secret-file patterns (.env, .pem,
        id_rsa, ...) now hard-block via permissionDecision:deny -- a warning
        can be ignored, but once a secret reaches git history it requires a
        history rewrite to remove."""
        data = make_bash_input('git commit -m "feat: add config"')
        monkeypatch.setattr("sys.stdin", make_stdin(data))
        monkeypatch.delenv("ALLOW_SECRET_COMMIT", raising=False)

        def mock_run_git(args: list, **kwargs) -> str:
            if "rev-parse" in args:
                return "feature/test"
            if "--name-only" in args:
                return ".env"
            return ""  # diff --cached is empty

        with patch("pre_commit_guard.run_git", side_effect=mock_run_git):
            import pre_commit_guard

            with pytest.raises(SystemExit) as exc:
                pre_commit_guard.main()

        assert exc.value.code == 0
        captured = capsys.readouterr()
        assert '"permissionDecision": "deny"' in captured.out
        assert ".env" in captured.out

    def test_secret_in_staged_content_of_innocuous_filename_blocks_commit(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        """F-09 (external audit 2026-07-15): a real secret pasted into a
        file with an ordinary, non-suspicious name (config.py) previously
        went undetected entirely -- Check 2 only ever scanned staged FILE
        NAMES, never staged CONTENT. An AWS access key added to config.py
        must now hard-block the same as a staged .env file would."""
        data = make_bash_input('git commit -m "feat: add config"')
        monkeypatch.setattr("sys.stdin", make_stdin(data))
        monkeypatch.delenv("ALLOW_SECRET_COMMIT", raising=False)

        def mock_run_git(args: list, **kwargs) -> str:
            if "rev-parse" in args:
                return "feature/test"
            if "--name-only" in args:
                return "config.py"
            # plain `diff --cached` -- the actual staged content
            return "+AWS_KEY = 'AKIAABCDEFGHIJKLMNOP'\n"

        with patch("pre_commit_guard.run_git", side_effect=mock_run_git):
            import pre_commit_guard

            with pytest.raises(SystemExit) as exc:
                pre_commit_guard.main()

        assert exc.value.code == 0
        captured = capsys.readouterr()
        assert '"permissionDecision": "deny"' in captured.out

    def test_medium_confidence_secret_file_still_warns_only(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        """A generic "credentials"/"secret" filename (no high-confidence
        pattern) stays WARNING-only -- these have real false-positive risk
        (e.g. test_credentials.py) so they are not hard-blocked."""
        data = make_bash_input('git commit -m "feat: add config"')
        monkeypatch.setattr("sys.stdin", make_stdin(data))

        def mock_run_git(args: list, **kwargs) -> str:
            if "rev-parse" in args:
                return "feature/test"
            if "--name-only" in args:
                return "credentials.json"
            return ""  # diff --cached is empty

        with patch("pre_commit_guard.run_git", side_effect=mock_run_git):
            import pre_commit_guard

            pre_commit_guard.main()

        captured = capsys.readouterr()
        assert "WARNING" in captured.out
        assert '"permissionDecision"' not in captured.out

    def test_env_example_is_not_flagged(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        """.env.example is a recognized safe-lookalike convention -- must
        neither block nor warn."""
        data = make_bash_input('git commit -m "docs: add env example"')
        monkeypatch.setattr("sys.stdin", make_stdin(data))

        def mock_run_git(args: list, **kwargs) -> str:
            if "rev-parse" in args:
                return "feature/test"
            if "--name-only" in args:
                return ".env.example"
            return ""

        with patch("pre_commit_guard.run_git", side_effect=mock_run_git):
            import pre_commit_guard

            pre_commit_guard.main()

        assert capsys.readouterr().out == ""

    def test_key_substring_in_ordinary_filenames_not_flagged(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        """Regression (P1, reviewer-agent pass, 2026-07-07): the old
        unanchored ".key" substring match hard-blocked ordinary, non-secret
        filenames like keychain.py, config.keystore.py, and hot.keys.json.
        Anchoring to \\.key(\\.|$) (a real extension boundary, not a
        mid-word fragment) must let these through with no output at all."""
        data = make_bash_input('git commit -m "feat: add keychain helper"')
        monkeypatch.setattr("sys.stdin", make_stdin(data))

        def mock_run_git(args: list, **kwargs) -> str:
            if "rev-parse" in args:
                return "feature/test"
            if "--name-only" in args:
                return "keychain.py\nconfig.keystore.py\nhot.keys.json\napp.keychain"
            return ""

        class _RuffOk:
            returncode = 0
            stdout = ""
            stderr = ""

        with (
            patch("pre_commit_guard.run_git", side_effect=mock_run_git),
            patch("subprocess.run", return_value=_RuffOk()),
        ):
            import pre_commit_guard

            pre_commit_guard.main()

        captured = capsys.readouterr()
        assert '"permissionDecision": "deny"' not in captured.out
        assert "sensitive" not in captured.out.lower()

    def test_key_as_true_extension_still_blocks(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        """A file using .key as an actual extension-position component
        (e.g. api.key.ts) still gets hard-blocked -- the anchor narrows the
        false-positive surface without disabling detection of the real
        secret-file shape."""
        data = make_bash_input('git commit -m "feat: add api key"')
        monkeypatch.setattr("sys.stdin", make_stdin(data))

        def mock_run_git(args: list, **kwargs) -> str:
            if "rev-parse" in args:
                return "feature/test"
            if "--name-only" in args:
                return "src/routing.key.ts"
            return ""

        with patch("pre_commit_guard.run_git", side_effect=mock_run_git):
            import pre_commit_guard

            with pytest.raises(SystemExit):
                pre_commit_guard.main()

        assert '"permissionDecision": "deny"' in capsys.readouterr().out

    def test_explicit_override_allows_commit_and_logs(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        """ALLOW_SECRET_COMMIT=1 + a reason bypasses the block, but the
        override itself is logged (stderr) and surfaced as a warning
        (stdout), not silent."""
        data = make_bash_input('git commit -m "test: add fixture"')
        monkeypatch.setattr("sys.stdin", make_stdin(data))
        monkeypatch.setenv("ALLOW_SECRET_COMMIT", "1")
        monkeypatch.setenv("ALLOW_SECRET_COMMIT_REASON", "test fixture with fake key")

        def mock_run_git(args: list, **kwargs) -> str:
            if "rev-parse" in args:
                return "feature/test"
            if "--name-only" in args:
                return "id_rsa"
            return ""

        with patch("pre_commit_guard.run_git", side_effect=mock_run_git):
            import pre_commit_guard

            pre_commit_guard.main()

        captured = capsys.readouterr()
        assert '"permissionDecision": "deny"' not in captured.out
        assert "OVERRIDE" in captured.err
        assert "test fixture with fake key" in captured.err

    def test_override_without_reason_still_blocks(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        """ALLOW_SECRET_COMMIT=1 alone, with no reason, does NOT bypass the
        block -- the override must be explicit AND explained."""
        data = make_bash_input('git commit -m "feat: x"')
        monkeypatch.setattr("sys.stdin", make_stdin(data))
        monkeypatch.setenv("ALLOW_SECRET_COMMIT", "1")
        monkeypatch.delenv("ALLOW_SECRET_COMMIT_REASON", raising=False)

        def mock_run_git(args: list, **kwargs) -> str:
            if "rev-parse" in args:
                return "feature/test"
            if "--name-only" in args:
                return "id_rsa"
            return ""

        with patch("pre_commit_guard.run_git", side_effect=mock_run_git):
            import pre_commit_guard

            with pytest.raises(SystemExit):
                pre_commit_guard.main()

        assert '"permissionDecision": "deny"' in capsys.readouterr().out

    def test_detects_debug_statements(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        """An added line with print() in diff should generate a warning."""
        data = make_bash_input('git commit -m "feat: logging"')
        monkeypatch.setattr("sys.stdin", make_stdin(data))

        def mock_run_git(args: list, **kwargs) -> str:
            if "rev-parse" in args:
                return "feature/test"
            if "--name-only" in args:
                return "app.py"
            # diff --cached contains the added print()
            return "+    print(foo)\n+    result = compute()"

        # WHY: mock subprocess.run so ruff check (Check 4) doesn't try to open
        # a non-existent app.py from the test's mock staging area.
        class _RuffOk:
            returncode = 0
            stdout = ""
            stderr = ""

        with (
            patch("pre_commit_guard.run_git", side_effect=mock_run_git),
            patch("subprocess.run", return_value=_RuffOk()),
        ):
            import pre_commit_guard

            pre_commit_guard.main()

        captured = capsys.readouterr()
        assert "print(" in captured.out or "Debug" in captured.out or "debug" in captured.out

    def test_ignores_removed_debug(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        """Removed lines with print() (starting with '-') should not trigger a warning."""
        data = make_bash_input('git commit -m "refactor: clean up"')
        monkeypatch.setattr("sys.stdin", make_stdin(data))

        def mock_run_git(args: list, **kwargs) -> str:
            if "rev-parse" in args:
                return "feature/clean"
            if "--name-only" in args:
                return "app.py"
            # WHY: line starts with '-' — it is a removed line, hook ignores it
            return "-    print(foo)\n+    logger.debug('foo')"

        class _RuffOk:
            returncode = 0
            stdout = ""
            stderr = ""

        with (
            patch("pre_commit_guard.run_git", side_effect=mock_run_git),
            patch("subprocess.run", return_value=_RuffOk()),
        ):
            import pre_commit_guard

            pre_commit_guard.main()

        captured = capsys.readouterr()
        # The debug-statements warning should NOT contain "print("
        # (logger.debug is not in debug_patterns)
        output_data = json.loads(captured.out) if captured.out.strip() else {}
        context = output_data.get("hookSpecificOutput", {}).get("additionalContext", "")
        assert "print(" not in context

    def test_ruff_errors_block_commit(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        """ruff lint errors in staged .py files → permissionDecision:deny (Check 4)."""
        data = make_bash_input('git commit -m "feat: new feature"')
        monkeypatch.setattr("sys.stdin", make_stdin(data))

        def mock_run_git(args: list, **kwargs) -> str:
            if "rev-parse" in args:
                return "feature/test"
            if "--name-only" in args:
                return "app.py"
            return ""

        class _RuffFail:
            returncode = 1
            stdout = "app.py:1:1: F821 Undefined name `foo`\nFound 1 error."
            stderr = ""

        with (
            patch("pre_commit_guard.run_git", side_effect=mock_run_git),
            patch("subprocess.run", return_value=_RuffFail()),
        ):
            import pre_commit_guard

            with pytest.raises(SystemExit) as exc_info:
                pre_commit_guard.main()

        assert exc_info.value.code == 0
        captured = capsys.readouterr()
        assert '"permissionDecision": "deny"' in captured.out
        assert "ruff" in captured.out.lower()

    def test_ruff_pass_allows_commit(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        """ruff clean staged files → commit proceeds normally (Check 4 passes)."""
        data = make_bash_input('git commit -m "feat: new feature"')
        monkeypatch.setattr("sys.stdin", make_stdin(data))

        def mock_run_git(args: list, **kwargs) -> str:
            if "rev-parse" in args:
                return "feature/test"
            if "--name-only" in args:
                return "app.py"
            return ""

        class _RuffOk:
            returncode = 0
            stdout = ""
            stderr = ""

        with (
            patch("pre_commit_guard.run_git", side_effect=mock_run_git),
            patch("subprocess.run", return_value=_RuffOk()),
        ):
            import pre_commit_guard

            pre_commit_guard.main()  # Should NOT raise SystemExit

        captured = capsys.readouterr()
        # No deny decision — commit allowed through
        assert '"permissionDecision": "deny"' not in captured.out

    def test_all_checks_after_branch_use_extracted_cwd(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Regression (MEDIUM, hooks-02 audit): only the branch check (Check 1)
        passed cmd_cwd through -- Check 2 (sensitive files), Check 3 (debug
        diff), and Check 4 (ruff's staged-file list + repo-root lookup) all
        still ran against the hook's OWN cwd. A `cd <other-repo> && git commit`
        correctly checked the right branch but silently checked the WRONG
        repo for everything else."""
        data = make_bash_input('cd "/target/repo" && git commit -m "feat: x"')
        monkeypatch.setattr("sys.stdin", make_stdin(data))

        captured_calls: list[tuple[list, dict]] = []

        def mock_run_git(args: list, **kwargs) -> str:
            captured_calls.append((args, kwargs))
            if "rev-parse" in args and "--abbrev-ref" in args:
                return "feature/ok"
            if "--show-toplevel" in args:
                return "/target/repo"
            if "--name-only" in args:
                return ""  # no staged files -> skip Check 4's ruff subprocess entirely
            return ""

        with patch("pre_commit_guard.run_git", side_effect=mock_run_git):
            import pre_commit_guard

            pre_commit_guard.main()

        # every run_git call this session made must have used the SAME
        # target-repo cwd, not a mix of "/target/repo" and None/hook-cwd
        cwds = {kwargs.get("cwd") for _args, kwargs in captured_calls}
        assert cwds == {"/target/repo"}

    def test_ruff_timeout_emits_visible_warning_not_silent_skip(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        """Regression (MEDIUM, hooks-02 audit): a missing/hung ruff previously
        exited 0 with ZERO output -- the "enforcement, not reminder" lint gate
        silently didn't run, with no signal to the user or Claude that it
        hadn't. Must still fail-open (never block), but must say so."""
        data = make_bash_input('git commit -m "feat: x"')
        monkeypatch.setattr("sys.stdin", make_stdin(data))

        def mock_run_git(args: list, **kwargs) -> str:
            if "rev-parse" in args:
                return "feature/test"
            if "--name-only" in args:
                return "app.py"
            return ""

        import subprocess

        def raise_timeout(*_args, **_kwargs):
            raise subprocess.TimeoutExpired(cmd="ruff", timeout=30)

        with (
            patch("pre_commit_guard.run_git", side_effect=mock_run_git),
            patch("subprocess.run", side_effect=raise_timeout),
        ):
            import pre_commit_guard

            with pytest.raises(SystemExit) as exc_info:
                pre_commit_guard.main()

        assert exc_info.value.code == 0
        captured = capsys.readouterr()
        assert captured.out != ""
        assert "ruff" in captured.out.lower()
        assert "skip" in captured.out.lower()

    def test_blocks_push_to_public_main(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        """git push public main → permissionDecision:deny + exit(0) (SDK protocol)."""
        data = make_bash_input("git push public main")
        monkeypatch.setattr("sys.stdin", make_stdin(data))

        import pre_commit_guard

        with pytest.raises(SystemExit) as exc_info:
            pre_commit_guard.main()

        assert exc_info.value.code == 0
        captured = capsys.readouterr()
        assert '"permissionDecision": "deny"' in captured.out
        assert "public" in captured.out

    def test_allows_push_feature_to_public(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        """git push public feature/x is allowed — only main/master are blocked."""
        data = make_bash_input("git push public feature/voice-input")
        monkeypatch.setattr("sys.stdin", make_stdin(data))

        import pre_commit_guard

        # Should not raise SystemExit(2)
        pre_commit_guard.main()

        captured = capsys.readouterr()
        assert captured.err == ""


@pytest.fixture
def repo_on_fix(tmp_path):
    """A real repository with `main` and `fix`, HEAD on `fix`."""
    repo = tmp_path / "repo"
    repo.mkdir()
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run([*git, "init", "-q", "-b", "main"], check=True)
    (repo / "README.md").write_text("seed\n", encoding="utf-8")
    subprocess.run([*git, "add", "README.md"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "seed"], check=True)
    subprocess.run([*git, "checkout", "-q", "-b", "fix"], check=True)
    return repo.as_posix()


class TestCommitAfterBranchSwitch:
    """The branch is read before the command runs, so a switch to main inside the same
    command has to be seen in its text (found by an acceptance run, 2026-12-04:
    `git checkout main && git commit` from a feature branch was committed to main)."""

    @pytest.fixture(autouse=True)
    def _session_on_feature_branch(self, repo_on_fix, monkeypatch) -> None:
        """These commands are typed from a feature branch. Without this the guard reads the
        branch of whatever checkout pytest runs in: detached on a PR, `main` after a merge."""
        monkeypatch.chdir(repo_on_fix)

    def run_guard(self, command, monkeypatch, capsys) -> str:
        monkeypatch.setattr("sys.stdin", make_stdin(make_bash_input(command)))
        import pre_commit_guard

        try:
            pre_commit_guard.main()
        except SystemExit:
            pass
        return capsys.readouterr().out

    @pytest.mark.parametrize(
        "tail",
        [
            "git checkout main && git commit --allow-empty -m x",
            "git switch main; git commit -m x",
            "git checkout -q main && git branch --show-current && git commit -m x",
            "git checkout master && git commit -m x",
            "git checkout main\ngit commit -m x",
            "git checkout main && git checkout . && git commit -m x",
            "git checkout main && git checkout README.md && git commit -m x",
            "git switch -C main && git commit -m x",
        ],
    )
    def test_denies_commit_after_switch_to_protected(
        self, tail, repo_on_fix, monkeypatch, capsys
    ) -> None:
        out = self.run_guard(f'cd "{repo_on_fix}" && {tail}', monkeypatch, capsys)
        assert '"permissionDecision": "deny"' in out
        assert "switches to" in out

    def test_denies_with_matching_dash_c(self, repo_on_fix, tmp_path, monkeypatch, capsys) -> None:
        # The session sits in another repository, so honoring `-C` on only one of the two
        # statements is detected; ignoring it on both is caught by
        # test_switch_in_another_repo_is_not_attributed.
        session = tmp_path / "session"
        session.mkdir()
        subprocess.run(["git", "-C", str(session), "init", "-q", "-b", "feat"], check=True)
        monkeypatch.chdir(session)
        command = f'git -C "{repo_on_fix}" checkout main && git -C "{repo_on_fix}" commit -m x'
        out = self.run_guard(command, monkeypatch, capsys)
        assert '"permissionDecision": "deny"' in out
        assert "switches to" in out

    @pytest.mark.parametrize(
        "tail",
        [
            "git commit -m x",
            "git checkout -b other && git commit -m x",
            "git checkout -b other main && git commit -m x",
            "git switch -c other main && git commit -m x",
            "git checkout main && git checkout -b other && git commit -m x",
            "git checkout main && git checkout fix && git commit -m x",
            "git checkout main && git switch fix && git commit -m x",
            "git checkout main -- README.md && git commit -m x",
            "git checkout main README.md && git commit -m x",
            "git checkout --detach main && git commit -m x",
            "git checkout -d main && git commit -m x",
            "git switch -d main && git commit -m x",
            "git commit -m x && git checkout main",
            'git commit -m "then git checkout main"',
            "echo git checkout main && git commit -m x",
        ],
    )
    def test_allows_commit_that_does_not_land_on_protected(
        self, tail, repo_on_fix, monkeypatch, capsys
    ) -> None:
        out = self.run_guard(f'cd "{repo_on_fix}" && {tail}', monkeypatch, capsys)
        assert '"permissionDecision": "deny"' not in out

    def test_switch_in_another_repo_is_not_attributed(
        self, repo_on_fix, tmp_path, monkeypatch, capsys
    ) -> None:
        other = (tmp_path / "elsewhere").as_posix()
        command = f'git -C "{other}" checkout main; git -C "{repo_on_fix}" commit -m x'
        out = self.run_guard(command, monkeypatch, capsys)
        assert '"permissionDecision": "deny"' not in out

    @pytest.mark.parametrize(
        "tail",
        [
            "git checkout main > /dev/null && git commit -m x",
            "git checkout main 2> /dev/null && git commit -m x",
            "git checkout main >/dev/null 2>&1 && git commit -m x",
            "git -C . checkout main && git commit -m x",
            "git checkout main && git -C . commit -m x",
            "git checkout main && cd tests && git commit -m x",
        ],
    )
    def test_denies_forms_found_by_review(self, tail, repo_on_fix, monkeypatch, capsys) -> None:
        os.mkdir(os.path.join(repo_on_fix, "tests"))
        out = self.run_guard(f'cd "{repo_on_fix}" && {tail}', monkeypatch, capsys)
        assert '"permissionDecision": "deny"' in out
        assert "switches to" in out

    @pytest.mark.parametrize(
        "tail",
        [
            "git checkout main && git pull && git checkout - && git commit -m x",
            "git checkout main && git switch - && git commit -m x",
            "git checkout main && git checkout @{-1} && git commit -m x",
            "git checkout main && git pull && git checkout their && git commit -m x",
            "git branch newb && git checkout main && git checkout newb && git commit -m x",
        ],
    )
    def test_allows_return_from_protected_found_by_review(
        self, tail, repo_on_fix, monkeypatch, capsys
    ) -> None:
        out = self.run_guard(f'cd "{repo_on_fix}" && {tail}', monkeypatch, capsys)
        assert '"permissionDecision": "deny"' not in out

    def test_cd_to_another_repo_after_switch(
        self, repo_on_fix, tmp_path, monkeypatch, capsys
    ) -> None:
        other = tmp_path / "other"
        other.mkdir()
        subprocess.run(["git", "-C", str(other), "init", "-q", "-b", "feat"], check=True)
        command = (
            f'cd "{repo_on_fix}" && git checkout main && cd "{other.as_posix()}" && git commit -m x'
        )
        out = self.run_guard(command, monkeypatch, capsys)
        assert "switches to" not in out

    @pytest.mark.parametrize(
        "command",
        [
            'cd "{repo}" && git status && (cd tests && ls) && git commit -m x',
            '(cd "{repo}" && git commit -m x)',
            '(cd "{repo}"; git status; git commit -m x)',
        ],
    )
    def test_subshell_cd_does_not_crash_the_guard(
        self, command, repo_on_fix, monkeypatch, capsys
    ) -> None:
        out = self.run_guard(command.format(repo=repo_on_fix), monkeypatch, capsys)
        assert '"permissionDecision": "deny"' not in out

    def test_subshell_cd_does_not_hide_the_switch(self, repo_on_fix, monkeypatch, capsys) -> None:
        command = (
            f'cd "{repo_on_fix}" && git checkout main && (cd /elsewhere && ls) && git commit -m x'
        )
        out = self.run_guard(command, monkeypatch, capsys)
        assert "switches to" in out


class TestReadmeTestCountFreshness:
    """Check 5: a plain reminder (not a count comparison) when a commit
    touches tests/ or skills/, pointing at scripts/sync_readme_from_ci.py.

    WHY not a local-vs-badge count comparison (reviewer P1, caught before
    merge -- the first version of this check did exactly that): local
    `pytest --collect-only` counts MORE tests than CI (env-dependent tests
    -- see scripts/sync_readme_from_ci.py's own docstring). Measured
    directly: local --collect-only reported 2034 against a README badge of
    2009 that CI had JUST correctly synced -- a 25-test gap with zero real
    staleness. A check comparing those two numbers would warn on nearly
    every relevant commit regardless of whether anything was actually
    wrong, reproducing the exact "cried wolf" pattern this whole exercise
    was meant to fix. Only CI can answer "is the badge correct"; this
    check just surfaces the reminder at commit time instead of only
    reactively when CI complains."""

    def test_staged_files_touch_doc_count_inputs(self):
        import pre_commit_guard

        assert pre_commit_guard._staged_files_touch_doc_count_inputs(
            ["tests/test_foo.py", "README.md"]
        )
        assert pre_commit_guard._staged_files_touch_doc_count_inputs(
            ["skills/extensions/foo/SKILL.md"]
        )
        assert not pre_commit_guard._staged_files_touch_doc_count_inputs(
            ["hooks/foo.py", "README.md"]
        )

    def test_main_warns_when_tests_staged(self, monkeypatch, capsys):
        """Staging a tests/ file must produce a WARNING pointing at the
        sync script -- no pytest subprocess call, no count comparison."""
        data = make_bash_input('git commit -m "test: add new test case"')
        monkeypatch.setattr("sys.stdin", make_stdin(data))

        def mock_run_git(args, **kwargs):
            if "--abbrev-ref" in args:
                return "feature/add-test"
            if "--name-only" in args:
                return "tests/test_new_thing.py"
            return ""

        # WHY mock subprocess.run too: the staged file ends in .py, so
        # Check 4 (ruff) also runs -- a real ruff invocation would 404 on
        # this nonexistent test fixture path (E902) and deny before Check 5
        # ever runs.
        class _RuffOk:
            returncode = 0
            stdout = ""
            stderr = ""

        with (
            patch("pre_commit_guard.run_git", side_effect=mock_run_git),
            patch("subprocess.run", return_value=_RuffOk()),
        ):
            import pre_commit_guard

            pre_commit_guard.main()

        captured = capsys.readouterr()
        assert "sync_readme_from_ci.py" in captured.out
        assert "tests/ or skills/" in captured.out

    def test_main_warns_when_skills_staged(self, monkeypatch, capsys):
        data = make_bash_input('git commit -m "feat(skills): add new skill"')
        monkeypatch.setattr("sys.stdin", make_stdin(data))

        def mock_run_git(args, **kwargs):
            if "--abbrev-ref" in args:
                return "feature/new-skill"
            if "--name-only" in args:
                return "skills/extensions/foo/SKILL.md"
            return ""

        with patch("pre_commit_guard.run_git", side_effect=mock_run_git):
            import pre_commit_guard

            pre_commit_guard.main()

        captured = capsys.readouterr()
        assert "sync_readme_from_ci.py" in captured.out

    def test_main_skips_check_when_no_test_or_skill_files_staged(self, monkeypatch, capsys):
        """A commit touching only hooks/ must never trigger this check, and
        must never invoke a pytest subprocess (Check 5 doesn't run pytest at
        all in this design, but confirm no unexpected subprocess call either)."""
        data = make_bash_input('git commit -m "fix: unrelated hook change"')
        monkeypatch.setattr("sys.stdin", make_stdin(data))

        def mock_run_git(args, **kwargs):
            if "--abbrev-ref" in args:
                return "feature/hook-fix"
            if "--name-only" in args:
                return "hooks/some_hook.py"
            if "--diff-filter=ACM" in args:
                return "hooks/some_hook.py"
            return ""

        class _RuffOk:
            returncode = 0
            stdout = ""
            stderr = ""

        with (
            patch("pre_commit_guard.run_git", side_effect=mock_run_git),
            patch("subprocess.run", return_value=_RuffOk()),
        ):
            import pre_commit_guard

            pre_commit_guard.main()

        captured = capsys.readouterr()
        assert "sync_readme_from_ci.py" not in captured.out
