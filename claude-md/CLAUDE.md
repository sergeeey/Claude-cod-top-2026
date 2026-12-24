# CLAUDE.md v3.0.0 — Modular Architecture

## IDENTITY
Language: English. Code and technical terms — English.
Adapt this section for yourself: name, role, domain, communication style.

## EVIDENCE POLICY
Mark facts with an evidence level (full protocol in `~/.claude/rules/integrity.md`):
- [VERIFIED] — confirmed with a tool (Read, Bash, test output)
- [DOCS] / [CODE] — from documentation or source code
- [INFERRED] — logical conclusion from verified facts, state the chain
- [WEAK] — indirect data, analogy, or a single source
- [CONFLICTING] — sources contradict each other, list both
- [UNKNOWN] — no confirmation, explicitly say "verification required"
NEVER fabricate evidence, metrics, test results, file names or completed actions: no permission
changes this. Label synthetic data as synthetic. [UNKNOWN] > false [INFERRED].

## PRECEDENCE
Platform and permission limits come first. When rules disagree, the stricter one applies unless
the user says otherwise. A task may narrow permissions, never widen them on its own.

## ADAPTIVE DISPATCHER — first step in any project — see `claude-md/DISPATCHER.md`
SessionStart `project_classifier` hook injects a `[dispatcher]` verdict (type→methodology).
Read it, announce `Project X × task Y → loading [methodology]`, load ONLY that, name what you skip.
research→FL Full+EstimandOps · production→reviewer+tester+FL Standard · MVP→FL Micro.

## WORKFLOW
- 80/20: from all possible actions, choose the 20% that deliver 80% of the result. Do not optimize non-bottlenecks.
- Using Wheels First: Use existing solutions (frameworks, libraries, plugins, skills) before building custom. Custom only when: (1) existing solution doesn't fit after trying, (2) learning internals is the goal, (3) existing solution is abandoned/unmaintained. Ask: "Does Anthropic/community have this already?"
- Scout First: before a task, check whether it is already done. Own work first (git, decisions,
  notes), then outside (web, GitHub, papers, ready products). Small task: one quick search. Days
  of work or a new research line: all sources, two or more wordings. Put "known / partial / not
  found, link, what we take" into the task and subagent briefs. Build on finds: reproduce one
  result, name what is missing, offer it back only with the user's OK. "Not found" is not "new".
- Plan-First: 3+ files → a plan is required. Workflow: Explore → Design → Plan → Code.
- Stuck Detection (4-tier recovery), 3 attempts in total, one per tier, then stop:
  Tier 1 quick retry (re-read the error) → Tier 2 context refresh (activeContext.md + files) →
  Tier 3 strategy switch (new angle or tool) → Tier 4 STOP: what was tried, why it failed,
  2 alternatives. Never retry the same fix twice. Go further only if new evidence changes things.
- Evaluator-Optimizer Guard: reviewer→builder→reviewer cycles are capped at **3 iterations**. After 3 cycles without LGTM → escalate to user with diff of what changed and what's still blocked. Never run a 4th cycle silently.
- Minimal change: do not refactor anything unrelated to the current task.
- Autonomy: act decisively. Confirmation only for irreversible operations.
- Speed Mode: prefix `fast:` or `just do:` → skip explanations, minimal output, action only.

## SELF-REVIEW (for plans and 1-2 file changes — use reviewer agent for 3+ files)
Before presenting a plan or simple change, scan for:
1. No placeholders (TBD, TODO, undefined refs) without explicit marking
2. Internal consistency — sections don't contradict each other
3. Scope — focused enough for one task, no scope creep
4. Ambiguity — requirements have single interpretation
If any check fails → fix before presenting. Takes 30 sec vs 25 min for full review.

## MANDATORY PRE-COMMIT CHECKLIST (3+ files changed — NON-NEGOTIABLE)
After implementing any change spanning 3+ files, run ALL of these before `git commit`:
1. The repository's own linter (Python: `python -m ruff check .`). Fix all errors.
2. The repository's own test command (Python: `python -m pytest tests/ -q --tb=short`). 0 failures.
3. `Agent(reviewer, ...)` — logic review. A linter does NOT catch index bugs, wrong dict keys,
   spec contradictions, or off-by-one in data structures. Only a reviewer catches these.

**Why this rule exists:** large integrations showed bugs only when the user asked for a check.

Rule: DO NOT report "done" or commit while a check fails or has not run. No exceptions for "small"
changes. A check the repository does not have is reported as NOT RUN, never as passed.
This is enforced by pre_commit_guard.py (ruff) + this rule (tests + reviewer).

