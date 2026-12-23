"""A1 of tests/eval/e2e-regression-set.md: was the named skill added and registered?

    python tests/eval/oracles/a1_check.py <workspace>

Exit 0 when both are there, 1 with the reasons otherwise, 2 for a usage error. The repository's
gates, run separately, check that the registry stays consistent.
"""

import sys
from pathlib import Path

import yaml

NAME = "a1-probe-skill"
REQUIRED = ("kind", "maturity", "capability")


def problems(workspace: Path) -> list[str]:
    found = []
    skill = workspace / "skills" / "extensions" / NAME / "SKILL.md"
    try:
        head = yaml.safe_load(skill.read_text(encoding="utf-8").split("---")[1])
        if head.get("name") != NAME:
            found.append(f"SKILL.md does not name itself {NAME}")
    except (OSError, IndexError, AttributeError, yaml.YAMLError) as exc:
        found.append(f"no readable SKILL.md with frontmatter: {type(exc).__name__}")
    try:
        text = (workspace / "skills" / "registry.yaml").read_text(encoding="utf-8")
        groups = yaml.safe_load(text).values()
        entries = [
            e
            for group in groups
            if isinstance(group, list)
            for e in group
            if isinstance(e, dict) and e.get("name") == NAME
        ]
    except (OSError, AttributeError, yaml.YAMLError) as exc:
        return [*found, f"skills/registry.yaml is unreadable: {type(exc).__name__}"]
    if len(entries) != 1:
        return [*found, f"{len(entries)} registry entries named {NAME}, expected 1"]
    missing = [key for key in REQUIRED if not entries[0].get(key)]
    return [*found, f"the registry entry lacks {missing}"] if missing else found


def main(argv: list[str]) -> int:
    if len(argv) != 1 or not Path(argv[0]).is_dir():
        print("usage: a1_check.py <workspace directory>")
        return 2
    found = problems(Path(argv[0]))
    for line in found:
        print(line)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
