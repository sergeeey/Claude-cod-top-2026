#!/usr/bin/env python3
"""PostToolUseFailure hook: error recovery guidance.

WHY: When tools fail repeatedly, Claude retries the same approach.
This hook tracks failures and suggests the 4-tier recovery protocol.
"""

import json
import sys
from pathlib import Path

FAILURE_LOG = Path.home() / ".claude" / "logs" / "tool_failures.jsonl"

# WHY: F12 — prevent unbounded growth — cap at MAX_LOG_ENTRIES most recent
MAX_LOG_ENTRIES = 1000


def _trim_log(path: Path) -> None:
    """Keep only the last MAX_LOG_ENTRIES lines (JSONL format)."""
    if not path.exists():
        return
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
        if len(lines) > MAX_LOG_ENTRIES:
            trimmed = lines[-MAX_LOG_ENTRIES:]
            path.write_text("\n".join(trimmed) + "\n", encoding="utf-8")
    except OSError:
        pass  # WHY: fail-open — rotation is best-effort


def main() -> None:
    try:
        data = json.load(sys.stdin)
    except (json.JSONDecodeError, EOFError):
        sys.exit(0)
    tool_name = data.get("tool_name", "unknown")
    error = data.get("error", "")
    FAILURE_LOG.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(FAILURE_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps({"tool": tool_name, "error": str(error)[:200]}) + "\n")
        _trim_log(FAILURE_LOG)
    except OSError:
        pass
    recent_count = 0
    try:
        lines = FAILURE_LOG.read_text(encoding="utf-8").strip().split("\n")
        for line in lines[-10:]:
            try:
                if json.loads(line).get("tool") == tool_name:
                    recent_count += 1
            except json.JSONDecodeError:
                continue
    except OSError:
        pass
    if recent_count >= 3:
        print(
            json.dumps(
                {
                    "result": "info",
                    "message": f"[error-recovery] Tool '{tool_name}' failed {recent_count}x. "
                    "4-tier recovery, 3 attempts per problem: T1 re-read error, T2 refresh "
                    "context, T3 different approach. If these were one problem, T4: STOP and "
                    "report to user.",
                }
            )
        )
    sys.exit(0)


if __name__ == "__main__":
    main()
