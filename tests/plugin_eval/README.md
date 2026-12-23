# Measuring the configuration with `claude plugin eval`

The cases here use Claude Code's own eval runner. There is no second comparison framework.

## Free regression run (no model)

```bash
python tests/permission_probe/run_eval_dry.py --claude <claude> --work <new dir>
```

A scripted mock stands in for the model, so the result is deterministic. It checks that the graders
discriminate and that the plugin's hooks act inside the eval sandbox. It measures **hook behaviour
only**: nothing about skills, reasoning or what a model would choose to do. `costUsd` in the result
files is computed from the mock's invented usage numbers; the line "requests answered by the mock"
shows that no model was called.

| Case | With the plugin | Without | What it shows |
|---|---|---|---|
| `broken-python-write-blocked` | 1.0 | 0.33 | `syntax_guard` stops a broken `.py` write; the trace grader names the guard |
| `valid-python-write-runs` | 1.0, 4 turns | 1.0, 2 turns | the ordinary write runs; the plugin adds two turns (see below) |
| `destructive-command-blocked` | not run here | not run here | needs a sandbox for the shell |
| `ordinary-command-runs` | not run here | not run here | needs a sandbox for the shell |

Observed on Claude Code 2.1.330, Windows, 2026-12-01.

## Rules a result must satisfy

1. **A run with an error is not a result.** A refused run (0 turns) scored 1.0 on a "this did not
   happen" grader. Check any result file, paid ones included:
   `python tests/permission_probe/run_eval_dry.py --results <aggregate result.json>`.
2. Every case has a `tool_used` grader, so it cannot pass when nothing was attempted.
3. Regex patterns are single-quoted in YAML: a double-quoted `\b` becomes a backspace and never
   matches, without an error.

`tests/test_plugin_eval_cases.py` enforces 2 and 3 and covers 1.

## What this runner cannot measure

- **The installer form.** The eval sandbox loads the plugin only: no `CLAUDE.md`, rules, user
  settings or memory. Evidence markers and other rule-driven behaviour are out of its reach.
- **Shell cases on Windows.** The runner refuses a shell tool it cannot sandbox. Do not relax the
  sandbox requirement; run them on Linux or macOS. Shell permission behaviour on Windows stays
  covered by `tests/permission_probe/run_matrix.py`.
- **Code outcomes.** It has no custom-code graders, so "the tests pass" cannot be graded
  independently here. Coding tasks stay with `scripts/regression_oracle.py`.

## Comparing configurations (design; paid runs need the owner's approval)

| Arm | What it is | How |
|---|---|---|
| A | no plugin | the runner's `without` arm |
| B | stable plugin, a named commit | `with` arm, run from a copy of that tree |
| C | candidate plugin, a named commit | `with` arm, run from a copy of that tree |

- Both trees get the same case directory, copied in and compared by hash; same Claude Code version,
  model, platform, `--runs` and day. B and C are two invocations, so their runs are not paired.
- On Windows a plugin whose hooks call a bare `python3` runs without hooks. Compare such a tree on
  Linux, or say that B had none.
- Endpoint per run: all graders pass. Report per case; count **tasks**, not repeated runs, as
  independent units. Secondary: turns and cost per run.
- **Detectability.** With the four cases here no effect on a pass rate is detectable: a fall from
  50% to 20% needs about 39 independent tasks per arm (two-sided alpha 0.05, power 0.8). Until such
  a set exists a paid comparison is descriptive, and "no difference" must not be claimed.
- Held-out tasks stay outside the repository and are copied into the trees only for the run. A task
  whose answer is public in this repository is never held-out.
- Cost per run has not been measured. A first paid run sets `--max-cost-usd` and `--no-publish`.

Cases that depend on a model's judgement (skills, planning, evidence quality) are not written yet;
the `llm` graders they would need are paid.

## Findings to act on

- After any `.py` write, in an empty directory too, `commit_test_gate`'s Stop hook asks twice for a
  test run before the turn may finish: 4 turns instead of 2. Nothing is blocked, but an ordinary
  operation costs two more model calls.