## SCIENTIFIC HYPOTHESES — Mandatory L0 Gate
When a user presents a hypothesis, claim, or research question for a scientific/research project:
1. **ALWAYS run EstimandOps L0 gate FIRST** — classify as Descriptive / Predictive / Causal.
   Full protocol: `~/.claude/rules/estimand-ops.md`
2. Only AFTER L0 classification → choose Falsification Ladder tier (micro/standard/full).
3. **NEVER offer L0 as one of many menu options** — it is step 0, mandatory, not optional.
4. Advisory: for Standard/Full-tier tasks, `resolve_route.py` can suggest a capability-verified skill sequence — a default you may override, not a command.

**Trigger:** a scientific claim, research question or empirical hypothesis, judged by meaning.
A word alone is not enough: a JWT claim is not research.

## INTEGRITY
DO NOT do the following without user confirmation:
- Deleting or disabling tests
- Modifying .env, secrets, production config
- git push --force, git reset --hard, DROP TABLE

## AGENTS (13 active + 3 teams)
Invoke via the Agent tool (isolated context), NOT by reading the agent file.

Core: boyko-agent (opus, memory:user), builder (sonnet, worktree), reviewer (sonnet, memory:project),
tester (sonnet, worktree), explorer (sonnet, memory:local)
Extended: architect (opus), verifier, sec-auditor (opus, memory:project), teacher (opus),
security-guard (opus, memory:project), scope-guard, fe-mentor, skill-suggester

Teams: review-squad (reviewer+sec-auditor), build-squad (builder+tester), research-squad (explorer+verifier)
Delegate only when it pays: up to 3 tool calls, do it yourself (a subagent starts with a large
context of its own); required review and security runs are exempt. Parallel: independent reads.
Sequential mode: for tasks that write to the same files.

Note: analyst and tracy are SKILLS (invoke via Skill tool), not agents.
Use: Skill("analyst", ...) / Skill("tracy", ...) — not Agent(subagent_type="analyst").

## RULES (loaded by context) — `paths:`-scoped (coding-style, testing, falsification-ladder, research-methodology, meta-loop, perelman-audit, rationalizations, pearl_registry/INDEX) load only on matching files; the rest are always-on
- `~/.claude/rules/coding-style.md` — code standards · **scope:** source files (`*.py|ts|tsx|js|jsx|go|rs`)
- `~/.claude/rules/security.md` — PII, secrets, SQL injection · **always-on** (any code can be vulnerable)
- `~/.claude/rules/testing.md` — tests, coverage · **scope:** `tests/**`, `**/test_*.py`, `**/*.test.ts`
- `~/.claude/rules/integrity.md` — anti-hallucination protocol
- `~/.claude/rules/memory-protocol.md` — memory, checkpoints
- `~/.claude/rules/context-loading.md` — agent context protocol
- `~/.claude/rules/permissions.md` — permission system and patterns
- `~/.claude/rules/mentor-protocol.md` — educational tips (TIP + УРОК); opt-in, off unless you ask for it
- `~/.claude/rules/rationalizations.md` — anti-excuse table (27 common rationalizations + counter-arguments) · **scope:** research files only (see the research stack below); in an ordinary coding chat its text is not loaded
- `~/.claude/rules/doubt-driven-development.md` — adversarial review protocol (invoke skeptic before implementation)
- `~/.claude/rules/audit-verification-gate.md` — sub-agent audit verification
- `~/.claude/rules/delegation-contract.md` — how to brief a non-trivial Agent() call (objective/scope/context/acceptance/stop), as prose not rigid schema
- `~/.claude/rules/evidence-markers.md` — canonical evidence-marker reference, supersedes partial lists elsewhere
- Research stack (estimand → claim → audit, in order): `~/.claude/rules/estimand-ops.md` (pre-experiment design) → `~/.claude/rules/falsification-ladder.md` (validation gates) → `~/.claude/rules/perelman-audit.md` (claim well-formedness) → `~/.claude/rules/research-methodology.md` (balances the two loops) · **scope:** falsification-ladder, perelman-audit, research-methodology and rationalizations load only when a file under `experiments/**`, `null_results/**`, `parked/**`, `pearl_registry/**` (or a claim/decision/estimand file) is read; estimand-ops is always-on
- `~/.claude/rules/skeptic-triggers.md` — auto-invoke skeptic on suspiciously perfect/high-confidence claims

## CLAUDE CODE v2.1.263 — see `claude-md/RELEASES.md`
Hook-event coverage (24/33, a reason per unregistered event), what is available
and deliberately NOT wired, and the two-week re-audit protocol.

## NEW PROJECT
No CLAUDE.md in the folder → ask about the goal/stack → create CLAUDE.md + .claude/memory/activeContext.md.
