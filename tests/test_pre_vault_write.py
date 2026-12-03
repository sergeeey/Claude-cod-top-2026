"""Tests for pre_vault_write.py — vault write validation (PR #138 fix: Path.home()).

WHY: PR #138 replaced hardcoded 'C:/Users/serge' with Path.home().
Tests verify the hook works for any user, not just the original developer.
"""

import io
import json
from pathlib import Path
from unittest.mock import patch


def _vault_path(home: Path, *parts: str) -> str:
    """Build an absolute path inside the fake vault."""
    p = home / ".claude" / "memory"
    for part in parts:
        p = p / part
    return str(p)


class TestValidateVaultWrite:
    def test_path_home_not_hardcoded(self, tmp_path):
        """PR #138: vault_root uses Path.home() — any username works, not just 'serge'."""
        import pre_vault_write

        fake_home = tmp_path / "anyuser"
        fake_home.mkdir()
        target = _vault_path(fake_home, "projects", "test.md")
        content = "# Test\n\n## Path: D:/Test/\n\nContent."

        with patch.object(Path, "home", return_value=fake_home):
            result = pre_vault_write.validate_vault_write(target, content)

        # Reaches vault validation and passes (has ## Path:)
        assert result.get("allowed", True) is True

    def test_outside_vault_always_allowed(self, tmp_path):
        """File outside the vault skips all validation."""
        import pre_vault_write

        result = pre_vault_write.validate_vault_write(str(tmp_path / "not_in_vault.md"), "anything")
        assert result.get("allowed", True) is True

    def test_personal_project_in_repo_intel_blocked(self, tmp_path):
        """repo-intel entry referencing personal GitHub URL is blocked."""
        import pre_vault_write

        target = _vault_path(tmp_path, "repo-intel", "my-repo.md")
        content = "# My Repo\ngithub.com/sergeeey/my-repo\nsome content"

        with patch.object(Path, "home", return_value=tmp_path):
            result = pre_vault_write.validate_vault_write(target, content)

        assert result["allowed"] is False
        assert "repo-intel" in result.get("reason", "").lower()

    def test_project_missing_path_field_blocked(self, tmp_path):
        """Project .md without ## Path: field is blocked."""
        import pre_vault_write

        target = _vault_path(tmp_path, "projects", "my-project.md")
        content = "# My Project\n\nNo path field here."

        with patch.object(Path, "home", return_value=tmp_path):
            result = pre_vault_write.validate_vault_write(target, content)

        assert result["allowed"] is False

    def test_project_with_path_field_allowed(self, tmp_path):
        """Project .md with ## Path: field passes validation."""
        import pre_vault_write

        target = _vault_path(tmp_path, "projects", "my-project.md")
        content = "# My Project\n\n## Path: D:/my-project/\n\nDescription."

        with patch.object(Path, "home", return_value=tmp_path):
            result = pre_vault_write.validate_vault_write(target, content)

        assert result.get("allowed", True) is True

    def test_auto_folder_write_blocked(self, tmp_path):
        """Writes to _auto/ are blocked — auto-generated content is read-only."""
        import pre_vault_write

        target = _vault_path(tmp_path, "_auto", "patterns.md")
        content = "# Patterns"

        with patch.object(Path, "home", return_value=tmp_path):
            result = pre_vault_write.validate_vault_write(target, content)

        assert result["allowed"] is False
        assert "_auto" in result.get("reason", "")

    def test_auto_folder_traversal_bypass_now_blocked(self, tmp_path):
        """Regression (HIGH, cross-model audit): a path like
        ".../projects/../_auto/foo.md" kept its literal ".." segment through
        relative_to(), so rel_path never started with "_auto/" and the
        read-only guard was silently bypassed -- even though the OS resolves
        the ".." and actually writes into _auto/ when the tool really runs.
        Resolving both sides before relative_to() closes this."""
        import pre_vault_write

        target = _vault_path(tmp_path, "projects", "..", "_auto", "sneaky.md")
        content = "# Sneaky"

        with patch.object(Path, "home", return_value=tmp_path):
            result = pre_vault_write.validate_vault_write(target, content)

        assert result["allowed"] is False
        assert "_auto" in result.get("reason", "")

    def test_substring_special_file_false_positive_now_fixed(self, tmp_path):
        """Regression (external review, 2026-07-21): a path merely CONTAINING the
        substring "_auto" (inside "not_auto_but_contains_auto") used to skip the
        ## Path: requirement entirely -- `"_auto" in file_path` matched it even
        though the file isn't actually in a special directory. Path-component
        matching must NOT treat this as special."""
        import pre_vault_write

        target = _vault_path(tmp_path, "projects", "not_auto_but_contains_auto", "x.md")
        content = "# X\n\nNo path field here."

        with patch.object(Path, "home", return_value=tmp_path):
            result = pre_vault_write.validate_vault_write(target, content)

        assert result["allowed"] is False  # still requires ## Path:, not silently skipped

    def test_uppercase_md_extension_is_validated(self, tmp_path):
        """Regression: `file_path.endswith(".md")` was case-sensitive, so
        PROJECT.MD on Windows bypassed Check 2 entirely."""
        import pre_vault_write

        target = _vault_path(tmp_path, "projects", "MY-PROJECT.MD")
        content = "# My Project\n\nNo path field here."

        with patch.object(Path, "home", return_value=tmp_path):
            result = pre_vault_write.validate_vault_write(target, content)

        assert result["allowed"] is False

    def test_type_mentioned_in_prose_body_does_not_trigger_check3(self, tmp_path):
        """Regression: the old regex searched the WHOLE document for
        `type:\\s*(roadmap|...)`, so ordinary prose mentioning a config example
        like "type: plan" (not in frontmatter) false-triggered Check 3."""
        import pre_vault_write

        target = _vault_path(tmp_path, "projects", "example.md")
        content = (
            "# Example\n\n## Path: D:/Example/\n\n"
            "Here's a config sample:\n\n```\ntype: plan\n```\n\nMore text."
        )

        with patch.object(Path, "home", return_value=tmp_path):
            result = pre_vault_write.validate_vault_write(target, content)

        assert result.get("allowed", True) is True

    def test_type_in_real_frontmatter_still_triggers_check3(self, tmp_path):
        """Control for the fix above: a genuine frontmatter `type: plan` must
        still be caught -- the fix narrows the match, it must not blind it."""
        import pre_vault_write

        target = _vault_path(tmp_path, "projects", "roadmap.md")
        content = (
            "---\ntitle: Roadmap\ntype: plan\n---\n\n# Roadmap\n\n## Path: D:/Roadmap/\n\nContent."
        )

        with patch.object(Path, "home", return_value=tmp_path):
            result = pre_vault_write.validate_vault_write(target, content)

        assert result["allowed"] is False
        assert "type=plan" in result.get("reason", "")

    def test_repo_intel_traversal_bypass_now_blocked(self, tmp_path):
        """Same traversal class applied to the repo-intel check (Check 1),
        not just _auto/ (Check 4) -- both rely on the same normalized
        rel_path_str now."""
        import pre_vault_write

        target = _vault_path(tmp_path, "projects", "..", "repo-intel", "my-repo.md")
        content = "# My Repo\ngithub.com/sergeeey/my-repo\nsome content"

        with patch.object(Path, "home", return_value=tmp_path):
            result = pre_vault_write.validate_vault_write(target, content)

        assert result["allowed"] is False
        assert "repo-intel" in result.get("reason", "").lower()


