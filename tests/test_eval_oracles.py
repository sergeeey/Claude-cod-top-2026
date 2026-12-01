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
