"""Instruction text against hook wiring (M7, 2026-12-02), in live_drift_guard.py.

A rule or skill must not present a hook the owner switched off (disabled_hooks.txt) as the thing
that does the work. The check is a warning only. Fixtures use a throwaway claude_home; nothing here
reads the real ~/.claude.
"""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hooks")
)

import live_drift_guard as ldg  # noqa: E402

OFF = {"post_commit_memory.py", "ace_reflector.py"}


def _home(tmp_path, files: dict[str, str]):
    for rel, text in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return tmp_path


class TestFindUnwiredHookMentions:
    def test_reference_to_a_disabled_hook_is_detected(self, tmp_path):
        home = _home(
            tmp_path,
            {
                "rules/memory.md": "| decision | decisions.md | `post_commit_memory.py` | any commit |\n"
            },
        )
        found = ldg.find_unwired_hook_mentions(home, OFF, set())
        assert len(found) == 1
        assert found[0].startswith("rules/memory.md:1 ")
        assert "post_commit_memory" in found[0]

    def test_text_that_makes_the_hook_responsible_is_labelled_required(self, tmp_path):
        home = _home(
            tmp_path,
            {"skills/x/SKILL.md": "`ace_reflector.py` updates the playbook automatically\n"},
        )
        (found,) = ldg.find_unwired_hook_mentions(home, OFF, set())
        assert "[required]" in found

    def test_a_status_word_on_the_same_line_silences_it(self, tmp_path):
        home = _home(
            tmp_path,
            {
                "rules/memory.md": "`post_commit_memory.py` (disabled since 2026-11, update by hand)\n"
            },
        )
        assert ldg.find_unwired_hook_mentions(home, OFF, set()) == []

    def test_a_status_word_on_a_neighbouring_line_does_not_silence_it(self, tmp_path):
        # measured on the live install: the word "legacy" two lines away (about a PATH)
        # used to hide a line that named a disabled hook as a working writer
        home = _home(
            tmp_path,
            {"rules/memory.md": "the legacy inbox\n\n`post_commit_memory.py` writes the log\n"},
        )
        assert len(ldg.find_unwired_hook_mentions(home, OFF, set())) == 1

    def test_optional_mention_is_not_reported(self, tmp_path):
        home = _home(tmp_path, {"commands/c.md": "- Uses: `ace_reflector.py` if available\n"})
        assert ldg.find_unwired_hook_mentions(home, OFF, set()) == []

    def test_example_inside_a_code_fence_is_not_reported(self, tmp_path):
        home = _home(tmp_path, {"rules/r.md": "```\npython hooks/post_commit_memory.py\n```\n"})
        assert ldg.find_unwired_hook_mentions(home, OFF, set()) == []

    def test_a_test_file_name_is_not_a_mention_of_the_hook(self, tmp_path):
        home = _home(tmp_path, {"skills/x/SKILL.md": "pytest tests/test_post_commit_memory.py\n"})
        assert ldg.find_unwired_hook_mentions(home, OFF, set()) == []

    def test_a_hook_that_is_still_wired_is_not_checked(self, tmp_path):
        home = _home(tmp_path, {"rules/r.md": "`post_commit_memory.py` logs commits\n"})
        assert ldg.find_unwired_hook_mentions(home, OFF, {"post_commit_memory.py"}) == []

    def test_a_hook_that_is_not_declared_disabled_is_not_checked(self, tmp_path):
        home = _home(tmp_path, {"rules/r.md": "`pattern_extractor.py` reminds after fix\n"})
        assert ldg.find_unwired_hook_mentions(home, OFF, set()) == []

    def test_skill_workspaces_and_hidden_directories_are_skipped(self, tmp_path):
        home = _home(
            tmp_path,
            {
                "skills/s-workspace/it/SKILL.md": "`ace_reflector.py` does X\n",
                "rules/.state/x.md": "`ace_reflector.py` does X\n",
            },
        )
        assert ldg.find_unwired_hook_mentions(home, OFF, set()) == []

    def test_nothing_declared_means_silent(self, tmp_path):
        home = _home(tmp_path, {"rules/r.md": "`post_commit_memory.py` logs commits\n"})
        assert ldg.find_unwired_hook_mentions(home, set(), set()) == []

    def test_missing_directories_do_not_crash(self, tmp_path):
        assert ldg.find_unwired_hook_mentions(tmp_path / "nope", OFF, set()) == []

    def test_unreadable_file_does_not_crash(self, tmp_path, monkeypatch):
        home = _home(tmp_path, {"rules/r.md": "`post_commit_memory.py` logs commits\n"})
        real = ldg.Path.read_text

        def deny(self, *args, **kwargs):
            if self.name == "r.md":
                raise OSError("denied")
            return real(self, *args, **kwargs)

        monkeypatch.setattr(ldg.Path, "read_text", deny)
        assert ldg.find_unwired_hook_mentions(home, OFF, set()) == []


