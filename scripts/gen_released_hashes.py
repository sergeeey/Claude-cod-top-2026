#!/usr/bin/env python3
"""scripts/released_hooks.json: every version of the files an upgrade may replace.

    python scripts/gen_released_hashes.py            # rewrite the list
    python scripts/gen_released_hashes.py --check    # fail if a version is missing from it

upgrade_granting_hooks.py replaces an installed file only if it is on this list, so the list
holds every version in the history of HEAD and of the tags, plus the working tree's. Run it when
one of those files changes. A shallow clone sees less history, so --check only asks that nothing
it can see is missing; it never removes an entry.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from upgrade_granting_hooks import POLICY, RELEASED, REPLACEABLE, UTILS, digest  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def listed(path: str) -> bool:
    return path in (*REPLACEABLE, POLICY, UTILS) or (
        path.startswith("hooks/lib/") and path.endswith(".py") and path.count("/") == 2
    )


def _git(*args: str, data: bytes | None = None) -> bytes:
    done = subprocess.run(
        ["git", "-C", str(ROOT), *args], capture_output=True, check=True, input=data
    )
    return done.stdout


def versions() -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    blobs: dict[str, set[str]] = {}
    # one log of raw changes names every (path, blob) pair, also a blob that two paths share
    log = _git(
        "log",
        "--raw",
        "--no-renames",
        "--no-abbrev",
        "--format=",
        "-m",
        "HEAD",
        "--tags",
        "--",
        "hooks",
        "scripts",
    )
    for line in log.decode("utf-8", "replace").splitlines():
        if not line.startswith(":"):
            continue
        meta, _, path = line.partition("\t")
        sha = meta.split()[3]
        if listed(path) and set(sha) != {"0"}:
            blobs.setdefault(sha, set()).add(path)
    wanted = "".join(f"{sha}\n" for sha in sorted(blobs)).encode()
    stream = _git("cat-file", "--batch", data=wanted)
    position = 0
    while position < len(stream):
        end = stream.index(b"\n", position)
        header = stream[position:end].split()
        if header[-1] == b"missing":
            position = end + 1
            continue
        sha, size = header[0].decode(), int(header[2])
        content = stream[end + 1 : end + 1 + size]
        position = end + 2 + size
        for path in blobs[sha]:
            found.setdefault(path, set()).add(digest(content))
    for file in [
        *ROOT.glob("hooks/*.py"),
        *ROOT.glob("hooks/lib/*.py"),
        *ROOT.glob("scripts/*.py"),
    ]:
        path = file.relative_to(ROOT).as_posix()
        if listed(path):
            found.setdefault(path, set()).add(digest(file.read_bytes()))
    return found


def main(argv: list[str]) -> int:
    target = ROOT / RELEASED
    old = json.loads(target.read_text(encoding="utf-8"))["released"] if target.exists() else {}
    seen = versions()
    if "--check" in argv:
        missing = {
            p: len(h - set(old.get(p, []))) for p, h in seen.items() if h - set(old.get(p, []))
        }
        if missing:
            print(f"[released-hooks] versions missing from {RELEASED}: {missing}")
            print("[released-hooks] run: python scripts/gen_released_hashes.py")
            return 1
        print(f"[released-hooks] {RELEASED} covers {sum(map(len, seen.values()))} versions.")
        return 0
    merged = {
        path: sorted(seen.get(path, set()) | set(old.get(path, [])))
        for path in sorted({*seen, *old})
    }
    text = json.dumps({"format": 1, "released": merged}, indent=1) + "\n"
    target.write_text(text, encoding="utf-8", newline="\n")
    print(f"[released-hooks] wrote {sum(map(len, merged.values()))} versions to {RELEASED}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