class TestRealHookEntrypoint:
    """Regression (HIGH, external re-audit 2026-07-07): main() read
    hook_input["parameters"] instead of the real "tool_input" field the
    Claude Code PreToolUse envelope actually uses -- file_path was always ""
    so this hook silently allowed every write, and it was also never
    registered in settings.json at all. Both are now fixed; these tests
    exercise the real envelope shape via stdin, matching security_verify.py's
    test convention (TestMain)."""

    def _run_main(self, monkeypatch, data: dict) -> str:
        import pre_vault_write

        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(data)))
        buf = io.StringIO()
        with patch("sys.stdout", buf):
            pre_vault_write.main()
        return buf.getvalue()

    def test_real_envelope_denies_repo_intel_personal_project(self, tmp_path, monkeypatch):
        with patch.object(Path, "home", return_value=tmp_path):
            target = _vault_path(tmp_path, "repo-intel", "my-repo.md")
            data = {
                "tool_name": "Write",
                "tool_input": {
                    "file_path": target,
                    "content": "# My Repo\ngithub.com/sergeeey/my-repo\nsome content",
                },
            }
            out = self._run_main(monkeypatch, data)

        assert '"permissionDecision": "deny"' in out or '"permissionDecision":"deny"' in out
        assert "repo-intel" in out.lower()

    def test_real_envelope_silent_on_valid_write(self, tmp_path, monkeypatch):
        """Matches security_verify.py's convention: no objection -> no output."""
        with patch.object(Path, "home", return_value=tmp_path):
            target = _vault_path(tmp_path, "projects", "my-project.md")
            data = {
                "tool_name": "Write",
                "tool_input": {
                    "file_path": target,
                    "content": "# My Project\n\n## Path: D:/my-project/\n\nDescription.",
                },
            }
            out = self._run_main(monkeypatch, data)

        assert out == ""

    def test_non_write_edit_tool_silent(self, monkeypatch):
        data = {"tool_name": "Bash", "tool_input": {"command": "ls"}}
        out = self._run_main(monkeypatch, data)
        assert out == ""

    def test_missing_file_path_silent(self, monkeypatch):
        data = {"tool_name": "Write", "tool_input": {"content": "no path here"}}
        out = self._run_main(monkeypatch, data)
        assert out == ""

    def test_malformed_json_fails_closed(self, monkeypatch):
        """Regression (issue #195, external audit 2026-07-15 follow-up):
        parse_stdin()'s old default {} return on bad JSON was
        indistinguishable from "nothing to check", so main()'s `if not
        hook_input: return` silently allowed the write -- fail_closed=True
        on hook_main never saw an exception to react to. Now uses
        parse_stdin(strict=True) and explicitly denies instead."""
        import pre_vault_write

        monkeypatch.setattr("sys.stdin", io.StringIO("not valid json {"))
        buf = io.StringIO()
        with patch("sys.stdout", buf):
            pre_vault_write.main()  # WHY no pytest.raises: caught internally, still doesn't crash
        out = buf.getvalue()
        assert '"permissionDecision": "deny"' in out or '"permissionDecision":"deny"' in out

    def test_edit_reconstructs_full_content_not_just_new_string(self, tmp_path, monkeypatch):
        """Regression: checking new_string alone would miss a repo-intel
        violation that's already in the file and untouched by this specific
        edit -- reconstruction against the real on-disk content catches it."""
        with patch.object(Path, "home", return_value=tmp_path):
            target_path = Path(_vault_path(tmp_path, "repo-intel", "my-repo.md"))
            target_path.parent.mkdir(parents=True, exist_ok=True)
            target_path.write_text(
                "# My Repo\ngithub.com/sergeeey/my-repo\nold content", encoding="utf-8"
            )
            data = {
                "tool_name": "Edit",
                "tool_input": {
                    "file_path": str(target_path),
                    "old_string": "old content",
                    "new_string": "new content, unrelated to the violation",
                },
            }
            out = self._run_main(monkeypatch, data)

        assert '"permissionDecision": "deny"' in out or '"permissionDecision":"deny"' in out

    def test_edit_reconstruction_honors_replace_all(self, tmp_path):
        """Regression (external review, 2026-07-21): a hardcoded count=1 in
        str.replace() undercounts when the real Edit used replace_all=True --
        a violation introduced only by the SECOND occurrence of old_string
        would be invisible to validate_vault_write()'s reconstructed view."""
        import pre_vault_write

        target_path = Path(_vault_path(tmp_path, "projects", "x.md"))
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_text("# X\n\nold\n\nmore text\n\nold\n\nend", encoding="utf-8")
        tool_input = {
            "file_path": str(target_path),
            "old_string": "old",
            "new_string": "type: plan",
            "replace_all": True,
        }

        reconstructed = pre_vault_write._reconstruct_content(str(target_path), tool_input)
        assert reconstructed.count("old") == 0
        assert reconstructed.count("type: plan") == 2

    def test_edit_reconstruction_without_replace_all_replaces_only_first(self, tmp_path):
        """Control for the fix above: without replace_all, behavior must stay count=1,
        matching what a real (non-replace_all) Edit call actually does."""
        import pre_vault_write

        target_path = Path(_vault_path(tmp_path, "projects", "x.md"))
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_text("old\n\nmore text\n\nold\n\nend", encoding="utf-8")
        tool_input = {
            "file_path": str(target_path),
            "old_string": "old",
            "new_string": "new",
        }

        reconstructed = pre_vault_write._reconstruct_content(str(target_path), tool_input)
        assert reconstructed.count("old") == 1
        assert reconstructed.count("new") == 1


