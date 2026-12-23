"""Retrieval of recorded lessons: what reaches the context, in what order, and how it is framed.

Found on live data 2026-12-04: lessons written as [AVOID×N] (35 of 82) were invisible to the
"top recurring" list, session start always printed the first three headers of the file, [REPEAT]
lessons never loaded, newer lessons did not outrank older ones, and a playbook whose writer is
switched off was still printed as current. All fixtures here are invented.
"""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import patch

import knowledge_librarian as kl
import pattern_escalation_review as per
import pattern_extractor
import pre_compact
import pytest
import session_start
from lib.lessons import parse_entries, select_for_session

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


CHECK = "- Verified-by: 2026-03-02 pytest tests/test_alpha.py, 12 passed"


class TestLessonStatus:
    def test_tag_without_a_recorded_check_is_not_checked(self):
        bare = parse_entries("### [2026-01-01] [AVOID] [VERIFIED] claim only\n- said so\n")
        backed = parse_entries(f"### [2026-01-01] [AVOID] [VERIFIED] with a check\n{CHECK}\n")
        russian = parse_entries("### [AVOID] [VERIFIED] x\n**Проверено:** 2026-01-02 прогон\n")
        assert [e.status for e in bare] == ["unmarked"]
        assert [e.status for e in backed] == ["checked"]
        assert [e.status for e in russian] == ["checked"]

    def test_the_how_to_check_line_of_the_template_is_not_a_performed_check(self):
        text = "## [AVOID] [VERIFIED] x [×1]\n**Проверка:** grep must return nothing\n"
        assert parse_entries(text)[0].status == "unmarked"

    def test_check_line_of_the_next_entry_does_not_count(self):
        text = f"### [AVOID] [VERIFIED] first\n### [AVOID] second\n{CHECK}\n"
        assert [e.status for e in parse_entries(text)] == ["unmarked", "unmarked"]

    def test_marker_in_the_body_or_in_the_title_text_does_not_set_the_status(self):
        text = (
            "### [2026-01-01] [AVOID] cache lesson\n- [HYPOTHESIS] one detail\n"
            "### [2026-01-02] [AVOID] never present [FALSIFIED] claims as valid\n"
        )
        assert [e.status for e in parse_entries(text)] == ["unmarked", "unmarked"]

    def test_conflicting_evidence_outweighs_an_earlier_check(self):
        text = f"### [AVOID] [VERIFIED] [CONFLICTING] x\n{CHECK}\n"
        assert parse_entries(text)[0].status == "doubtful"

    def test_refuted_lesson_is_not_offered_by_the_librarian(self, monkeypatch, tmp_path):
        _patterns(
            monkeypatch,
            tmp_path,
            "### [2026-11-01] [AVOID×9] [CRITICAL] [FALSIFIED] alpha old claim",
            "- Lesson: AVOID alpha at all costs",
            "### [2026-11-02] [REPEAT] [SUPERSEDED] alpha old approach",
            "### [2026-01-01] [AVOID] [HIGH] alpha still open",
        )
        shown = kl._query_patterns(["alpha"]) + kl._top_avoid_patterns(5)
        shown += kl._query_repeat_patterns(["alpha"])
        assert any("still open" in line for line in shown)
        assert not any("old claim" in line or "old approach" in line for line in shown)
        assert not any("at all costs" in line for line in shown)

    def test_refuted_lesson_is_not_picked_for_session_start(self):
        text = "### [2026-11-01] [AVOID×9] [CRITICAL] [FALSIFIED] old claim\n"
        assert select_for_session(parse_entries(text)) == []

    def test_checked_critical_outranks_repeated_unchecked_ones(self, monkeypatch, tmp_path):
        lines = (
            "### [2026-10-01] [AVOID×9] [CRITICAL] alpha repeated one",
            "### [2026-10-02] [AVOID×8] [CRITICAL] alpha repeated two",
            "### [2026-03-01] [AVOID×1] [CRITICAL] [VERIFIED] alpha checked",
            CHECK,
        )
        path = _patterns(monkeypatch, tmp_path, *lines)
        assert "alpha checked" in kl._top_avoid_patterns(5)[0]
        assert kl._top_avoid_patterns(5)[0].lstrip("⚠ ").startswith("(checked)")
        assert "alpha checked" in kl._query_patterns(["alpha"])[0]
        entries = parse_entries(path.read_text(encoding="utf-8"))
        assert "alpha checked" in select_for_session(entries)[0].title

    def test_older_entry_carries_no_status_label(self, monkeypatch, tmp_path):
        _patterns(monkeypatch, tmp_path, "### [2026-01-01] [AVOID×7] alpha older")
        line = kl._top_avoid_patterns(5)[0]
        assert "(checked)" not in line and "(unconfirmed)" not in line

    def test_escalation_offers_promotion_only_for_checked_entries(self):
        text = (
            "### [2026-01-01] [AVOID×7] repeated but never checked\n"
            "### [2026-01-02] [AVOID×3] [VERIFIED] bare tag only\n"
            f"### [2026-01-03] [AVOID×3] [VERIFIED] backed by a check\n{CHECK}\n"
            "### [2026-01-04] [AVOID×9] [FALSIFIED] refuted one\n"
        )
        message = per._format_message(
            per._extract_escalation_candidates(text), per._checked_titles(text)
        )
        promotable, pending = message.split("Not verified", 1)
        assert "backed by a check" in promotable
        assert "never checked" in pending and "bare tag only" in pending
        assert "never checked" not in promotable and "refuted one" not in message

    def test_reminder_does_not_ask_to_increment_a_refuted_pattern(self):
        message = pattern_extractor.build_reminder_message(
            "abc1234", "fix: x", "x", [("[2026-01-01] [AVOID] [FALSIFIED] alpha", 2)]
        )
        assert "do NOT increment" in message and "Same bug?" not in message

    def test_compaction_does_not_drop_a_refutation(self, tmp_path):
        path = tmp_path / "patterns.md"
        path.write_text(
            "### [2026-01-01] [AVOID×9] cache warmup before alpha deploy breaks sessions\n"
            "### [2026-02-01] [AVOID×2] [FALSIFIED] cache warmup before alpha deploy breaks "
            "sessions\n- refuted by a control run\n",
            encoding="utf-8",
        )
        assert pre_compact._dedup_patterns(path) == 0
        assert "refuted by a control run" in path.read_text(encoding="utf-8")


