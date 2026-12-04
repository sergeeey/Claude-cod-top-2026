"""Retrieval of recorded lessons: what reaches the context, in what order, and how it is framed.

Found on live data 2026-12-04: lessons written as [AVOID×N] (35 of 82) were invisible to the
"top recurring" list, session start always printed the first three headers of the file, [REPEAT]
lessons never loaded, newer lessons did not outrank older ones, and a playbook whose writer is
switched off was still printed as current. All fixtures here are invented.
"""

from __future__ import annotations

import io
import os
import sys
import time
from unittest.mock import patch

import knowledge_librarian as kl
import pattern_extractor
import pre_compact
import session_start

FAKE = "hunter2"  # invented value; the lesson path must not repeat it


def _patterns(monkeypatch, tmp_path, *lines):
    path = tmp_path / "patterns.md"
    path.write_text("# Patterns\n" + "\n".join(lines) + "\n", encoding="utf-8")
    monkeypatch.setattr(kl, "PATTERNS_PATH", path)
    return path


class TestTopRecurring:
    def test_counted_tag_is_listed_and_ranks_above_single(self, monkeypatch, tmp_path):
        _patterns(
            monkeypatch,
            tmp_path,
            "### [2026-09-10] [AVOID] [HIGH] once only",
            "### [2026-09-07] [AVOID×7] [HIGH] seven times",
        )
        out = kl._top_avoid_patterns(5)
        assert len(out) == 2
        assert "seven times" in out[0]
        assert "[×7]" in out[0]

    def test_tail_counter_with_plus_is_read(self, monkeypatch, tmp_path):
        _patterns(monkeypatch, tmp_path, "### [2026-03-05] shell chaining [AVOID] [×3+]")
        assert "[×3]" in kl._top_avoid_patterns(5)[0]

    def test_second_level_header_is_an_entry(self, monkeypatch, tmp_path):
        _patterns(monkeypatch, tmp_path, "## [AVOID×4] gate describes itself too widely")
        assert "[×4]" in kl._top_avoid_patterns(5)[0]

    def test_prose_mention_and_fenced_template_are_not_entries(self, monkeypatch, tmp_path):
        _patterns(
            monkeypatch,
            tmp_path,
            "A note: entries are tagged [AVOID] or [REPEAT].",
            "```",
            "### [2026-01-01] [AVOID] example inside a template block",
            "```",
            "### [2026-09-07] [AVOID] real one",
        )
        out = kl._top_avoid_patterns(5)
        assert len(out) == 1
        assert "real one" in out[0]

    def test_unconfirmed_entry_is_labelled_and_ranked_after(self, monkeypatch, tmp_path):
        _patterns(
            monkeypatch,
            tmp_path,
            "### [2026-09-10] [AVOID×5] [HIGH] [HYPOTHESIS] maybe latency grows",
            "### [2026-09-01] [AVOID] checked fact",
        )
        out = kl._top_avoid_patterns(5)
        assert "checked fact" in out[0]
        assert "unconfirmed" in out[1]


class TestFileShapes:
    def test_unclosed_fence_does_not_hide_later_entries(self, monkeypatch, tmp_path):
        _patterns(monkeypatch, tmp_path, "```", "### [2026-09-07] [AVOID] after a stray fence")
        assert "after a stray fence" in kl._top_avoid_patterns(5)[0]

    def test_title_with_a_date_format_word_is_not_a_placeholder(self, monkeypatch, tmp_path):
        _patterns(monkeypatch, tmp_path, "### [2026-09-07] [AVOID] parse YYYY-MM-DD strictly")
        assert kl._top_avoid_patterns(5)

    def test_avoid_lesson_that_mentions_repeat_is_still_found(self, monkeypatch, tmp_path):
        _patterns(
            monkeypatch,
            tmp_path,
            "### [2026-09-01] [AVOID] [HIGH] marking a lesson [REPEAT] too early",
        )
        assert kl._query_patterns(["lesson"])


