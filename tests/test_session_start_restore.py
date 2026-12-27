"""The mission block must survive large or unreadable project memory (acceptance 2026-11-27)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
# A long hook output reaches a session only as a preview of about its first 2 KB.
PREVIEW_CHARS = 2000


def _project(tmp_path: Path) -> tuple[Path, Path]:
    home, project = tmp_path / "home", tmp_path / "home" / "work" / "project"
    mission = project / ".claude" / "mission"
    mission.mkdir(parents=True)
    contract = mission / "CONTRACT.md"
    contract.write_text(
        "# M\n\n## Goal\n" + "Ship the report to the reviewers. " * 20 + "\n\n"
        "## DoD\n1. Report exists.\n\n## Constraints\nNo live changes.\n",
        encoding="utf-8",
    )
    tool = [sys.executable, str(ROOT / "scripts" / "goal_state.py")]
    paths = ["--contract", str(contract), "--state", str(mission / "state.json")]
    subprocess.run([*tool, "init", *paths], check=True, capture_output=True, timeout=30)
    subprocess.run(
        [
            *tool,
            "decide",
            *paths,
            "--verdict",
            "CONTINUE",
            "--evidence",
            "draft",
            "--next",
            "finish section 2",
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )
    (project / ".claude" / "memory").mkdir()
    return home, project


def _run(home: Path, project: Path) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE_")}
    env.update(HOME=str(home), USERPROFILE=str(home), PYTHONIOENCODING="utf-8")
    return subprocess.run(
        [sys.executable, str(ROOT / "hooks" / "session_start.py")],
        input='{"source": "compact"}',
        cwd=project,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )


def _assert_restored(result: subprocess.CompletedProcess) -> None:
    assert result.returncode == 0, result.stderr
    head = result.stdout[:PREVIEW_CHARS]
    for needle in (
        "=== ACTIVE MISSION",
        "Goal: Ship the report",
        "last decision CONTINUE",
        "next: finish section 2",
        "=== END MISSION ===",
    ):
        assert needle in head, needle


def test_mission_fits_the_preview_despite_large_project_memory(tmp_path):
    home, project = _project(tmp_path)
    memory = project / ".claude" / "memory"
    (memory / "activeContext.md").write_text("# ctx\n" + "line of context\n" * 2000, "utf-8")
    (memory / "decisions.md").write_text("# decisions\n" + "line\n" * 2000, "utf-8")
    result = _run(home, project)
    assert len(result.stdout) > PREVIEW_CHARS, "the case needs an output longer than the preview"
    # Over 10,000 chars (CRLF counts twice) the harness keeps only the preview.
    assert len(result.stdout) + result.stdout.count("\n") < 10_000
    _assert_restored(result)


@pytest.mark.parametrize("name", ["activeContext.md", "decisions.md"])
@pytest.mark.parametrize("encoding", ["cp1251", "utf-16"])
def test_memory_in_another_encoding_does_not_hide_the_mission(tmp_path, name, encoding):
    home, project = _project(tmp_path)
    (project / ".claude" / "memory" / name).write_text("Контекст проекта\n" * 5, encoding=encoding)
    _assert_restored(_run(home, project))
