"""The plugin's identifier passes Claude Code's naming rule, and old installs are carried over.

Claude Code 2.1.330 `claude plugin validate` refuses names that pass as Anthropic's own, so
`claude-cod-top-2026` became `cod-top-2026` (owner decision 2026-12-01). A plugin's name is its
identifier in users' settings; the marketplace's `renames` map moves existing installs.
The repository and the marketplace keep their names.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OLD, NEW, MARKETPLACE = "claude-cod-top-2026", "cod-top-2026", "claude-cod-top-2026"
RESERVED_PREFIXES = ("claude-", "anthropic-", "anthropics-", "cc-plugin-")
RESERVED_NAMES = {"claude", "anthropic", "anthropics", "claude-code", "claude-mods"}


def _load(path: str) -> dict:
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def test_every_plugin_name_is_one_claude_code_accepts():
    market = _load(".claude-plugin/marketplace.json")
    names = [_load(".claude-plugin/plugin.json")["name"]]
    names += [entry["name"] for entry in market["plugins"]]

    for name in names:
        assert not name.startswith(RESERVED_PREFIXES), name
        assert name not in RESERVED_NAMES, name


def test_the_manifests_agree_on_the_name():
    core = [e for e in _load(".claude-plugin/marketplace.json")["plugins"] if e["source"] == "./"]

    assert _load(".claude-plugin/plugin.json")["name"] == NEW
    assert [e["name"] for e in core] == [NEW]
    assert NEW in [e["name"] for e in _load("marketplace.json")["plugins"]]


def test_the_marketplace_keeps_its_name_so_registrations_stay_valid():
    assert _load(".claude-plugin/marketplace.json")["name"] == MARKETPLACE


def test_old_installs_are_moved_to_the_new_name():
    market = _load(".claude-plugin/marketplace.json")
    names = {entry["name"] for entry in market["plugins"]}

    assert market["renames"] == {OLD: NEW}
    assert OLD not in names, "an entry under the old name would register the plugin twice"
    assert set(market["renames"].values()) <= names


def test_the_install_instructions_use_the_new_name():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")

    assert f"/plugin install {NEW}@{MARKETPLACE}" in readme
    assert f"/plugin install {OLD}\n" not in readme