class TestQueryByKeyword:
    def test_newer_lesson_comes_first_at_equal_severity(self, monkeypatch, tmp_path):
        _patterns(
            monkeypatch,
            tmp_path,
            "### [2024-01-10] [AVOID] timeout: use 5 seconds",
            "### [2026-11-20] [AVOID] timeout: use 30 seconds",
        )
        assert "30 seconds" in kl._query_patterns(["timeout"])[0]

    def test_matching_repeat_lesson_is_returned_separately(self, monkeypatch, tmp_path):
        _patterns(
            monkeypatch,
            tmp_path,
            "### [2026-09-05] [AVOID] cache: never store the result",
            "### [2026-09-09] [REPEAT×2] cache: store the result with a version key",
        )
        avoid = kl._query_patterns(["cache"])
        assert len(avoid) == 1 and "never store" in avoid[0]
        repeat = kl._query_repeat_patterns(["cache"])
        assert len(repeat) == 1 and "version key" in repeat[0]

    def test_repeat_lesson_is_redacted(self, monkeypatch, tmp_path):
        _patterns(monkeypatch, tmp_path, f"### [2026-09-09] [REPEAT] config: password={FAKE} works")
        out = kl._query_repeat_patterns(["config"])
        assert out and FAKE not in out[0]


class TestLibrarianContext:
    def _run(self, monkeypatch, tmp_path, focus):
        monkeypatch.setattr(kl, "_read_current_focus", lambda: focus)
        monkeypatch.setattr(kl, "_query_wiki_raw_titles", lambda *a, **k: [])
        monkeypatch.setattr(kl, "_read_index_topics", lambda: "")
        monkeypatch.setattr(kl, "parse_stdin", lambda: {})
        monkeypatch.setattr(kl.cogniml_client, "advise", lambda *a, **k: "")
        monkeypatch.delenv("CLAUDE_INVOKED_BY", raising=False)
        with patch("sys.stdout", new_callable=io.StringIO) as out:
            try:
                kl.main()
            except SystemExit:
                pass
            return out.getvalue()

    def test_repeat_only_lesson_reaches_the_context(self, monkeypatch, tmp_path):
        _patterns(monkeypatch, tmp_path, "### [2026-09-09] [REPEAT] migration: dry run first")
        monkeypatch.setattr(kl, "PLAYBOOK_PATH", tmp_path / "absent.md")
        assert "dry run first" in self._run(monkeypatch, tmp_path, "database migration plan")

    def test_contradicting_lessons_both_reach_the_context(self, monkeypatch, tmp_path):
        _patterns(
            monkeypatch,
            tmp_path,
            "### [2026-09-05] [AVOID] migration: never run twice",
            "### [2026-09-09] [REPEAT] migration: run twice to prove it is idempotent",
        )
        monkeypatch.setattr(kl, "PLAYBOOK_PATH", tmp_path / "absent.md")
        out = self._run(monkeypatch, tmp_path, "database migration plan")
        assert "never run twice" in out
        assert "idempotent" in out

    def test_lessons_are_framed_as_unverified_records(self, monkeypatch, tmp_path):
        _patterns(monkeypatch, tmp_path, "### [2026-09-07] [AVOID] migration: no dry run")
        monkeypatch.setattr(kl, "PLAYBOOK_PATH", tmp_path / "absent.md")
        assert "not verified facts" in self._run(monkeypatch, tmp_path, "database migration plan")


class TestStalePlaybook:
    def test_old_playbook_gives_no_best_approach(self, monkeypatch, tmp_path):
        path = tmp_path / "playbook.md"
        path.write_text("### old-habit\n- helpful: 5\n- harmful: 1\n", encoding="utf-8")
        old = time.time() - 30 * 86400
        os.utime(path, (old, old))
        monkeypatch.setattr(kl, "PLAYBOOK_PATH", path)
        assert kl._best_approach() == ""

    def test_fresh_playbook_still_gives_best_approach(self, monkeypatch, tmp_path):
        path = tmp_path / "playbook.md"
        path.write_text("### current-habit\n- helpful: 5\n- harmful: 1\n", encoding="utf-8")
        monkeypatch.setattr(kl, "PLAYBOOK_PATH", path)
        assert kl._best_approach() == "current-habit"


