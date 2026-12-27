"""session_start injects activeContext.md under a cap, keeping the head and marking the cut."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "hooks"))

import session_start  # noqa: E402


def _isolate(monkeypatch, mem_dir: Path) -> None:
    # WHY: main() also prints learning tips, lessons and scope fences from the real
    # home directory. Silence those so the test only sees the active-context block.
    for name in (
        "check_first_run",
        "print_learning_tip",
        "print_accumulated_lessons",
        "auto_update_config_repo",
        "print_scope_fence",
    ):
        monkeypatch.setattr(session_start, name, lambda *a, **k: None)
    monkeypatch.setattr(session_start, "check_new_project", lambda: False)
    monkeypatch.setattr(session_start, "find_project_claude_dir", lambda: mem_dir)
    monkeypatch.delenv("CLAUDE_INVOKED_BY", raising=False)


def test_long_active_context_is_truncated_with_marker(tmp_path, monkeypatch, capsys):
    head = "# activeContext\n## CURRENT STATE\nTASK: keep this line\n"
    history = "".join(f"## Old session {i}\n" + "history line\n" * 40 for i in range(60))
    (tmp_path / "activeContext.md").write_text(head + history, encoding="utf-8")
    _isolate(monkeypatch, tmp_path)

    session_start.main()
    out = capsys.readouterr().out

    assert "TASK: keep this line" in out
    assert "...(truncated:" in out
    assert "full file:" in out
    assert len(out) < session_start.ACTIVE_CONTEXT_MAX_CHARS + 4000


def test_output_stays_under_the_harness_limit(tmp_path, monkeypatch, capsys):
    (tmp_path / "activeContext.md").write_text("# ctx\n" + "state line\n" * 2000, "utf-8")
    (tmp_path / "decisions.md").write_text("# decisions\n" + "decision\n" * 2000, "utf-8")
    _isolate(monkeypatch, tmp_path)

    session_start.main()
    out = capsys.readouterr().out

    # Windows writes CRLF, so every newline counts twice; keep room for lessons and fences.
    assert len(out) + out.count("\n") < 9_000


def test_leading_editor_comment_is_not_injected(tmp_path, monkeypatch, capsys):
    body = "# activeContext\n\n<!-- note for editors\nsecond line -->\n## NOW\nTASK: visible\n"
    (tmp_path / "activeContext.md").write_text(body, encoding="utf-8")
    _isolate(monkeypatch, tmp_path)

    session_start.main()
    out = capsys.readouterr().out

    assert "note for editors" not in out
    assert "TASK: visible" in out


def test_text_after_the_comment_close_survives(tmp_path, monkeypatch, capsys):
    body = "# ctx\n<!-- note --> ## NOW\nTASK: visible\n<!-- marker -->\ntail line\n"
    (tmp_path / "activeContext.md").write_text(body, encoding="utf-8")
    _isolate(monkeypatch, tmp_path)

    session_start.main()
    out = capsys.readouterr().out

    assert "## NOW" in out
    assert "TASK: visible" in out
    assert "<!-- marker -->" in out


def test_learning_tip_is_opt_in(tmp_path, monkeypatch, capsys):
    calls = []
    _isolate(monkeypatch, tmp_path)
    monkeypatch.setattr(session_start, "print_learning_tip", lambda: calls.append(1))

    monkeypatch.delenv("CLAUDE_LEARNING_TIPS", raising=False)
    session_start.main()
    assert calls == []

    monkeypatch.setenv("CLAUDE_LEARNING_TIPS", "1")
    session_start.main()
    assert calls == [1]


def test_short_active_context_is_injected_whole(tmp_path, monkeypatch, capsys):
    body = "# activeContext\n## CURRENT STATE\nTASK: short\n"
    (tmp_path / "activeContext.md").write_text(body, encoding="utf-8")
    _isolate(monkeypatch, tmp_path)

    session_start.main()
    out = capsys.readouterr().out

    assert body.strip() in out
    assert "...(truncated:" not in out
