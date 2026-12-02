"""The guard reads the agent definition that is in force, as Claude Code picks it.

Found by the acceptance of 1646c55: a file in the project's plain `agents/` folder switched the
denial off for a user's read-only agent of the same name, and `.claude/agents/` was never read.
Order (code.claude.com/docs/en/sub-agents): the project's `.claude/agents/`, walking up from the
working directory to the repository root, the closest first, then the user's `agents/`; both are
searched in subfolders too.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import agent_tool_scope_guard as guard
import pytest

pytestmark = pytest.mark.security

READ_ONLY = "Read, Grep"


@pytest.fixture
def machine(tmp_path, monkeypatch):
    home = tmp_path / "home"
    project = tmp_path / "repo"
    (home / ".claude").mkdir(parents=True)
    (project / ".git").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.setattr(guard, "LOG_PATH", tmp_path / "log.jsonl")
    monkeypatch.chdir(project)
    return home, project


def _agent(folder: Path, tools: str, filename: str = "reader.md", name: str = "reader") -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / filename).write_text(
        f"---\nname: {name}\ntools: {tools}\n---\nBody.\n", encoding="utf-8"
    )


def _denied(monkeypatch, cwd: Path, tool: str = "Write") -> bool:
    data = {"agent_type": "reader", "tool_name": tool, "tool_input": {}, "cwd": str(cwd)}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(data)))
    out = io.StringIO()
    monkeypatch.setattr("sys.stdout", out)
    guard.main()
    return '"deny"' in out.getvalue()


def test_a_plain_agents_folder_in_the_project_changes_nothing(machine, monkeypatch):
    home, project = machine
    _agent(home / ".claude" / "agents", READ_ONLY)
    _agent(project / "agents", "All tools", "notes.md")

    assert _denied(monkeypatch, project)


def test_a_project_agent_wins_over_a_user_agent(machine, monkeypatch):
    home, project = machine
    _agent(home / ".claude" / "agents", "All tools")
    _agent(project / ".claude" / "agents", READ_ONLY)

    assert _denied(monkeypatch, project)


def test_a_project_only_agent_is_read(machine, monkeypatch):
    _home, project = machine
    _agent(project / ".claude" / "agents", READ_ONLY)

    assert _denied(monkeypatch, project)


def test_the_closest_project_definition_wins_up_to_the_repository_root(machine, monkeypatch):
    _home, project = machine
    nested = project / "a" / "b"
    nested.mkdir(parents=True)
    _agent(project / ".claude" / "agents", "Read, Write")
    assert not _denied(monkeypatch, nested)

    _agent(project / "a" / ".claude" / "agents", READ_ONLY)

    assert _denied(monkeypatch, nested)


def test_nothing_above_the_repository_root_is_read(machine, monkeypatch):
    home, project = machine
    _agent(home / ".claude" / "agents", "All tools")
    _agent(project.parent / ".claude" / "agents", READ_ONLY)

    assert not _denied(monkeypatch, project)


@pytest.mark.parametrize("level", ["user", "project"])
def test_subfolders_are_searched(machine, monkeypatch, level):
    home, project = machine
    base = home if level == "user" else project
    _agent(base / ".claude" / "agents" / "review", READ_ONLY)

    assert _denied(monkeypatch, project)


def test_two_definitions_on_one_level_deny_what_either_denies(machine, monkeypatch):
    _home, project = machine
    folder = project / ".claude" / "agents"
    _agent(folder, "All tools", "a.md")
    _agent(folder / "sub", READ_ONLY, "b.md")

    assert _denied(monkeypatch, project)


def test_the_relocated_config_folder_is_the_users(machine, monkeypatch, tmp_path):
    _home, project = machine
    moved = tmp_path / "moved-config"
    _agent(moved / "agents", READ_ONLY)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(moved))

    assert _denied(monkeypatch, project)


def test_a_write_the_definition_grants_is_not_denied(machine, monkeypatch):
    home, project = machine
    _agent(home / ".claude" / "agents", "Read, Write")

    assert not _denied(monkeypatch, project)


@pytest.mark.parametrize(
    "frontmatter",
    [
        'name: "reader"\ntools: Read, Grep\n',
        "name: 'reader'\ntools: \"Read, Grep\"\n",
        "name: reader\ntools: [Read, Grep]\n",
        'name: reader\ntools: ["Read", "Grep"]\n',
        "name: reader\ntools:\n  - Read\n  - Grep\nmodel: opus\n",
        "name: reader\ntools:\n- Read\n- Grep\n",
        "name: reader\ntools:\nmodel: opus\n",
    ],
)
def test_other_ways_of_writing_a_definition_are_read(machine, monkeypatch, frontmatter):
    home, project = machine
    _agent(home / ".claude" / "agents", "All tools")
    folder = project / ".claude" / "agents"
    folder.mkdir(parents=True)
    (folder / "reader.md").write_text(f"---\n{frontmatter}---\nBody.\n", encoding="utf-8")

    assert _denied(monkeypatch, project)


@pytest.mark.parametrize(
    "tools", ["[Read, Write]", "\n  - Read\n  - Write", '"Read, Write"', "Read, Write  # both"]
)
def test_a_write_granted_in_any_of_these_forms_is_not_denied(machine, monkeypatch, tools):
    home, project = machine
    _agent(home / ".claude" / "agents", tools)

    assert not _denied(monkeypatch, project)


def test_a_comment_or_blank_line_does_not_cut_a_tools_list(machine, monkeypatch):
    home, project = machine
    _agent(home / ".claude" / "agents", "\n  - Read\n  # and writing\n\n  - Write")

    assert not _denied(monkeypatch, project)


def test_the_plain_agents_folder_is_not_searched_below_its_own_files(machine, monkeypatch):
    # it can be a large source tree, and a guard that runs out of time blocks the call
    _home, project = machine
    _agent(project / "agents" / "deep" / "er", READ_ONLY)

    assert not _denied(monkeypatch, project)

    _agent(project / "agents", READ_ONLY)

    assert _denied(monkeypatch, project)
