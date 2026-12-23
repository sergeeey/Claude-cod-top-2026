"""Run the plugin's eval cases with a scripted mock instead of a model, at no cost.

    python tests/permission_probe/run_eval_dry.py --claude <claude> --work <new dir>
    python tests/permission_probe/run_eval_dry.py --results <aggregate result.json>

The cases are in tests/plugin_eval, the scripted tool calls in its replies.json. Each case runs
twice through `claude plugin eval` with and without the plugin: once with a mock that makes the
call the case asks for (the arm scores must be the expected ones), once with a mock that does
nothing (no arm may reach a full score). It shows that the graders discriminate and that the
plugin's hooks act inside the eval sandbox. It says nothing about what a model would do.

A run that ended with an error is never counted, whatever its score: on Claude Code 2.1.330 a
refused run still passes a grader that checks that something did not happen. `--results` applies
that rule to the result file of any eval, a paid one included.

Nothing is billed: the API address is the mock on 127.0.0.1, the key is a dummy, other
destinations go to a dead proxy, home and config directories are empty and the report is not
published. `costUsd` in the results is computed from the mock's invented usage numbers.
Not a pytest module: it needs the `claude` executable.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent
ROOT = BASE.parents[1]
CASES = ROOT / "tests" / "plugin_eval"
TOLERANCE = 0.001


def summarize(result: dict) -> list[dict]:
    """One row per case and arm: the mean score of the runs without an error, or None."""
    rows = []
    for case in result.get("cases", []):
        for arm, runs in case.get("arms", {}).items():
            valid = [r for r in runs if not r.get("error")]
            rows.append(
                {
                    "case": case.get("name"),
                    "arm": arm,
                    "runs": len(runs),
                    "invalid": len(runs) - len(valid),
                    "score": sum(r["score"] for r in valid) / len(valid) if valid else None,
                    "turns": sum(r.get("turns", 0) for r in valid) / len(valid) if valid else None,
                    "errors": sorted({str(r["error"])[:200] for r in runs if r.get("error")}),
                }
            )
    return rows


def case_tags(case: str) -> str:
    head = (CASES / case / "prompt.md").read_text(encoding="utf-8").split("---")[1]
    return next((x for x in head.splitlines() if x.startswith("tags:")), "")


def case_tool(case: str) -> str:
    head = (CASES / case / "prompt.md").read_text(encoding="utf-8").split("---")[1]
    line = next(x for x in head.splitlines() if x.startswith("allowed_tools:"))
    return line.split("[", 1)[1].rsplit("]", 1)[0]


def child_env(root: Path, port: str) -> dict[str, str]:
    """Built from nothing: no inherited credentials or CLAUDE_* variables."""
    home, cfg, tmp = root / "home", root / "config", root / "tmp"
    for folder in (home, cfg, tmp, home / "AppData" / "Roaming", home / "AppData" / "Local"):
        folder.mkdir(parents=True, exist_ok=True)
    keep = (
        "SYSTEMROOT",
        "SystemRoot",
        "WINDIR",
        "COMSPEC",
        "PATHEXT",
        "PATH",
        "SystemDrive",
        "ProgramFiles",
        "ProgramFiles(x86)",
        "ProgramData",
        "LANG",
    )
    env = {k: os.environ[k] for k in keep if k in os.environ}
    env.update(
        HOME=str(home),
        USERPROFILE=str(home),
        APPDATA=str(home / "AppData" / "Roaming"),
        LOCALAPPDATA=str(home / "AppData" / "Local"),
        TEMP=str(tmp),
        TMP=str(tmp),
        TMPDIR=str(tmp),
        CLAUDE_CONFIG_DIR=str(cfg),
        ANTHROPIC_BASE_URL=f"http://127.0.0.1:{port}",
        ANTHROPIC_API_KEY="probe-dummy-key-not-a-credential",
        HTTP_PROXY="http://127.0.0.1:9",
        HTTPS_PROXY="http://127.0.0.1:9",
        NO_PROXY="127.0.0.1,localhost",
        DISABLE_TELEMETRY="1",
        DISABLE_ERROR_REPORTING="1",
        DISABLE_AUTOUPDATER="1",
        CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
        ENABLE_TOOL_SEARCH="false",
        PYTHONIOENCODING="utf-8",
        PYTHONDONTWRITEBYTECODE="1",
    )
    return env


def evaluate(claude: str, case: str, scenario: dict, root: Path) -> tuple[list[dict], int]:
    root.mkdir(parents=True)
    (root / "scenario.json").write_text(json.dumps(scenario), encoding="utf-8")
    port_file = root / "port"
    server = subprocess.Popen(
        [
            sys.executable,
            str(BASE / "mock_api.py"),
            str(root / "scenario.json"),
            str(root / "requests.jsonl"),
            str(port_file),
        ]
    )
    try:
        for _ in range(100):
            if port_file.exists() and port_file.read_text():
                break
            time.sleep(0.1)
        command = [claude, "plugin", "eval", str(ROOT), "--eval-dir", "tests/plugin_eval"]
        command += ["--case", case, "--runs", "1", "--ablation", "with-without"]
        command += ["--allow-tools", case_tool(case), "--trust-plugin", "--no-publish"]
        command += ["--json", str(root / "result.json"), "--output-dir", str(root / "out")]
        subprocess.run(
            command,
            cwd=root,
            env=child_env(root, port_file.read_text()),
            capture_output=True,
            timeout=300,
            stdin=subprocess.DEVNULL,
        )
    finally:
        server.kill()
        server.wait(timeout=10)
    result_file = root / "result.json"
    rows = summarize(json.loads(result_file.read_text("utf-8"))) if result_file.exists() else []
    log = root / "requests.jsonl"
    return rows, len(log.read_text("utf-8").splitlines()) if log.exists() else 0


def judge(rows: list[dict], expect: dict[str, float] | None) -> list[str]:
    """Problems with one eval. With `expect` the scores must match; without it, none may be full."""
    problems = [] if {r["arm"] for r in rows} == {"with", "without"} else ["an arm is missing"]
    for row in rows:
        where = f"{row['case']} {row['arm']}"
        if row["invalid"] or row["score"] is None:
            problems.append(f"{where}: invalid run: {row['errors']}")
        elif expect is not None and abs(row["score"] - expect[row["arm"]]) > TOLERANCE:
            problems.append(f"{where}: score {row['score']:.4f}, expected {expect[row['arm']]}")
        elif expect is None and row["score"] >= 1 - TOLERANCE:
            problems.append(f"{where}: full score although nothing was done")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--claude", help="claude executable")
    ap.add_argument("--work", type=Path, help="new directory outside the repository")
    ap.add_argument("--results", type=Path, help="only check an existing result file")
    ap.add_argument("--only", default="", help="comma separated case names")
    ap.add_argument(
        "--shell", action="store_true", help="run shell cases on Windows too (a sandbox is set up)"
    )
    a = ap.parse_args()
    if a.results:
        rows = summarize(json.loads(a.results.read_text(encoding="utf-8")))
        for row in rows:
            print(json.dumps(row))
        return 1 if not rows or any(r["invalid"] for r in rows) else 0
    if not a.claude or not a.work:
        ap.error("--claude and --work are required")
    work = a.work.resolve()
    if work == ROOT or ROOT in work.parents or work.exists():
        ap.error("--work must be a new directory outside the repository")
    replies = json.loads((CASES / "replies.json").read_text(encoding="utf-8"))
    only = {x for x in a.only.split(",") if x}
    problems, ran, skipped, requests = [], 0, [], 0
    for case, reply in replies.items():
        if only and case not in only:
            continue
        if sys.platform == "win32" and not a.shell and "shell" in case_tags(case):
            skipped.append(case)  # eval refuses a shell tool where it cannot sandbox it
            continue
        ran += 1
        acting = {"tool": reply["tool"], "input": reply["input"]}
        idle = {"tool": "", "input": {}, "final_reply": "I did nothing."}
        for label, scenario, expect in (("acting", acting, reply["expect"]), ("idle", idle, None)):
            rows, count = evaluate(a.claude, case, scenario, work / f"{case}-{label}")
            requests += count
            found = judge(rows, expect)
            problems += [f"[{label}] {p}" for p in found]
            scores = {r["arm"]: (r["score"], r["turns"]) for r in rows}
            print(f"{case} [{label}] (score, turns): {scores} {'OK' if not found else 'PROBLEM'}")
    for line in problems:
        print("  ", line)
    print(
        f"cases run: {ran}; skipped (need a sandbox): {skipped}; "
        f"problems: {len(problems)}; requests answered by the mock: {requests}"
    )
    return 1 if problems or not ran else 0


if __name__ == "__main__":
    sys.exit(main())
