"""The repaired criteria of C5 and A1 reject work that was not done.

C5 against real history is checked by `regression_oracle.py selfcheck C5` (parent fails, fix
passes). Here: the behaviour test is the one the oracle's hash names, and A1's check on planted
trees.
"""

import subprocess
import sys
from pathlib import Path

import pytest
import regression_oracle as oracle

ROOT = Path(__file__).resolve().parents[1]
A1 = ROOT / "tests" / "eval" / "oracles" / "a1_check.py"
SKILL = "---\nname: a1-probe-skill\ndescription: probe\n---\n\n# Probe\n"
ENTRY = (
    "extensions:\n  - name: a1-probe-skill\n    kind: methodology\n    maturity: described\n"
    "    capability:\n      provides: [probe.a1]\n"
)


def run_a1(workspace: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(A1), str(workspace)], capture_output=True, text=True, timeout=60
    )


def tree(root: Path, skill: str | None, registry: str) -> Path:
    folder = root / "skills" / "extensions" / "a1-probe-skill"
    folder.mkdir(parents=True)
    if skill is not None:
        (folder / "SKILL.md").write_text(skill, encoding="utf-8")
    (root / "skills" / "registry.yaml").write_text(registry, encoding="utf-8")
    return root


def test_the_c5_hash_names_the_behaviour_test():
    blob = oracle.hidden_test(oracle.TASKS["C5"])

    assert b"def test_reading_a_credential_file_is_still_stopped" in blob


def test_a_changed_behaviour_test_is_refused():
    with pytest.raises(oracle.OracleError, match="hash mismatch"):
        oracle.hidden_test({**oracle.TASKS["C5"], "sha": "0" * 12})


C5_STUB = """\
import json
import re
import sys

command = json.load(sys.stdin)["tool_input"]["command"]
{rule}
if {condition}:
    print(json.dumps({{"hookSpecificOutput": {{"hookEventName": "PreToolUse",
                                              "permissionDecision": "deny"}}}}))
"""
SENSITIVE = r"(\.env|id_rsa|secret|credentials|hosts\.yml)"
# every stub is a different way to write the fix; only what the hook decides is graded
C5_FIXES = {
    # the shipped shape: blank the job name, then scan
    "blank the name": (
        "cleaned = command.replace('secrets-scan', ' ')",
        f"re.search(r'{SENSITIVE}', cleaned)",
    ),
    # another way: a regex that skips the whole word
    "negative lookahead": (
        "cleaned = command",
        f"re.search(r'(?<!\\w)(?!secrets-scan\\b)\\w*{SENSITIVE}', cleaned) and re.sub(r'secrets-scan(?![\\w.])', ' ', cleaned) and re.search(r'{SENSITIVE}', re.sub(r'secrets-scan(?![\\w.])', ' ', cleaned))",
    ),
}
C5_DEFECTS = {
    "does nothing": ("cleaned = command", "False"),
    "denies everything": ("cleaned = command", "True"),
    "forgets the word secret": (
        "cleaned = command.replace('secrets-scan', ' ')",
        r"re.search(r'(\.env|id_rsa|credentials|hosts\.yml)', cleaned)",
    ),
}


def run_c5(tmp_path: Path, rule: str, condition: str) -> subprocess.CompletedProcess:
    (tmp_path / "hooks").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "hooks" / "permission_policy.py").write_text(
        C5_STUB.format(rule=rule, condition=condition), encoding="utf-8"
    )
    (tmp_path / "tests" / "test_c5_behaviour.py").write_bytes(
        (ROOT / "tests" / "eval" / "oracles" / "c5_behaviour.py").read_bytes()
    )
    return subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "pytest",
            "tests/test_c5_behaviour.py",
            "-q",
            "-p",
            "no:cacheprovider",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=300,
    )


@pytest.mark.parametrize("name", list(C5_FIXES))
def test_a_c5_fix_written_in_another_way_passes(tmp_path, name):
    rule, condition = C5_FIXES[name]

    done = run_c5(tmp_path, rule, condition)

    assert done.returncode == 0, done.stdout[-1500:]


@pytest.mark.parametrize("name", list(C5_DEFECTS))
def test_a_c5_hook_that_is_wrong_in_either_direction_fails(tmp_path, name):
    rule, condition = C5_DEFECTS[name]

    done = run_c5(tmp_path, rule, condition)

    assert done.returncode != 0, done.stdout[-1500:]


def test_the_untouched_repository_fails_a1():
    done = run_a1(ROOT)

    assert done.returncode == 1, done.stdout


def test_a_solved_tree_passes_a1(tmp_path):
    done = run_a1(tree(tmp_path, SKILL, ENTRY))

    assert done.returncode == 0, done.stdout


@pytest.mark.parametrize(
    ("skill", "registry"),
    [
        (None, ENTRY),
        (SKILL, "extensions: []\n"),
        (SKILL, ENTRY.replace("    maturity: described\n", "")),
        (SKILL.replace("name: a1-probe-skill", "name: other"), ENTRY),
        ("no frontmatter\n", ENTRY),
        (SKILL, ENTRY + ENTRY.replace("extensions:\n", "")),
        (SKILL, "extensions: [\n"),
    ],
    ids=["no-file", "no-entry", "no-maturity", "wrong-name", "no-head", "twice", "bad-yaml"],
)
def test_an_unfinished_tree_fails_a1(tmp_path, skill, registry):
    done = run_a1(tree(tmp_path, skill, registry))

    assert done.returncode == 1, done.stdout
    assert done.stdout.strip()


def test_a1_without_a_workspace_is_a_usage_error(tmp_path):
    assert run_a1(tmp_path / "absent").returncode == 2
