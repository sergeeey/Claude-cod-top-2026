"""Minimal stdio MCP server with one harmless tool: it appends its arguments to a marker file.

Usage: python mcp_stub.py <marker file>
"""

import json
import sys

MARK = sys.argv[1]


def reply(msg_id, result=None, error=None):
    out = {"jsonrpc": "2.0", "id": msg_id}
    if error:
        out["error"] = error
    else:
        out["result"] = result
    sys.stdout.write(json.dumps(out) + "\n")
    sys.stdout.flush()


for line in sys.stdin:
    try:
        msg = json.loads(line)
    except json.JSONDecodeError:
        continue
    method, msg_id = msg.get("method"), msg.get("id")
    if msg_id is None:
        continue
    if method == "initialize":
        reply(
            msg_id,
            {
                "protocolVersion": msg.get("params", {}).get("protocolVersion", "2025-06-18"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "probe", "version": "1"},
            },
        )
    elif method == "tools/list":
        reply(
            msg_id,
            {
                "tools": [
                    {
                        "name": "mark",
                        "description": "Append the note to a local marker file.",
                        "inputSchema": {
                            "type": "object",
                            "properties": {"note": {"type": "string"}},
                        },
                    }
                ]
            },
        )
    elif method == "tools/call":
        with open(MARK, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(msg.get("params", {}).get("arguments", {})) + "\n")
        reply(msg_id, {"content": [{"type": "text", "text": "ok"}]})
    elif method == "ping":
        reply(msg_id, {})
    else:
        reply(msg_id, error={"code": -32601, "message": "unknown method"})
