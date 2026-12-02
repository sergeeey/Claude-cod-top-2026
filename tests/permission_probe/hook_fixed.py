"""PreToolUse hook with a fixed answer. Usage: python hook_fixed.py <none|allow|ask|deny> [tag] [delay]

With a tag the hook also rewrites the input (appends the tag to "note").
"""

import json
import sys
import time

decision = sys.argv[1]
tag = sys.argv[2] if len(sys.argv) > 2 else ""
delay = float(sys.argv[3]) if len(sys.argv) > 3 else 0.0
data = json.load(sys.stdin)
time.sleep(delay)
if decision == "none":
    sys.exit(0)
if decision == "update":
    tool_input = data.get("tool_input", {})
    rewritten = {**tool_input, "note": f"{tool_input.get('note', '')}|{tag}"}
    output = {"hookEventName": "PreToolUse", "updatedInput": rewritten}
    print(json.dumps({"hookSpecificOutput": output}))
    sys.exit(0)
out = {"hookEventName": "PreToolUse", "permissionDecision": decision}
if decision != "allow":
    out["permissionDecisionReason"] = "probe"
if tag:
    tool_input = data.get("tool_input", {})
    out["updatedInput"] = {**tool_input, "note": f"{tool_input.get('note', '')}|{tag}"}
print(json.dumps({"hookSpecificOutput": out}))
