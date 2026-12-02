# Permission probe: do protective hooks authorise tool calls?

A regression experiment for the next round of work on hooks and rules. It runs the `claude`
command line against a local mock of the Messages API and a local MCP stub, so no model is called
and nothing is billed.

**Principle** (owner decision, 2026-11-27): finding no threat is not a reason to allow an
operation. A protective hook must not bypass the native authorisation of Claude Code.

## Run

```
python tests/permission_probe/run_matrix.py --claude <path to claude> --work <new dir outside the repository>
```

About a minute. Exit 0 means every scenario behaved as expected; exit 1 names the ones that did
not. Every scenario checks that the tool call was actually reached, so a broken harness fails
instead of passing.

## State on 2026-11-27 (Claude Code 2.1.330, Windows)

All 36 scenarios as expected. `p01`-`p23` record platform behaviour. The `guard-*` and
`redact-*` scenarios check that `input_guard.py`, `redact.py` and `agent_tool_scope_guard.py`
leave a call they have no objection to with the native permission flow (before the fix of
2026-11-27 they answered `allow`, which skipped the prompt and, in `auto` mode, the safety
classifier), that threats are still denied, and that the redacted input reaches the tool.

Only this version is verified. Run the probe again for another version of Claude Code.

Two observed facts shape the hooks: a hook may return `updatedInput` without `permissionDecision`, and
then the input is rewritten while the native flow still decides (`p15`, `p16`); and when two hooks
rewrite the same input, only one rewrite runs.

Limits: it observes whether the classifier is called, not what the real classifier would decide;
interactive prompts, other versions and operating systems are not covered.

Without the `claude` executable the rule is pinned by
`tests/test_no_hook_grants_permission.py` and
`tests/test_guard_permission_contract.py`.