class TestLessonStatusReviewFindings:
    """Cases an independent review broke on 2026-12-04; invented fixtures."""

    FENCED = "```bash\n# run the check\npytest -q\n```\n"

    def test_fenced_command_does_not_end_the_entry_before_its_check_line(self):
        text = f"### [AVOID] [VERIFIED] x\n{self.FENCED}{CHECK}\n"
        assert parse_entries(text)[0].status == "checked"

    def test_refuted_body_stays_hidden_after_a_fenced_comment(self, monkeypatch, tmp_path):
        _patterns(
            monkeypatch,
            tmp_path,
            "### [FALSIFIED] [AVOID] alpha x",
            self.FENCED + "- Lesson: AVOID alpha in body of refuted",
        )
        assert kl._query_patterns(["alpha"]) == []

    def test_refuted_list_item_is_not_offered(self, monkeypatch, tmp_path):
        _patterns(
            monkeypatch,
            tmp_path,
            "- [FALSIFIED] [AVOID] alpha bullet refuted [×4]",
            "- [2026-01-01] [FALSIFIED] [AVOID] alpha dated refuted",
        )
        assert kl._query_patterns(["alpha"]) == []

    def test_refutation_tag_at_the_end_of_the_line_is_not_trusted(self):
        text = "### [AVOID] alpha trailing [×5] [FALSIFIED]\n"
        assert parse_entries(text)[0].status == "doubtful"

    def test_category_tag_that_resembles_a_status_is_not_one(self):
        text = (
            "## [AVOID] [Superseded deps] pinned versions drift [×1]\n"
            "## [AVOID] [Verified builds] cache is stale [×1]\n**Проверено:** прогон\n"
        )
        assert [e.status for e in parse_entries(text)] == ["unmarked", "unmarked"]

    def test_body_line_of_a_checked_entry_is_not_labelled_checked(self, monkeypatch, tmp_path):
        _patterns(
            monkeypatch,
            tmp_path,
            "### [VERIFIED] [AVOID] main claim",
            CHECK.replace("alpha", "beta"),
            "- Side note: AVOID alpha too [×2] (never checked)",
        )
        assert all("(checked)" not in line for line in kl._query_patterns(["alpha"]))

    def test_same_title_unchecked_entry_is_not_offered_for_promotion(self):
        text = (
            f"### [VERIFIED] [AVOID×3] same title\n{CHECK}\n"
            "### [VERIFIED] [AVOID] same title [×5]\n- no check recorded\n"
        )
        message = per._format_message(
            per._extract_escalation_candidates(text), per._checked_titles(text)
        )
        assert "Checked (a check is recorded)" not in message

    def test_compaction_keeps_a_suffixed_refutation_tag(self, tmp_path):
        path = tmp_path / "patterns.md"
        title = "cache warmup before alpha deploy breaks sessions"
        path.write_text(
            f"### [AVOID] [FALSIFIED_BY_RUN_7] {title} [×1]\n- refuted by run 7\n"
            f"### [AVOID] {title} [×3]\n",
            encoding="utf-8",
        )
        pre_compact._dedup_patterns(path)
        assert "refuted by run 7" in path.read_text(encoding="utf-8")

    @pytest.mark.parametrize(
        "extra",
        [
            "## [FALSIFIED] [AVOID] other lesson\n- refuted by control run",
            "- Verified-by: 2026-12-01 pytest 3 passed",
        ],
    )
    def test_compaction_keeps_a_status_or_check_inside_the_body(self, tmp_path, extra):
        path = tmp_path / "patterns.md"
        title = "cache warmup before alpha deploy breaks sessions"
        path.write_text(
            f"### [AVOID] {title} [×1]\nbody\n{extra}\n### [AVOID] {title} [×3]\n",
            encoding="utf-8",
        )
        pre_compact._dedup_patterns(path)
        assert extra.splitlines()[-1] in path.read_text(encoding="utf-8")

    def test_refutation_mentioned_inside_a_title_does_not_change_its_status(self):
        text = "## [AVOID] never delete a [FALSIFIED] entry from the file [×1]"
        assert parse_entries(text)[0].status == "unmarked"

    def test_hooks_still_import_with_an_older_lessons_module(self, tmp_path):
        hooks = Path(__file__).resolve().parent.parent / "hooks"
        copy = tmp_path / "hooks"
        shutil.copytree(hooks, copy, ignore=shutil.ignore_patterns("__pycache__"))
        (copy / "lib" / "lessons.py").write_text("", encoding="utf-8")  # no new names
        code = "; ".join(
            [
                "import pattern_escalation_review as per, pattern_extractor as pe",
                "assert per._checked_titles('## [VERIFIED] [AVOID] x') == frozenset()",
                "assert 'x' in pe.build_reminder_message('a', 'fix: x', 'x', [('[AVOID] x', 1)])",
            ]
        )
        done = subprocess.run(
            [sys.executable, "-c", code],
            cwd=copy,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert done.returncode == 0, done.stderr


class TestLessonStatusSecondReview:
    """Cases the second independent review broke on 2026-12-04; invented fixtures."""

    @pytest.mark.parametrize(
        "body",
        [
            "```\n- Verified-by: 2026-12-01 example\n```",  # an example, not a record
            "- Verified-by: TBD",
            "**Проверено:** не запускалась",
            "**Проверено:** дата, команда или артефакт, результат",  # template left unfilled
        ],
    )
    def test_not_a_recorded_check(self, body):
        assert parse_entries(f"### [AVOID] [VERIFIED] x\n{body}\n")[0].status == "unmarked"

    def test_unclosed_fence_does_not_borrow_the_next_entrys_check(self):
        text = (
            "### [AVOID] [VERIFIED] alpha bare claim\n```bash\necho\n"
            f"### [AVOID] beta lesson\n{CHECK}\n```\nx\n```\n"
        )
        assert parse_entries(text)[0].status != "checked"

    @pytest.mark.parametrize("tail", ["[FALSIFIED] by run 7", "[FALSIFIED]:"])
    def test_refutation_after_the_title_overrides_a_check(self, tail):
        text = f"### [AVOID] [VERIFIED] delta claim [×3] {tail}\n{CHECK}\n"
        assert parse_entries(text)[0].status == "doubtful"

    def test_subheading_does_not_release_a_refuted_body(self, monkeypatch, tmp_path):
        _patterns(
            monkeypatch,
            tmp_path,
            "### [FALSIFIED] [AVOID] alpha old claim",
            "#### Details",
            "- AVOID alpha at all costs",
        )
        assert kl._query_patterns(["alpha"]) == []

    def test_items_under_a_refuted_header_are_not_trusted(self):
        text = (
            "## [FALSIFIED] [AVOID] alpha old claim\n"
            "- [AVOID] alpha: always retry three times\n"
            "## [AVOID] beta separate\n"
        )
        assert [e.status for e in parse_entries(text)] == ["refuted", "doubtful", "unmarked"]

    @pytest.mark.parametrize("marker", ["1.", "+"])
    def test_other_list_markers_carry_their_tags(self, monkeypatch, tmp_path, marker):
        _patterns(monkeypatch, tmp_path, f"{marker} [FALSIFIED] [AVOID] alpha listed [×4]")
        assert kl._query_patterns(["alpha"]) == []

    def test_fenced_copy_is_not_a_promotion_candidate(self):
        text = (
            f"## [AVOID] [VERIFIED] alpha thing [×3]\n{CHECK}\n"
            "```\n## [AVOID] [VERIFIED] alpha thing [×7]\n```\n"
        )
        assert [count for _, count in per._extract_escalation_candidates(text)] == [3]

    def test_compaction_keeps_a_doubt_marker(self, tmp_path):
        path = tmp_path / "patterns.md"
        title = "cache warmup before alpha deploy breaks sessions"
        path.write_text(
            f"### [AVOID] [HYPOTHESIS] {title} [×1]\n### [AVOID] {title} [×3]\n",
            encoding="utf-8",
        )
        pre_compact._dedup_patterns(path)
        assert "[HYPOTHESIS]" in path.read_text(encoding="utf-8")

    def test_weekly_review_survives_a_lessons_module_without_status(self, tmp_path):
        hooks = Path(__file__).resolve().parent.parent / "hooks"
        copy = tmp_path / "hooks"
        shutil.copytree(hooks, copy, ignore=shutil.ignore_patterns("__pycache__"))
        older = [
            "from collections import namedtuple",
            "def parse_entries(content): return [namedtuple('L', 'title')('x')]",
            "def _fenced_lines(lines): return set()",
        ]
        (copy / "lib" / "lessons.py").write_text("\n".join(older), encoding="utf-8")
        code = "; ".join(
            [
                "import pattern_escalation_review as per",
                "t = '## [AVOID] x [\\u00d73]'",
                "assert per._extract_escalation_candidates(t)",
                "assert per._checked_titles(t) == frozenset()",
            ]
        )
        done = subprocess.run(
            [sys.executable, "-c", code],
            cwd=copy,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert done.returncode == 0, done.stderr


class TestLessonStatusThirdReview:
    """Ways an unverified or refuted lesson still came out checked; invented fixtures."""

    @pytest.mark.parametrize(
        "later",
        [
            "- Recurrence 2026-06-01: [FALSIFIED] did not reproduce",
            "[FALSIFIED] re-run showed the opposite.",
            "- **Status:** [REFUTED 2026-06-01] see incident",
            "- Recurrence 2026-06-01: [CONFLICTING] new log disagrees",
        ],
    )
    def test_contradiction_written_in_the_body_revokes_the_check(self, later):
        text = f"### [VERIFIED] [AVOID] foo [×3]\n{CHECK}\n{later}\n"
        assert parse_entries(text)[0].status == "doubtful"
        assert per._checked_titles(text) == frozenset()

    @pytest.mark.parametrize("tag", ["[NEEDS-REAL-DATA]", "[VERIFIED-SYNTHETIC]", "[WEAKENED]"])
    def test_not_validated_markers_revoke_the_check(self, tag):
        text = f"### [VERIFIED] [AVOID] foo [×3] {tag}\n{CHECK}\n"
        assert parse_entries(text)[0].status == "doubtful"

    def test_tagged_subheading_under_a_refuted_group_is_not_checked(self):
        text = (
            "## [FALSIFIED] [AVOID] old group\n"
            f"### [VERIFIED] [AVOID] child [×3]\n{CHECK}\n"
            "- [AVOID] another item\n"
            f"## [VERIFIED] [AVOID] next group\n{CHECK}\n"
        )
        assert [e.status for e in parse_entries(text)] == [
            "refuted",
            "doubtful",
            "doubtful",
            "checked",
        ]


class TestCheckLineBelongsToItsOwnLesson:
    """A check written under another lesson's line must not make the entry above checked."""

    @pytest.mark.parametrize(
        "other",
        [
            "- [VERIFIED] [AVOID] beta",
            "- [HIGH] [AVOID] beta",
            "- [2026-06-01] [VERIFIED] [AVOID] beta",
            "- 2026-06-01 [AVOID] beta",
            "- **[VERIFIED]** [AVOID] beta",
            "- *[VERIFIED]* [AVOID] beta",
            "- `[VERIFIED]` [AVOID] beta",
            "- [VERIFIED]: [AVOID] beta",
            "- [VERIFIED] - [AVOID] beta",
            "+ [VERIFIED] [AVOID] beta",
            "1. [VERIFIED] [AVOID] beta",
            "2) [AVOID] beta",
            "[VERIFIED] [REPEAT×2] beta",
        ],
    )
    def test_a_check_below_another_lesson_is_not_borrowed(self, other):
        text = f"## [VERIFIED] [AVOID×3] alpha\n{other}\n{CHECK}\n"
        assert parse_entries(text)[0].status == "unmarked"
        assert not any("alpha" in title for title in per._checked_titles(text))

    @pytest.mark.parametrize(
        "line",
        [
            "- compare the [VERIFIED] [AVOID] wording",
            "- [incident](notes.md) [AVOID] list",
            "1. first step",
        ],
    )
    def test_an_ordinary_line_keeps_the_check(self, line):
        text = f"## [VERIFIED] [AVOID] alpha\n{line}\n{CHECK}\n"
        assert [e.status for e in parse_entries(text)] == ["checked"]

    def test_the_own_check_before_another_lesson_still_counts(self):
        text = f"## [VERIFIED] [AVOID] alpha\n{CHECK}\n1. [VERIFIED] [AVOID] beta\n"
        assert parse_entries(text)[0].status == "checked"

    @pytest.mark.parametrize(
        "body",
        [
            f"{CHECK}\n- [FALSIFIED] [AVOID] did not reproduce",
            f"- [VERIFIED] [AVOID] beta\n{CHECK}\n[FALSIFIED] a re-run showed the opposite.",
        ],
    )
    def test_a_contradiction_is_still_reported(self, body):
        text = f"## [VERIFIED] [AVOID×3] alpha\n{body}\n"
        assert parse_entries(text)[0].status == "doubtful"
