"""Local stand-in for the Messages API: makes the CLI call one chosen tool, logs every request.

Usage: python mock_api.py <scenario.json> <requests.jsonl> <port file>
scenario.json: {"tool": name or "", "input": {...}, "final_reply": text}. With an empty tool the
model calls nothing and only answers. Listens on 127.0.0.1 only.
"""

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCENARIO = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
LOG = Path(sys.argv[2])


def _text(value) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return " ".join(_text(v.get("text", "")) if isinstance(v, dict) else "" for v in value)
    return ""


def _has_tool_result(messages) -> bool:
    return any(
        isinstance(m.get("content"), list)
        and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in m["content"])
        for m in messages
    )


def _count_tool_results(messages) -> int:
    return sum(
        isinstance(b, dict) and b.get("type") == "tool_result"
        for m in messages
        if isinstance(m.get("content"), list)
        for b in m["content"]
    )


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _send(self, body: bytes, ctype: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.close_connection = True

    def do_GET(self):
        self._send(b"{}", "application/json")

    do_HEAD = do_GET

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0) or 0))
        try:
            body = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            body = {}
        names = [t.get("name") for t in body.get("tools", []) or []]
        messages = body.get("messages", []) or []
        record = {
            "path": self.path,
            "model": body.get("model"),
            "stream": body.get("stream", False),
            "n_tools": len(names),
            "has_target": SCENARIO["tool"] in names,
            "tool_result": _has_tool_result(messages),
            "system": _text(body.get("system"))[:600],
            "last": json.dumps(messages[-1], ensure_ascii=False)[:600] if messages else "",
        }
        if SCENARIO.get("record_full"):
            record["full"] = body
        with LOG.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        if "count_tokens" in self.path:
            self._send(b'{"input_tokens": 10}', "application/json")
            return
        if not self.path.startswith("/v1/messages"):
            self._send(b"{}", "application/json")
            return
        # `steps`: several calls one after the other (a skill, then a tool); each answer to a
        # tool result asks for the next one. Without it: the single call of `tool`.
        steps = SCENARIO.get("steps")
        done = _count_tool_results(messages)
        if steps:
            due = steps[done] if done < len(steps) and steps[done]["tool"] in names else None
        elif record["has_target"] and not record["tool_result"]:
            due = {"tool": SCENARIO["tool"], "input": SCENARIO["input"]}
        else:
            due = None
        if due:
            block = {
                "type": "tool_use",
                "id": f"toolu_probe_{done + 1}",
                "name": due["tool"],
                "input": {},
            }
            delta = {"type": "input_json_delta", "partial_json": json.dumps(due["input"])}
            stop = "tool_use"
        else:
            # the conversation itself answers `final_reply`; with no target tool at all, every
            # request that offers tools belongs to it. Anything else is a side request.
            main = record["has_target"] or bool(steps) or (not SCENARIO["tool"] and bool(names))
            reply = (
                SCENARIO.get("final_reply", "done") if main else SCENARIO.get("side_reply", "ok")
            )
            block = {"type": "text", "text": ""}
            delta = {"type": "text_delta", "text": reply}
            stop = "end_turn"
        message = {
            "id": "msg_probe",
            "type": "message",
            "role": "assistant",
            "model": body.get("model"),
            "content": [],
            "stop_reason": None,
            "stop_sequence": None,
            "usage": {"input_tokens": 10, "output_tokens": 1},
        }
        if not body.get("stream"):
            full = dict(block)
            if stop == "tool_use":
                full["input"] = due["input"]
            else:
                full["text"] = delta["text"]
            message.update(content=[full], stop_reason=stop)
            self._send(json.dumps(message).encode(), "application/json")
            return
        events = [
            ("message_start", {"message": message}),
            ("content_block_start", {"index": 0, "content_block": block}),
            ("content_block_delta", {"index": 0, "delta": delta}),
            ("content_block_stop", {"index": 0}),
            (
                "message_delta",
                {
                    "delta": {"stop_reason": stop, "stop_sequence": None},
                    "usage": {"output_tokens": 5},
                },
            ),
            ("message_stop", {}),
        ]
        out = "".join(
            f"event: {name}\ndata: {json.dumps({'type': name, **data})}\n\n"
            for name, data in events
        )
        self._send(out.encode(), "text/event-stream")


server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
Path(sys.argv[3]).write_text(str(server.server_address[1]), encoding="utf-8")
server.serve_forever()
