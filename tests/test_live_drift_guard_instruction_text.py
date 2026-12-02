"""Instruction text against hook wiring (M7, 2026-12-02), in live_drift_guard.py.

A rule or skill must not present a hook the owner switched off (disabled_hooks.txt) as the thing
that does the work. The check is a warning only. Fixtures use a throwaway claude_home; nothing here
reads the real ~/.claude.
"""

from __future__ import annotations

import os
import sys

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