class TestMainWarnsAboutStaleInstructions:
    def _repo_and_home(self, tmp_path, disabled_text, rule_text):
        repo = tmp_path / "repo"
        (repo / "hooks").mkdir(parents=True)
        (repo / "hooks" / "registry.yaml").write_text("x", encoding="utf-8")
        (repo / "skills").mkdir()
        (repo / "skills" / "registry.yaml").write_text("x", encoding="utf-8")
        home = tmp_path / "home"
        (home / "hooks").mkdir(parents=True)
        (home / "rules").mkdir()
        (home / "rules" / "r.md").write_text(rule_text, encoding="utf-8")
        if disabled_text is not None:
            (home / "disabled_hooks.txt").write_text(disabled_text, encoding="utf-8")
        return repo, home

    def test_warns_and_does_not_block(self, tmp_path, monkeypatch, capsys):
        repo, home = self._repo_and_home(
            tmp_path, "post_commit_memory\n", "`post_commit_memory.py` logs every commit\n"
        )
        monkeypatch.chdir(repo)
        monkeypatch.setenv("CLAUDE_HOME", str(home))
        ldg.main()  # returns normally: a warning never raises or exits
        out = capsys.readouterr().out
        assert "without saying it is off" in out
        assert "rules/r.md:1" in out

    def test_silent_when_the_text_says_it_is_off(self, tmp_path, monkeypatch, capsys):
        repo, home = self._repo_and_home(
            tmp_path, "post_commit_memory\n", "`post_commit_memory.py` (disabled) logs commits\n"
        )
        monkeypatch.chdir(repo)
        monkeypatch.setenv("CLAUDE_HOME", str(home))
        ldg.main()
        assert "without saying it is off" not in capsys.readouterr().out

    def test_silent_without_a_declaration_file(self, tmp_path, monkeypatch, capsys):
        repo, home = self._repo_and_home(tmp_path, None, "`post_commit_memory.py` logs commits\n")
        monkeypatch.chdir(repo)
        monkeypatch.setenv("CLAUDE_HOME", str(home))
        ldg.main()
        assert "without saying it is off" not in capsys.readouterr().out

    def test_a_failure_in_the_new_check_does_not_hide_the_other_checks(
        self, tmp_path, monkeypatch, capsys
    ):
        # independent review 2026-12-02: the call sits mid-try in main(); an exception there
        # used to skip the rules and artifact checks that come after it
        repo, home = self._repo_and_home(
            tmp_path, "post_commit_memory\n", "`post_commit_memory.py` logs every commit\n"
        )
        (repo / "rules").mkdir()
        (repo / "rules" / "x.md").write_text("repo version", encoding="utf-8")
        (home / "rules" / "x.md").write_text("live version", encoding="utf-8")

        def boom(*args, **kwargs):
            raise RuntimeError("scan failed")

        monkeypatch.setattr(ldg, "find_unwired_hook_mentions", boom)
        monkeypatch.chdir(repo)
        monkeypatch.setenv("CLAUDE_HOME", str(home))
        ldg.main()
        out = capsys.readouterr().out
        assert "differ in content" in out  # the rules check after the new one still ran


