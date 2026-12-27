#!/usr/bin/env python3
"""Route resolver: task -> machine-readable route artifact over the canonical workflows.

This is a RESOLVER, not a generative super-agent. Given a task type (or free-text goal), it
selects the matching canonical workflow from architecture/workflows/, emits the ordered
capabilities, the rejected alternatives (with reasons), the required verifier, and the memory
sinks -- then validates that artifact against the registry so the route cannot claim a
capability, verifier, or sink that does not exist.

It composes with the safety floor, it does not replace it: capability SELECTION is this
resolver's job; the mandatory safety FLOOR is `hooks/routing_floor_classifier.py` (enforced by
code on every prompt). We import that hook's tier table so the floor shown here is the same one
the hook injects -- single source of truth, no divergence.

Usage:
    python scripts/resolve_route.py "test the hypothesis that X causes Y"
    python scripts/resolve_route.py --task-type scientific-hypothesis
    python scripts/resolve_route.py --task-type scientific-hypothesis --out route.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "hooks"))  # for routing_floor_classifier (single floor source)

from check_architecture import (  # noqa: E402  (path set above)
    WF_DIR,
    _load_yaml,
    build_capability_index,
    iter_skills,
)

REGISTRY = ROOT / "skills" / "registry.yaml"


def _safety_floor(goal: str) -> list[str]:
    """Reuse the hook's tier table so the floor here == the floor the hook injects."""
    try:
        from routing_floor_classifier import _TIERS  # type: ignore
    except ImportError:
        return []
    floors: list[str] = []
    for name, matcher, floor in _TIERS:
        # _TIERS holds signal-matcher callables (lib/classification_signals.py) since
        # the 2026-09-08 dedup refactor -- previously compiled re.Pattern objects with
        # their own .search(); the callables have the same (str) -> Match|None shape.
        if matcher(goal):
            floors.append(f"{name}: {floor}")
    return floors


def load_workflows() -> dict[str, dict[str, Any]]:
    return {wf["id"]: wf for wf in (_load_yaml(p) for p in sorted(WF_DIR.glob("*.yaml")))}


# WHY split into strong/weak (audit, 2026-09-06, live-verified): the original list treated
# "research", "experiment" and "predict" as equally strong as "hypothes"/"causes"/"falsif" --
# but those three are ordinary English words estimand-ops.md's OWN auto-trigger list borrowed
# them from a context where a human already judges relevance, not a blind substring matcher.
# Verified live: "research Python packaging tools", "predict disk usage next week", and "run an
# experiment with button colors" all matched scientific-hypothesis-single before this fix, none
# of them a scientific hypothesis task. A false negative here just raises a clear "no canonical
# workflow matches goal" (see _match_task_type's caller) -- cheap. A false positive silently
# commits an unrelated task to the wrong heavy workflow -- expensive. Bias toward precision.
_STRONG_HYPOTHESIS_SIGNALS = (
    "hypothes",  # stem, not "hypothesis" -- "hypotheses" (plural) diverges at the last 2 letters
    "гипотез",
    "causes",
    "correlat",
    "falsif",
    "estimand",
)

_WEAK_HYPOTHESIS_SIGNALS = (
    "research",
    "experiment",
    "predict",
)

# WHY a separate, checked-first signal set (audit, 2026-09-05/06): the single
# scientific-hypothesis.yaml route always ran boyko-claim-decomposer (whose own
# SKILL.md says "НЕ для: целостный анализ одной простой гипотезы") and
# sci-hypothesis (a GENERATOR, not a tester) for every hypothesis, simple or
# not. boyko-scientific-consortium/SKILL.md already had the correct branch
# rule at the prose level -- "один механизм -> sci-evidence" vs "≥2
# конкурирующих механизма -> boyko-hypothesis-arbiter" -- just never wired into
# this resolver. These are the explicit-plurality/competition signals that
# route to the richer (generate + arbitrate) workflow; their absence is what
# makes a plain "проверь гипотезу" fall through to the new, faster
# scientific-hypothesis-single route instead.
_MULTI_HYPOTHESIS_SIGNALS = (
    "конкурирующ",
    "несколько гипотез",
    "альтернативные гипотез",
    "competing hypothes",
    "multiple hypothes",
    "several hypothes",
    "compare hypothes",
    "hypotheses",  # WHY (Codex review, PR #375): the bare plural word itself is an
    # unambiguous multi-hypothesis signal in English ("test two hypotheses",
    # "test hypotheses A and B") -- narrower phrases above don't cover every
    # way of saying "more than one hypothesis".
    # WHY not a bare "compet" fallback (self-review, 2026-09-06): matched
    # "test the hypothesis that market COMPETition reduces prices" -- a
    # SINGLE hypothesis whose subject matter happens to be economic
    # competition, wrongly routed to the multi-hypothesis workflow just
    # because of the topic, not the hypothesis's actual form. The specific
    # phrases above ("competing hypothes", "compare hypothes") already
    # cover the intended meta-signal without this false-positive.
)

