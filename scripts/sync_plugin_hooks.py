#!/usr/bin/env python3
"""Generate hooks/hooks.json (the plugin-format hook manifest) from
hooks/settings.json (the classic-installer format) -- filesystem-authoritative,
never hand-edited.

WHY this exists (P0-C, external audit 2026-07-24): the plugin manifest schema
requires hooks at `hooks/hooks.json` (bare `{"hooks": {...}}`), a different
shape from `hooks/settings.json` (a full Claude Code settings file with
permissions/hooks/spinnerTips/etc, and `__PYTHON_CMD__`/`__CLAUDE_HOME__`
placeholders substituted by install.sh at install time -- placeholders that
mean nothing to a plugin install, which has no install.sh step). Before this,
`/plugin install` almost certainly didn't wire any of the 95 hooks at all
(main audit finding, packaging scored 2.5/10) -- confirmed live this session
via `claude plugin marketplace add` + `claude plugin install`: the generated
hooks.json copies into the plugin cache and 128 skills alongside it.

WHY a generator, not a hand-maintained second file: hooks/settings.json and
hooks/hooks.json would otherwise be two independent sources of truth for the
same 95 hooks across 24 events -- exactly the class of drift this repo's own
sync_doc_counts.py exists to prevent for hook/agent/skill COUNTS. This script
applies the same discipline to hook CONTENT: hooks.json is always regenerated
from settings.json, never edited by hand.

Placeholder substitution:
  __PYTHON_CMD__ __CLAUDE_HOME__/<script> [args]
      -> sh "${CLAUDE_PLUGIN_ROOT}/scripts/plugin_launch.sh" <script> [args]; exit $LASTEXITCODE
  __CLAUDE_HOME__ elsewhere -> "${CLAUDE_PLUGIN_ROOT}" (Claude Code's native plugin-root
      substitution, resolved at hook-invocation time)

A plugin has no install step that could pick the interpreter, so plugin_launch.sh does it at run
time (found 2026-12-01: a bare `python3` does not exist on most Windows machines). The command
runs in sh, or in Git Bash on Windows. Without Git Bash Claude Code uses PowerShell, where `sh`
is missing and `exit $LASTEXITCODE` ends with 0, so nothing is blocked; in sh the same words
end with the launcher's own exit code. One command is left to fail there on purpose: the one
of session_start.py, so that Claude Code shows an error naming `sh` when a session starts
(a SessionStart hook cannot block anything).

Usage:
    python scripts/sync_plugin_hooks.py            # regenerate hooks/hooks.json
    python scripts/sync_plugin_hooks.py --check     # report drift, write nothing (exit 1 if drift)
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
SETTINGS = REPO / "hooks" / "settings.json"
OUT = REPO / "hooks" / "hooks.json"


_LAUNCHER = 'sh "${CLAUDE_PLUGIN_ROOT}/scripts/plugin_launch.sh"'
_HOOK_COMMAND = re.compile(r"^__PYTHON_CMD__ __CLAUDE_HOME__/(?P<script>\S+)(?P<rest>( \S+)*)$")


# PowerShell reports that `sh` is not recognized (in the user's language) and the command ends
# with 1; the comment is for whoever reads this manifest
_NOTICE_SCRIPT = "hooks/session_start.py"
_NOTICE = (
    "  # sh was not found: on Windows install Git for Windows. Without it no hook of this"
    " plugin runs, the protective ones included"
)


def _command(text: str) -> str:
    """The plugin's form of one command of settings.json."""
    match = _HOOK_COMMAND.match(text)
    if not match:
        if "__PYTHON_CMD__" in text:
            raise ValueError(f"a hook command of a shape the plugin cannot run: {text}")
        return text.replace("__CLAUDE_HOME__", '"${CLAUDE_PLUGIN_ROOT}"')
    words = [_LAUNCHER, match["script"]]
    for word in match["rest"].split():
        if word == "__PYTHON_CMD__":
            words.append("__python__")
        elif word.startswith("__CLAUDE_HOME__/"):
            words.append('"' + word.replace("__CLAUDE_HOME__", "${CLAUDE_PLUGIN_ROOT}") + '"')
        else:
            words.append(word)
    ending = _NOTICE if match["script"] == _NOTICE_SCRIPT else "; exit $LASTEXITCODE"
    return " ".join(words) + ending


def _substitute(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _substitute(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_substitute(v) for v in obj]
    if isinstance(obj, str):
        return _command(obj)
    return obj


def generate() -> str:
    data = json.loads(SETTINGS.read_text(encoding="utf-8"))
    transformed = _substitute(data["hooks"])
    # WHY newline="\n" explicit, not write_text default (same lesson as
    # sync_doc_counts.py, 2026-07-19 CRLF incident): keep LF endings on Windows.
    return json.dumps({"hooks": transformed}, indent=2, ensure_ascii=False) + "\n"


def main() -> int:
    check_only = "--check" in sys.argv
    generated = generate()

    # WHY Path.open(...).read() instead of Path.read_text(newline=""): the
    # `newline` kwarg on read_text() only exists since Python 3.13 -- this
    # repo's CI matrix runs 3.11/3.12, where passing it raises TypeError at
    # runtime (same fix already applied in sync_doc_counts.py, 2026-07-19).
    if OUT.exists():
        with OUT.open(encoding="utf-8", newline="") as f:
            current = f.read()
    else:
        current = None

    if current == generated:
        print("[sync-plugin-hooks] hooks/hooks.json already matches settings.json — nothing to do.")
        return 0

    if check_only:
        print("[sync-plugin-hooks] DRIFT: hooks/hooks.json does not match settings.json.")
        print("[sync-plugin-hooks] Run: python scripts/sync_plugin_hooks.py")
        return 1

    OUT.write_text(generated, encoding="utf-8", newline="")
    print(f"[sync-plugin-hooks] regenerated {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