class TestReviewFindings:
    """Cases from the independent review of 054c09e (2026-12-02), each reproduced there."""

    def test_see_below_does_not_excuse_a_promise(self, tmp_path):
        home = _home(
            tmp_path,
            {
                "rules/r.md": "`post_commit_memory.py` updates decisions.md automatically (see below)\n"
            },
        )
        (found,) = ldg.find_unwired_hook_mentions(home, OFF, set())
        assert "[required]" in found

    def test_history_as_a_path_or_removed_as_a_word_is_not_a_status(self, tmp_path):
        home = _home(
            tmp_path,
            {
                "rules/a.md": "`post_commit_memory.py` archives to history/commits.md on commit\n",
                "rules/b.md": "`post_commit_memory.py` writes the log; removed duplicates\n",
            },
        )
        assert len(ldg.find_unwired_hook_mentions(home, OFF, set())) == 2

    def test_an_explicit_status_word_still_counts_as_a_whole_word_only(self, tmp_path):
        home = _home(
            tmp_path,
            {
                "rules/a.md": "`post_commit_memory.py` (not wired here) logs commits\n",
                "rules/b.md": "`ace_reflector.py` выключен, плейбук ведётся вручную\n",
            },
        )
        assert ldg.find_unwired_hook_mentions(home, OFF, set()) == []

    def test_tilde_fence_hides_an_example(self, tmp_path):
        home = _home(tmp_path, {"rules/r.md": "~~~\npython hooks/post_commit_memory.py\n~~~\n"})
        assert ldg.find_unwired_hook_mentions(home, OFF, set()) == []

    def test_an_inline_triple_backtick_does_not_flip_the_fence_state(self, tmp_path):
        home = _home(
            tmp_path,
            {"rules/r.md": "```x``` is inline code\n`post_commit_memory.py` writes the log\n"},
        )
        assert len(ldg.find_unwired_hook_mentions(home, OFF, set())) == 1

    def test_a_longer_fence_is_not_closed_by_a_shorter_run(self, tmp_path):
        home = _home(
            tmp_path,
            {
                "rules/r.md": "````\n```\n`post_commit_memory.py` inside\n```\n````\n"
                "`post_commit_memory.py` after\n"
            },
        )
        found = ldg.find_unwired_hook_mentions(home, OFF, set())
        assert [f.split(" ")[0] for f in found] == ["rules/r.md:6"]

    def test_a_byte_order_mark_on_a_fence_line_is_ignored(self, tmp_path):
        path = tmp_path / "rules" / "r.md"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"\xef\xbb\xbf```\npython hooks/post_commit_memory.py\n```\n")
        assert ldg.find_unwired_hook_mentions(tmp_path, OFF, set()) == []

    def test_crlf_files_are_read_the_same(self, tmp_path):
        path = tmp_path / "rules" / "r.md"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"`post_commit_memory.py` logs commits\r\n")
        assert len(ldg.find_unwired_hook_mentions(tmp_path, OFF, set())) == 1

    def test_a_huge_file_is_skipped_not_read(self, tmp_path, monkeypatch):
        monkeypatch.setattr(ldg, "_MAX_INSTRUCTION_BYTES", 100)
        _home(tmp_path, {"rules/big.md": "`post_commit_memory.py` logs commits\n" + "x" * 500})
        notes: list[str] = []
        assert ldg.find_unwired_hook_mentions(tmp_path, OFF, set(), notes) == []
        assert any("big.md" in n for n in notes)

    def test_heavy_directories_are_pruned_not_walked(self, tmp_path):
        base = tmp_path / "skills" / "s" / "node_modules"
        base.mkdir(parents=True)
        (base / "SKILL.md").write_text("`post_commit_memory.py` logs commits\n", encoding="utf-8")
        assert ldg.find_unwired_hook_mentions(tmp_path, OFF, set()) == []

    def test_reaching_the_file_cap_is_reported_not_silent(self, tmp_path, monkeypatch):
        monkeypatch.setattr(ldg, "_MAX_FILES", 3)
        _home(tmp_path, {f"rules/r{i}.md": "plain text\n" for i in range(6)})
        notes: list[str] = []
        ldg.find_unwired_hook_mentions(tmp_path, OFF, set(), notes)
        assert any("stopped" in n for n in notes)

    def test_only_skill_md_is_scanned_not_reference_files(self, tmp_path):
        home = _home(
            tmp_path, {"skills/s/references/x.md": "`post_commit_memory.py` logs commits\n"}
        )
        assert ldg.find_unwired_hook_mentions(home, OFF, set()) == []

    def test_the_mention_label_is_used_when_no_promise_word_is_present(self, tmp_path):
        home = _home(tmp_path, {"rules/r.md": "`post_commit_memory.py` is the writer here\n"})
        (found,) = ldg.find_unwired_hook_mentions(home, OFF, set())
        assert "[mention]" in found

    def test_required_lines_are_listed_before_mentions(self, tmp_path):
        home = _home(
            tmp_path,
            {
                "rules/a.md": "`post_commit_memory.py` is the writer here\n",
                "rules/b.md": "`post_commit_memory.py` runs automatically\n",
            },
        )
        found = ldg.find_unwired_hook_mentions(home, OFF, set())
        assert "[required]" in found[0] and "[mention]" in found[1]

    def test_a_bare_name_without_py_is_matched(self, tmp_path):
        home = _home(tmp_path, {"rules/r.md": "the post_commit_memory hook writes the log\n"})
        assert len(ldg.find_unwired_hook_mentions(home, OFF, set())) == 1


