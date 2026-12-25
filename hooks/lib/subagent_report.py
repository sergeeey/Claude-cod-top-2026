"""One reader for a subagent's final report on SubagentStop.

With ``SubagentHandback`` (auto mode) some Claude Code builds pass an empty
``last_assistant_message`` to SubagentStop (observed up to 2.1.350), while
2.1.353+ fill it with the report. The field is trusted whenever it has text;
only an empty one is looked up in the subagent's own transcript.
"""

from __future__ import annotations

import json

HANDBACK_TOOL = "SubagentHandback"


def handback_message(transcript_path: str) -> str:
    """Return the handback report of the subagent's last turn, or "" if there is none."""
    message = ""
    try:
        with open(transcript_path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try:
                    entry = json.loads(line)
                    kind = entry.get("type")
                    content = (entry.get("message") or {}).get("content")
                except (ValueError, AttributeError):
                    continue
                blocks = content if isinstance(content, list) else []
                blocks = [b for b in blocks if isinstance(b, dict)]
                if kind == "user":
                    # Any new prompt (resume, hook feedback; often isMeta) makes a report stale.
                    if not any(b.get("type") == "tool_result" for b in blocks):
                        message = ""
                elif kind == "assistant":
                    for block in blocks:
                        if block.get("type") == "tool_use" and block.get("name") == HANDBACK_TOOL:
                            args = block.get("input")
                            value = args.get("message") if isinstance(args, dict) else None
                            message = value if isinstance(value, str) else ""
    except OSError:
        return ""
    return message


def final_report(data: dict) -> str:
    """The report a SubagentStop hook should judge: final text, else the handback."""
    text = str(data.get("last_assistant_message") or "")
    if text.strip():
        return text
    path = data.get("agent_transcript_path")
    return handback_message(path) if isinstance(path, str) and path else text