# WHY a separate regex, not another plain-substring entry (Codex review, PR
# #375, 2026-09-06): Russian "гипотез" with NOTHING after it is uniquely
# genitive plural ("of the hypotheses") -- unlike every other case form
# (гипотезА/У/Ы/Е/ОЙ), it does not collide with any singular form, so an
# exact-word match is an unambiguous multi-hypothesis signal ("проверка
# гипотез" = "verification OF HYPOTHESES", plural). The plain substring
# check in _HYPOTHESIS_SIGNALS can't express "stem with nothing following"
# without also breaking the (deliberately loose) "is this about hypotheses
# at all" check that stem powers.
_RUSSIAN_GENITIVE_PLURAL_RE = re.compile(r"\bгипотез\b")

# WHY count occurrences, not another phrase entry (audit, 2026-09-06, live-verified): "сравни
# гипотезу A с гипотезой B" names two DIFFERENT hypotheses, but each individual mention is
# grammatically singular ("гипотезу" accusative, "гипотезой" instrumental) -- neither the bare
# genitive-plural regex above nor any _MULTI_HYPOTHESIS_SIGNALS phrase matches either form. The
# stem itself still appears twice, once per hypothesis, regardless of case/declension -- so
# counting stem occurrences catches "compare X and Y" phrasing that no single fixed phrase can
# enumerate. Verified live: "сравни гипотезу A с гипотезой B" routed to -single before this fix.
_MULTI_STEM_COUNT_THRESHOLD = 2

# WHY a separate signal for generation intent, checked before is_multi
# (Codex review, PR #375, 2026-09-06): scientific-hypothesis-single.yaml has
# no sci-hypothesis step -- it FALSIFIES an already-specified hypothesis, it
# cannot GENERATE one. A goal like "сгенерируй гипотезу о X" or "generate a
# hypothesis about X" has a hypothesis signal but no plurality signal, so
# without this check it would incorrectly fall through to a workflow with
# nothing to generate or subsequently falsify.
_GENERATION_SIGNALS = (
    "сгенерируй",
    "генерация гипотез",
    "придумай гипотез",
    "generate a hypothes",
    "generate hypothes",
    "hypothesis generation",
    "generate a scientific hypothes",
)


def _match_task_type(goal: str, workflows: dict[str, dict[str, Any]]) -> str | None:
    """Very small keyword match goal -> task_type. Deterministic.

    WHY "гипотез" not "гипотеза" (found live, 2026-09-05): every English
    signal here is already stemmed ("correlat" for correlate/correlation,
    "falsif" for falsify/falsifiable) -- "гипотеза" was the one entry left as
    a full word form, and Russian's case endings mean the nominative
    singular "гипотеза" is not a substring of "гипотезу" (accusative),
    "гипотезы" (genitive/plural), etc. Verified live: `resolve_route.py
    "надо проверить научную гипотезу"` raised "no canonical workflow
    matches goal" before this fix, despite routing_floor_classifier.py's own
    safety-floor regex (a sibling hook) already matching the bare stem
    "гипотез" correctly.

    WHY single-vs-multi branching (see _MULTI_HYPOTHESIS_SIGNALS above): a
    hypothesis mention with no explicit plurality/competition/generation
    signal routes to scientific-hypothesis-single by default -- matching
    boyko-scientific-consortium's own stated default ("один механизм" is the
    common case, "≥2 конкурирующих" the exception requiring an explicit
    signal). Falls back to the original richer workflow if the -single
    workflow isn't installed, so an older/partial install doesn't lose
    routing entirely. Generation intent (see _GENERATION_SIGNALS) also
    forces the richer workflow, independent of plurality, because only that
    workflow has the sci-hypothesis GENERATOR step at all.
    """
    goal_l = goal.lower()
    has_strong = any(kw in goal_l for kw in _STRONG_HYPOTHESIS_SIGNALS)
    weak_hits = sum(1 for kw in _WEAK_HYPOTHESIS_SIGNALS if kw in goal_l)
    if not has_strong and weak_hits < 2:
        return None

    needs_richer_workflow = (
        any(kw in goal_l for kw in _MULTI_HYPOTHESIS_SIGNALS)
        or _RUSSIAN_GENITIVE_PLURAL_RE.search(goal_l) is not None
        or any(kw in goal_l for kw in _GENERATION_SIGNALS)
        or goal_l.count("гипотез") >= _MULTI_STEM_COUNT_THRESHOLD
        or goal_l.count("hypothes") >= _MULTI_STEM_COUNT_THRESHOLD
    )
    if needs_richer_workflow and "scientific-hypothesis" in workflows:
        return "scientific-hypothesis"
    if "scientific-hypothesis-single" in workflows:
        return "scientific-hypothesis-single"
    if "scientific-hypothesis" in workflows:
        return "scientific-hypothesis"
    return None