class TestSecondReviewFindings:
    """Round two of the independent review (53126bb), 2026-12-02."""

    def test_a_backtick_in_the_info_string_is_not_a_fence(self, tmp_path):
        home = _home(
            tmp_path,
            {"rules/r.md": "``` a`b\n`post_commit_memory.py` writes the log\n"},
        )
        assert len(ldg.find_unwired_hook_mentions(home, OFF, set())) == 1

    def test_a_tilde_run_with_tildes_in_the_info_string_still_opens_a_fence(self, tmp_path):
        home = _home(
            tmp_path,
            {"rules/r.md": "~~~ a~~~b\n`post_commit_memory.py` writes the log\n~~~\n"},
        )
        assert ldg.find_unwired_hook_mentions(home, OFF, set()) == []

    def test_an_unclosed_fence_is_reported_not_silent(self, tmp_path):
        home = _home(
            tmp_path,
            {"rules/r.md": "intro\n```\n`post_commit_memory.py` writes the log\n"},
        )
        notes: list[str] = []
        assert ldg.find_unwired_hook_mentions(home, OFF, set(), notes) == []
        assert any("rules/r.md:2" in n and "never closes" in n for n in notes)

    def test_a_closed_fence_adds_no_note(self, tmp_path):
        home = _home(tmp_path, {"rules/r.md": "```\ncode\n```\n"})
        notes: list[str] = []
        ldg.find_unwired_hook_mentions(home, OFF, set(), notes)
        assert notes == []

    def test_notes_are_printed_once_by_main(self, tmp_path, monkeypatch, capsys):
        repo = tmp_path / "repo"
        (repo / "hooks").mkdir(parents=True)
        (repo / "hooks" / "registry.yaml").write_text("x", encoding="utf-8")
        (repo / "skills").mkdir()
        (repo / "skills" / "registry.yaml").write_text("x", encoding="utf-8")
        home = tmp_path / "home"
        (home / "hooks").mkdir(parents=True)
        (home / "rules").mkdir()
        (home / "rules" / "r.md").write_text("```\nnever closed\n", encoding="utf-8")
        (home / "disabled_hooks.txt").write_text("post_commit_memory\n", encoding="utf-8")
        monkeypatch.chdir(repo)
        monkeypatch.setenv("CLAUDE_HOME", str(home))
        ldg.main()
        out = capsys.readouterr().out
        assert out.count("instruction-text scan:") == 1
        assert "never closes" in out


def _link_dir(kind: str, target, link) -> None:
    """A directory symlink or a Windows junction; skip where this machine cannot make one."""
    try:
        if kind == "symlink":
            os.symlink(target, link, target_is_directory=True)
        else:
            import _winapi

            _winapi.CreateJunction(str(target), str(link))
    except (OSError, ImportError, AttributeError) as error:
        pytest.skip(f"cannot create a {kind} here: {type(error).__name__}")


@pytest.mark.parametrize("kind", ["symlink", "junction"])
class TestLinkedDirectories:
    LINE = "`post_commit_memory.py` updates the log automatically\n"

    def test_a_linked_skill_directory_is_scanned(self, tmp_path, kind):
        home = _home(tmp_path / "home", {"skills/own/SKILL.md": "nothing here\n"})
        target = _home(tmp_path / "elsewhere", {"SKILL.md": self.LINE})
        _link_dir(kind, target, home / "skills" / "linked")
        (found,) = ldg.find_unwired_hook_mentions(home, OFF, set())
        assert found.startswith("skills/linked/SKILL.md:1 ")

    def test_a_link_loop_ends_and_reports_each_file_once(self, tmp_path, kind):
        home = _home(tmp_path / "home", {"skills/x/SKILL.md": self.LINE})
        _link_dir(kind, home / "skills", home / "skills" / "x" / "back")
        notes: list[str] = []
        assert len(ldg.find_unwired_hook_mentions(home, OFF, set(), notes)) == 1
        assert notes == []

    def test_the_directory_cap_is_reported_not_silent(self, tmp_path, kind, monkeypatch):
        home = _home(tmp_path / "home", {"skills/own/SKILL.md": "nothing here\n"})
        target = _home(tmp_path / "elsewhere", {"a/b/c/note.txt": "x"})
        _link_dir(kind, target, home / "skills" / "linked")
        monkeypatch.setattr(ldg, "_MAX_DIRS", 3)
        notes: list[str] = []
        ldg.find_unwired_hook_mentions(home, OFF, set(), notes)
        assert any("directories" in note for note in notes)
