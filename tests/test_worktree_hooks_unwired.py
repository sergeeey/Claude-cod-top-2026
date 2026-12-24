"""No shipped manifest may take worktree creation away from Claude Code.

A WorktreeCreate hook replaces the built-in `git worktree add` and must print the path it
created (code.claude.com/docs/en/hooks). The shipped one only logged, so every agent with
`isolation: worktree` (builder, tester) and `claude --worktree` failed. Reproduced on Claude
Code 2.1.330 against a mock model on 2026-12-01: without the hook the worktree is created,
with it creation fails with "hook succeeded but returned no worktree path".
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MANIFESTS = ("hooks/settings.json", "hooks/hooks.json")


def _events(manifest: str) -> set[str]:
    return set(json.loads((ROOT / manifest).read_text(encoding="utf-8"))["hooks"])


@pytest.mark.parametrize("manifest", MANIFESTS)
def test_no_manifest_wires_the_worktree_events(manifest):
    events = _events(manifest)

    assert events, manifest
    assert not events & {"WorktreeCreate", "WorktreeRemove"}


def test_shipped_agents_still_ask_for_an_isolated_worktree():
    isolated = {
        path.stem
        for path in (ROOT / "agents").glob("*.md")
        if "\nisolation: worktree" in path.read_text(encoding="utf-8")
    }

    # the point of this fix: these must be able to start
    assert {"builder", "tester"} <= isolated