def resolve(goal: str | None, task_type: str | None) -> dict[str, Any]:
    """Build and validate a route artifact. Raises ValueError on any inconsistency."""
    registry = _load_yaml(REGISTRY)
    workflows = load_workflows()
    index = build_capability_index(registry)
    skills_by_name = {s["name"]: s for s in iter_skills(registry)}

    if task_type is None:
        if goal is None:
            raise ValueError("provide a goal string or --task-type")
        task_type = _match_task_type(goal, workflows)
        if task_type is None:
            raise ValueError(f"no canonical workflow matches goal: {goal!r}")

    wf = workflows.get(task_type)
    if wf is None:
        raise ValueError(f"unknown task_type/workflow: {task_type!r}")

    selected = [f"{s['skill']}:{s['capability']}" for s in wf["steps"]]

    # Validate every selected capability resolves to a provider.
    for step in wf["steps"]:
        if step["capability"] not in index:
            raise ValueError(f"capability {step['capability']!r} has no provider in registry")
        if step["skill"] not in skills_by_name:
            raise ValueError(f"skill {step['skill']!r} not in registry")

    verifier = wf.get("verifier")
    if not verifier or verifier not in skills_by_name:
        raise ValueError(f"workflow {task_type}: verifier {verifier!r} missing or unknown")

    memory_sink, failure_sink = wf.get("memory_sink"), wf.get("failure_sink")
    if not memory_sink or not failure_sink:
        raise ValueError(f"workflow {task_type}: memory_sink/failure_sink must be set")

    # Rejected alternatives: sibling science skills NOT chosen for this route, with a reason.
    chosen = {s["skill"] for s in wf["steps"]}
    rejected: list[dict[str, str]] = []
    for skill in iter_skills(registry):
        cap = skill.get("capability") or {}
        provides = cap.get("provides", [])
        is_science = any(
            t.startswith(("hypothesis", "falsification", "proof", "evidence", "claim"))
            for t in provides
        )
        if is_science and skill["name"] not in chosen and skill["name"] != verifier:
            # Keep the same "skill:token" vocabulary as selected_capabilities so a downstream
            # consumer can cross-reference; `skill` is the bare name, `capability` the token.
            token = f"{skill['name']}:{provides[0]}" if provides else skill["name"]
            rejected.append(
                {
                    "skill": skill["name"],
                    "capability": token,
                    "reason": "provides an adjacent evidence capability but is not on the "
                    "canonical scientific-hypothesis critical path",
                }
            )

    fallbacks = {
        s["skill"]: (skills_by_name[s["skill"]].get("capability") or {}).get("fallback")
        for s in wf["steps"]
    }

    artifact = {
        "task_type": task_type,
        "workflow": wf["id"],
        "risk_tier": wf.get("risk_tier"),
        "selected_capabilities": selected,
        "rejected_alternatives": rejected,
        "required_verifier": verifier,
        "gates": wf.get("gates", []),
        "memory_sink": memory_sink,
        "failure_sink": failure_sink,
        "fallback": fallbacks,
        "termination_condition": wf.get("termination_condition", "").strip(),
        "safety_floor": _safety_floor(goal) if goal else [],
    }
    return artifact


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Resolve a task to a machine-readable route.")
    parser.add_argument("goal", nargs="?", help="free-text research goal")
    parser.add_argument("--task-type", help="explicit workflow id (skips keyword match)")
    parser.add_argument("--out", help="write the route artifact JSON to this path")
    args = parser.parse_args(argv)

    try:
        artifact = resolve(args.goal, args.task_type)
    except ValueError as e:
        print(f"resolve_route: {e}", file=sys.stderr)
        return 1

    text = json.dumps(artifact, indent=2, ensure_ascii=False)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
        print(f"wrote {args.out}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