class TestSessionStartLessons:
    def _run(self, tmp_path, patterns, playbook_age_days=None):
        memory = tmp_path / ".claude" / "memory"
        memory.mkdir(parents=True)
        (memory / "patterns.md").write_text(patterns, encoding="utf-8")
        if playbook_age_days is not None:
            book = memory / "playbook.md"
            book.write_text("### old-habit\n- helpful: 5\n- harmful: 1\n", encoding="utf-8")
            stamp = time.time() - playbook_age_days * 86400
            os.utime(book, (stamp, stamp))
        with patch("pathlib.Path.home", return_value=tmp_path):
            with patch("sys.stdout", new_callable=io.StringIO) as out:
                session_start.print_accumulated_lessons()
            return out.getvalue()

    LESSONS = "\n".join(
        [
            "### [2026-01-01] [AVOID] first in file",
            "### [2026-01-02] [AVOID] second in file",
            "### [2026-01-03] [AVOID] third in file",
            "### [2026-02-01] [AVOID×7] [HIGH] most repeated",
            "## [AVOID×4] second most repeated",
            "### [2026-12-01] [AVOID] newest entry",
        ]
    )

    def test_shows_most_repeated_and_newest_not_the_first_three(self, tmp_path):
        out = self._run(tmp_path, self.LESSONS)
        assert "[AVOID×7]" in out  # the only CRITICAL/HIGH entry
        assert "second most repeated" in out
        assert "newest entry" in out
        assert "first in file" not in out

    def test_a_critical_lesson_seen_once_is_not_pushed_out_by_repeated_ones(self, tmp_path):
        lessons = ["### [2026-01-01] [AVOID] [CRITICAL] data loss"]
        lessons += [f"### [2026-02-0{i}] [AVOID×{i + 1}] minor {i}" for i in range(1, 6)]
        out = self._run(tmp_path, "\n".join(lessons))
        assert "data loss" in out
        assert "[AVOID×6]" in out

    def test_fresh_playbook_is_still_printed(self, tmp_path):
        out = self._run(tmp_path, self.LESSONS, playbook_age_days=1)
        assert "old-habit" in out

    def test_footer_says_these_are_records_to_verify(self, tmp_path):
        out = self._run(tmp_path, self.LESSONS)
        assert "не проверенные факты" in out

    def test_secret_in_a_lesson_title_is_not_printed(self, tmp_path):
        out = self._run(tmp_path, f"### [2026-09-02] [AVOID] log held password={FAKE}")
        assert "log held" in out
        assert FAKE not in out

    def test_stale_playbook_is_not_printed(self, tmp_path):
        out = self._run(tmp_path, self.LESSONS, playbook_age_days=30)
        assert "old-habit" not in out


class TestPartialDeployment:
    def test_session_start_survives_a_missing_lessons_module(self, monkeypatch, tmp_path):
        memory = tmp_path / ".claude" / "memory"
        memory.mkdir(parents=True)
        (memory / "patterns.md").write_text("### [2026-01-01] [AVOID] x", encoding="utf-8")
        monkeypatch.setitem(sys.modules, "lib.lessons", None)
        with patch("pathlib.Path.home", return_value=tmp_path):
            with patch("sys.stdout", new_callable=io.StringIO) as out:
                session_start.print_accumulated_lessons()
        assert out.getvalue() == ""


class TestCountersInWriters:
    def test_compaction_dedup_keeps_the_entry_with_the_larger_fused_count(self, tmp_path):
        path = tmp_path / "patterns.md"
        title = "gate reports success while checking nothing at all in the pipeline"
        path.write_text(
            f"# P\n### [AVOID] {title} [×2]\nsmaller\n### [AVOID×7] {title}\nlarger\n",
            encoding="utf-8",
        )
        assert pre_compact._dedup_patterns(path) == 1
        text = path.read_text(encoding="utf-8")
        assert "larger" in text
        assert "smaller" not in text

    def test_compaction_does_not_merge_an_avoid_with_a_repeat(self, tmp_path):
        path = tmp_path / "patterns.md"
        title = "retry the whole deployment pipeline after any single failed step in the run"
        path.write_text(
            f"# P\n### [AVOID] {title}\nagainst\n### [REPEAT] {title}\nfor\n",
            encoding="utf-8",
        )
        assert pre_compact._dedup_patterns(path) == 0

    def test_recurrence_reminder_reads_fused_count(self):
        header = "### [2026-09-07] [AVOID×7] keyword hook"
        assert pattern_extractor._extract_counter(header, header + "\n", 0) == 7