class TestMcpAndMultiEdit:
    """Writes through an Obsidian MCP server never matched Edit|Write, so every vault rule
    could be skipped by calling write_note. Each case drives main() with the real envelope."""

    def _vault(self, tmp_path: Path) -> Path:
        vault = tmp_path / ".claude" / "memory"
        (vault / ".obsidian").mkdir(parents=True)
        return vault

    def _denied(self, monkeypatch, tmp_path: Path, tool: str, tool_input: object) -> bool:
        import pre_vault_write

        data = {"tool_name": tool, "tool_input": tool_input}
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(data)))
        buf = io.StringIO()
        with patch.object(Path, "home", return_value=tmp_path), patch("sys.stdout", buf):
            pre_vault_write.main()
        out = buf.getvalue()
        assert out == "" or '"deny"' in out, out  # never prints "allow"
        return '"deny"' in out

    def test_write_note_into_auto_is_denied_under_both_server_names(self, tmp_path, monkeypatch):
        self._vault(tmp_path)
        for server in ("obsidian-vault", "obsidian"):
            assert self._denied(
                monkeypatch,
                tmp_path,
                f"mcp__{server}__write_note",
                {"path": "_auto/x.md", "content": "text"},
            )

    def test_leading_slash_means_vault_root(self, tmp_path, monkeypatch):
        self._vault(tmp_path)
        assert self._denied(
            monkeypatch,
            tmp_path,
            "mcp__obsidian-vault__write_note",
            {"path": "/_auto/x.md", "content": "text"},
        )

    def test_write_note_checks_content_and_frontmatter(self, tmp_path, monkeypatch):
        self._vault(tmp_path)
        tool = "mcp__obsidian-vault__write_note"
        ok = {"path": "projects/p.md", "content": "# P\n\n## Path: D:/p/\n"}
        assert not self._denied(monkeypatch, tmp_path, tool, ok)
        assert self._denied(monkeypatch, tmp_path, tool, {**ok, "content": "# P\n"})
        for frontmatter in ({"type": "plan"}, '{"type": "plan"}'):
            assert self._denied(monkeypatch, tmp_path, tool, {**ok, "frontmatter": frontmatter})

    def test_append_is_checked_against_the_whole_note(self, tmp_path, monkeypatch):
        vault = self._vault(tmp_path)
        (vault / "projects").mkdir()
        (vault / "projects" / "p.md").write_text("# P\n\n## Path: D:/p/\n", encoding="utf-8")
        assert not self._denied(
            monkeypatch,
            tmp_path,
            "mcp__obsidian-vault__write_note",
            {"path": "projects/p.md", "content": "more\n", "mode": "append"},
        )

    def test_patch_frontmatter_and_tags(self, tmp_path, monkeypatch):
        vault = self._vault(tmp_path)
        (vault / "projects").mkdir()
        (vault / "projects" / "p.md").write_text("# P\n\n## Path: D:/p/\n", encoding="utf-8")
        assert self._denied(
            monkeypatch,
            tmp_path,
            "mcp__obsidian-vault__patch_note",
            {"path": "projects/p.md", "oldString": "## Path: D:/p/", "newString": "gone"},
        )
        assert self._denied(
            monkeypatch,
            tmp_path,
            "mcp__obsidian-vault__update_frontmatter",
            {"path": "projects/p.md", "frontmatter": {"type": "report"}},
        )
        assert not self._denied(
            monkeypatch,
            tmp_path,
            "mcp__obsidian-vault__manage_tags",
            {"path": "projects/p.md", "operation": "add", "tags": ["x"]},
        )
        assert not self._denied(
            monkeypatch,
            tmp_path,
            "mcp__obsidian-vault__manage_tags",
            {"path": "_auto/x.md", "operation": "list"},
        )

    def test_move_and_delete_respect_auto(self, tmp_path, monkeypatch):
        vault = self._vault(tmp_path)
        (vault / "raw").mkdir()
        (vault / "raw" / "n.md").write_text("text", encoding="utf-8")
        for tool, tool_input in (
            ("move_note", {"oldPath": "raw/n.md", "newPath": "_auto/n.md"}),
            ("move_file", {"oldPath": "_auto/n.md", "newPath": "raw/m.md"}),
            ("delete_note", {"path": "_auto/n.md"}),
        ):
            assert self._denied(monkeypatch, tmp_path, f"mcp__obsidian-vault__{tool}", tool_input)

    def test_moving_a_note_without_path_into_projects_is_denied(self, tmp_path, monkeypatch):
        vault = self._vault(tmp_path)
        (vault / "raw").mkdir()
        (vault / "raw" / "n.md").write_text("# N\n", encoding="utf-8")
        assert self._denied(
            monkeypatch,
            tmp_path,
            "mcp__obsidian-vault__move_note",
            {"oldPath": "raw/n.md", "newPath": "projects/n.md"},
        )

    def test_deleting_a_project_note_is_not_a_content_violation(self, tmp_path, monkeypatch):
        self._vault(tmp_path)
        assert not self._denied(
            monkeypatch, tmp_path, "mcp__obsidian-vault__delete_note", {"path": "projects/n.md"}
        )

    def test_multi_edit_is_checked(self, tmp_path, monkeypatch):
        vault = self._vault(tmp_path)
        (vault / "projects").mkdir()
        note = vault / "projects" / "p.md"
        note.write_text("# P\n\n## Path: D:/p/\n", encoding="utf-8")
        assert self._denied(
            monkeypatch,
            tmp_path,
            "MultiEdit",
            {"file_path": str(note), "edits": [{"old_string": "## Path:", "new_string": "Was:"}]},
        )

    def test_mcp_calls_are_ignored_without_an_obsidian_vault(self, tmp_path, monkeypatch):
        assert not self._denied(
            monkeypatch,
            tmp_path,
            "mcp__obsidian-vault__write_note",
            {"path": "_auto/x.md", "content": "text"},
        )

    def test_paths_are_normalised_as_the_server_normalises_them(self, tmp_path, monkeypatch):
        vault = self._vault(tmp_path)
        tool = "mcp__obsidian-vault__write_note"
        for path in (
            " _auto/x.md",
            "\ufeff_auto/x.md ",
            "~/.claude/memory/_auto/x.md",
            str(vault / "_auto" / "x.md"),
            (vault / "_auto" / "x.md").as_posix(),
        ):
            call = {"path": path, "content": "text"}
            assert self._denied(monkeypatch, tmp_path, tool, call), repr(path)
        trailing = {"path": "projects/p.md ", "content": "no path field"}
        assert self._denied(monkeypatch, tmp_path, tool, trailing)

    def test_every_write_mode_sees_frontmatter_and_the_existing_note(self, tmp_path, monkeypatch):
        vault = self._vault(tmp_path)
        (vault / "projects").mkdir()
        note = vault / "projects" / "p.md"
        tool = "mcp__obsidian-vault__write_note"
        note.write_text("# P\n\n## Path: D:/p/\n", encoding="utf-8")
        for mode in ("append", "prepend"):
            call = {
                "path": "projects/p.md",
                "content": "more\n",
                "mode": mode,
                "frontmatter": {"type": "plan"},
            }
            assert self._denied(monkeypatch, tmp_path, tool, call), mode
        # The server keeps existing frontmatter above prepended text, for any unknown mode too.
        note.write_text("---\ntype: plan\n---\n## Path: D:/p/\n", encoding="utf-8")
        for mode in ("prepend", "anything-else"):
            call = {"path": "projects/p.md", "content": "more\n", "mode": mode}
            assert self._denied(monkeypatch, tmp_path, tool, call), mode

    def test_overwrite_header_goes_above_a_block_inside_the_text(self, tmp_path, monkeypatch):
        self._vault(tmp_path)
        call = {
            "path": "projects/p.md",
            "content": "---\ntype: plan\n---\n## Path: D:/p/\n",
            "frontmatter": {"title": "t"},
        }
        assert not self._denied(monkeypatch, tmp_path, "mcp__obsidian-vault__write_note", call)

    def test_any_tag_operation_except_list_is_a_write(self, tmp_path, monkeypatch):
        self._vault(tmp_path)
        for operation in ("rename", None):
            assert self._denied(
                monkeypatch,
                tmp_path,
                "mcp__obsidian-vault__manage_tags",
                {"path": "_auto/x.md", "operation": operation},
            )

    def test_patch_matches_raw_line_endings(self, tmp_path, monkeypatch):
        vault = self._vault(tmp_path)
        (vault / "projects").mkdir()
        (vault / "projects" / "p.md").write_bytes(b"# P\r\n## Path: D:/p/\r\n")
        assert self._denied(
            monkeypatch,
            tmp_path,
            "mcp__obsidian-vault__patch_note",
            {"path": "projects/p.md", "oldString": "\r\n## Path: D:/p/", "newString": ""},
        )

    def test_malformed_edits_do_not_deny(self, tmp_path, monkeypatch):
        vault = self._vault(tmp_path)
        call = {"file_path": str(vault / "raw" / "n.md"), "edits": 5}
        assert not self._denied(monkeypatch, tmp_path, "MultiEdit", call)

    def test_read_tools_and_malformed_fields_are_silent(self, tmp_path, monkeypatch):
        self._vault(tmp_path)
        for tool, tool_input in (
            ("mcp__obsidian-vault__read_note", {"path": "_auto/x.md"}),
            ("mcp__obsidian-vault__write_note", {"path": 5, "content": None}),
            ("mcp__obsidian-vault__move_note", {"oldPath": "_auto/x.md"}),
            ("mcp__obsidian-vault__write_note", "not an object"),
        ):
            assert not self._denied(monkeypatch, tmp_path, tool, tool_input)

    def test_added_tags_are_checked_as_written_content(self, tmp_path, monkeypatch):
        """The server writes the tags into the note: checking the old file let a tag through."""
        vault = self._vault(tmp_path)
        (vault / "knowledge" / "repo-intel").mkdir(parents=True)
        (vault / "knowledge" / "repo-intel" / "external.md").write_text("# E\n", encoding="utf-8")
        call = {"path": "knowledge/repo-intel/external.md", "operation": "add"}
        tool = "mcp__obsidian-vault__manage_tags"
        for tags in (["sergeeey"], "sergeeey"):
            assert self._denied(monkeypatch, tmp_path, tool, {**call, "tags": tags}), tags
        for tags in (["library"], [], None, 5, [5]):
            assert not self._denied(monkeypatch, tmp_path, tool, {**call, "tags": tags}), tags
        removal = {**call, "operation": "remove", "tags": ["sergeeey"]}
        assert not self._denied(monkeypatch, tmp_path, tool, removal)
