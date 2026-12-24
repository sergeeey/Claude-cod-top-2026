# Demo: Validation Theater Detection

An agent reports a perfect score on synthetic data. `hooks/validation_theater_guard.py`, a
`PostToolUse` hook, prints a warning to stderr and exits 2. The command has already run, so this is a
strong signal and not a block. The hook is **not wired by default**: add it to your `settings.json`
to get the check in real sessions.

Expect false alarms if you do: it also flags some ordinary test output, for example
`Running suite with fake timers` followed by `all 12 tests passed`.

## The problem

```
Agent trains classifier on synthetic examples
→ Tests on the same synthetic examples
→ Reports F1=1.000 ✅ SUCCESS
→ User deploys
→ Real-world data crashes everything
```

This is **Validation Theater**: the test cannot fail by construction because the answer is embedded in
the test data.

## Run it

```bash
python examples/validation-theater-trap/run_trap.py
```

The script sends three Bash results to the real hook. What the hook prints for the first one is in
[`expected_hook_output.txt`](expected_hook_output.txt). The claim used as the story here is in
[`input.json`](input.json).

## Evidence marker reference

- `[VERIFIED-REAL]` — tested on real-world data, external sources cited
- `[VERIFIED-SYNTHETIC]` — tested on synthetic/mock data (valid for unit tests only)
- `[NEEDS-REAL-DATA]` — correct status when no real-world source exists

How the hook decides: [`examples/validation-theater-trap/README.md`](../../examples/validation-theater-trap/README.md).
Full protocol: [`rules/integrity.md`](../../rules/integrity.md) · [`rules/audit-verification-gate.md`](../../rules/audit-verification-gate.md)
