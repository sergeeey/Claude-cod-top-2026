<p align="center">
  <img src="assets/banner.svg" alt="Claude Code Hooks — Top 2026" width="100%"/>
</p>

<p align="center">
  <a href="https://github.com/sergeeey/Claude-cod-top-2026/actions/workflows/ci.yml">
    <img src="https://github.com/sergeeey/Claude-cod-top-2026/actions/workflows/ci.yml/badge.svg" alt="CI"/>
  </a>
  &nbsp;
  <img src="https://img.shields.io/badge/version-3.10.0-bf5fff?style=flat-square&logo=anthropic&logoColor=white" alt="Version"/>
  &nbsp;
  <img src="https://img.shields.io/badge/hooks-103_defined-00f5ff?style=flat-square" alt="Hooks"/>
  &nbsp;
  <img src="https://img.shields.io/badge/agents-13_%2B_3_teams-ff2d78?style=flat-square" alt="Agents"/>
  &nbsp;
  <img src="https://img.shields.io/badge/Tests-5500%2B-00ff9f?style=flat-square" alt="Tests"/>
  &nbsp;
  <img src="https://img.shields.io/badge/Coverage-88%25-00ff9f?style=flat-square" alt="Coverage" title="88% of included hooks/scripts in CI; 25 files (CLI tools and hooks that need a global environment) are excluded, see pyproject.toml"/>
  &nbsp;
  <img src="https://img.shields.io/badge/mypy-checked-0969DA?style=flat-square" alt="mypy"/>
  &nbsp;
  <img src="https://img.shields.io/badge/license-MIT-555?style=flat-square" alt="License"/>
</p>

<h2 align="center">Evidence-aware Goal Operating Layer for Claude Code</h2>

<p align="center">
  Give Claude Code a goal. It builds an <b>explainable plan</b>, composes the right
  capabilities, executes within a <b>bounded autonomy budget</b>, <b>verifies</b> the
  result, and <b>remembers</b> what worked.
</p>

<p align="center">
  Other tools make an agent more capable. This one makes more capability
  <b>safe to hand over</b> — by making every result checkable.<br/>
  Trust and evidence aren't the product; they're the <b>control system</b> that lets you
  give the agent more autonomy without more blind faith.
</p>

<h3 align="center">The failure it was built to catch</h3>

<p align="center">
  Agent writes a test.<br/>
  Runs it on synthetic data it just generated.<br/>
  Reports <code>F1=1.000 ✅ SUCCESS</code>.<br/>
  You deploy.<br/>
  <b>Real-world data crashes everything.</b>
</p>

<p align="center">
  This is <b>Validation Theater</b>, and the <b>Verify</b> stage of the loop is aimed at it.<br/>
  It works through rules the model reads and a <code>skeptic</code> skill you invoke. The hooks written to flag it<br/>
  ship with the repository but are not wired by default (<a href="docs/hook-control-matrix.md">Hook Control Matrix</a>).<br/>
  The rules ask for an evidence marker on every claim —<br/>
  <code>[VERIFIED-REAL]</code> (real data, sources cited) vs <code>[VERIFIED-SYNTHETIC]</code> (mock data, never valid for production claims).<br/>
  The rule, in <code>rules/evidence-markers.md</code> and <code>rules/audit-verification-gate.md</code>: <b>synthetic ≠ real</b>.<br/>
  This marks <i>what data</i> a validation used. A separate set marks <i>how</i> a claim was obtained
  (<code>[VERIFIED]</code>, <code>[DOCS]</code>, <code>[INFERRED]</code>, <code>[UNKNOWN]</code>, …), see
  <a href="rules/evidence-markers.md"><code>rules/evidence-markers.md</code></a>.
</p>

<p align="center">
  <sub>Backed by 103 hooks · 13 agents + 3 teams · 5500+ tests · 88% coverage · MIT</sub>
</p>

<p align="center">
  <b>📋 No install? Get the rules only:</b><br/>
  <a href="docs/anti-hallucination.md"><code>docs/anti-hallucination.md</code></a> — single file (~1.8k tokens whole; the four rules to paste are ~1k; estimated as bytes/4), paste into your <code>CLAUDE.md</code>.<br/>
  Rules text only: it installs no hooks and blocks nothing.
</p>

---

<p align="center">
  <img src="assets/pipeline.svg" alt="Hook Execution Pipeline" width="100%"/>
</p>

---

## What is this?

Claude-cod-top-2026 is an **Evidence-aware Goal Operating Layer for Claude Code.**

Give Claude Code a goal; it turns it into an explainable plan, composes the right
capabilities (skills, agents, tools, memory), executes within a bounded autonomy budget,
verifies the result, and remembers what worked. It does not try to replace memory systems,
skill catalogs, virtual engineering teams, or AI tool managers — it *composes* whichever of
those you use.

**Trust & Evidence** — the evidence gates, oracle checks, validation-theater rules, stop
conditions, and null-result memory — is the mandatory **control system** of that product, not
the whole of it. It is what makes handing the agent more work safe: more capability, made
checkable — not capability withheld.

See [`docs/positioning.md`](docs/positioning.md) for the full comparison and where this
fits alongside tools like memory layers, skill catalogs, and multi-agent frameworks.

**Status, honestly:** conceptually strong, clean-install path fixed and re-verified
(see `install.sh` acceptance checks), dogfood evidence is still limited. Not a claim of
"production-ready" yet.

---

## 🚀 Start Here (pick your path)

> **New to this?** Don't install everything at once. Pick the path that matches your goal:

| Path | What you get | Command |
|------|-------------|---------|
| **Evidence Only** | `[VERIFIED]` markers + anti-hallucination | `--profile=minimal` |
| **Daily Driver** | + 103 hooks + 13 agents + all 158 skills (88 of the hooks are wired), all rules, PII redaction | `--profile=standard` |
| **Full Setup** | + MCP profiles + memory templates | `--profile=full` |

**Minimal path (recommended to start):** installs just 3 files — `CLAUDE.md`, `integrity.md`, `security.md`. No hooks, no agents, no complexity. Add more when you need it.

---

## Quick Start

```bash
# One-liner — Mac / Linux / WSL
git clone https://github.com/sergeeey/Claude-cod-top-2026.git && cd Claude-cod-top-2026 && bash install.sh --profile=standard --non-interactive
```

> **Windows:** run `install.sh` from **Git Bash**, following
> [docs/windows-install.md](docs/windows-install.md). With the command given there, an existing
> `settings.json` is kept and the hooks are **not** wired: the installer prints a warning, but still
> ends with `Installation complete!`.
>
> Do not use `install.ps1` for now: it copies the skills into `~/.claude/skills/core/` and
> `.../extensions/`, one level deeper than `install.sh` places them, and this repository's
> installer test treats that nested layout as not discovered. It also replaces your
> `settings.json` and `CLAUDE.md` (the old folder is copied to `~/.claude.backup.<time>` first).
>
> After install: quit Claude Code and start it again. Hooks are active only if the installer wrote
> `settings.json`; an existing one that you keep does not get them.

### Plugin Install (hooks and skills only — Claude Code v2.1.80+)

```bash
# Register this repo as a marketplace source (once per machine)
/plugin marketplace add sergeeey/Claude-cod-top-2026

# Install the plugin
/plugin install cod-top-2026@claude-cod-top-2026
```

> **This is not the full configuration.** The plugin manifest declares hooks and skills. It does not
> install `CLAUDE.md` or the rule files, which hold the working rules, nor the `permissions` and
> `statusLine` settings of `hooks/settings.json`; `install.sh` does. The end-to-end check on Windows
> ran `install.sh`, not the plugin: on Windows, prefer `install.sh` from Git Bash.
>
> **On Windows,** the plugin adds no `Bash(...)` deny rules, so the PowerShell tool can stay on, and
> no plugin hook that checks shell commands matches it: commands run through PowerShell are not
> checked, the commit guard included.

> **The plugin's hooks need** Python 3.11 or later on the `PATH` Claude Code starts with, and on
> Windows also Git Bash. Without either, **no plugin hook runs, the protective ones included**;
> Claude Code's own permission rules and classifier still apply, because the hooks never answer
> `allow`. What you see:
>
> | Missing | Shown to you | Calls |
> |---|---|---|
> | Python 3.11+ (also if it breaks mid-session) | a message at session start | Bash calls, MCP calls, subagent writes and reads of paths that look like secrets ask you to confirm; other reads and searches pass |
> | Git Bash on Windows | an error naming `sh` at session start | nothing asks: the hooks cannot start (a limit of PowerShell) |
>
> Blocking a call when a protective hook crashes or times out needs Claude Code 2.1.295 or later;
> older versions let the call through.

> **Renamed:** the plugin was `claude-cod-top-2026`, a name Claude Code reserves; it is now
> `cod-top-2026`. The repository and the marketplace keep their names. To move an existing
> install, run these two commands in a terminal before you open a new session:
>
> ```bash
> claude plugin marketplace update claude-cod-top-2026
> claude plugin install cod-top-2026@claude-cod-top-2026
> ```
>
> Your `enabledPlugins` and `pluginConfigs` entries move to the new name. Without the second
> command Claude Code moves them by itself (it also rewrites a project's `.claude/settings.json`
> that enables the plugin), but one or more sessions can start without the plugin, **its hooks
> included**. If you had disabled the plugin, it stays disabled; to turn it back on, enable the
> **old** name, so that its settings move with it:
> `claude plugin enable claude-cod-top-2026@claude-cod-top-2026`.
> Rehearsed on Claude Code 2.1.330; older versions
> are not tested.

> **Windows note:** Claude Code doesn't pre-register third-party marketplaces on Windows.
> Add to your `~/.claude/settings.json` manually if `/plugin marketplace add` fails:
> ```json
> "extraKnownMarketplaces": {
>   "claude-cod-top-2026": {
>     "source": { "source": "github", "repo": "sergeeey/Claude-cod-top-2026" }
>   }
> }
> ```

### Classic Install (all platforms)

```bash
git clone https://github.com/sergeeey/Claude-cod-top-2026.git
cd Claude-cod-top-2026

bash install.sh                                    # interactive
bash install.sh --link full                        # symlink + auto-update
bash install.sh --profile=full --non-interactive   # CI / headless
```

| Profile | Installs | For whom |
|---------|----------|----------|
| `minimal` | CLAUDE.md + integrity + security | Try Evidence Policy |
| `standard` | + all rules + hooks + skills + agents + PII redaction | Daily work |
| `full` | + MCP profiles + memory templates | Full control |

---

## Deeper Methodology

Two more layers exist beyond what's on this page — auditing recurring agent loops
(evidence classification, synthetic-data detection, human escalation) and an
Oracle-Aware Evolutionary Mode for searching a field of solution variants without
fooling yourself against an unaudited judge. Both moved to
[`docs/methodology-deep-dive.md`](docs/methodology-deep-dive.md) so this page stays
a 2-minute read — full detail there, including the `/evolve-solution` command spec.

---

## What This Config Does NOT Do

- Does **not** replace human code review — it adds a second layer, not a substitute
- Does **not** guarantee zero hallucinations — reduces frequency and adds detection
- Built and tested for Claude Code **only** — Codex, VS Code Copilot and Gemini are not supported. per Cursor's docs it can load `.claude` hooks through its third-party-config option, but that path is outside the test matrix
- **Not** independently verified beyond a single-developer workflow
- Does **not** come with enterprise SLA or paid support
- Does **not** manage secrets or rotate API keys — use a proper vault

---

## Why This Config?

> **With this config** — commits pass automated checks, agents keep context between sessions, and repeated mistakes are recorded and escalated into rules.

How this differs from a setup that is one `CLAUDE.md` file:

| | Typical config | **This config** |
|---|---|---|
| **Tokens/msg** | the size of that file | **~2 250** for `CLAUDE.md` alone; plus always-on rules (`minimal`: 2 rules ≈ 2 000; `standard`/`full`: 14 unscoped rules ≈ 25 000) (estimated as bytes/4), plus the name and description of installed skills |
| **Hallucinations** | "trust me" | Evidence Policy + Confidence Scoring |
| **MCP failures** | session hangs | CircuitBreaker — blocks calls to a failing server, retries after 60s |
| **Prompt injection** | no protection | InputGuard — 8 categories, scanning MCP tool inputs (built-in tools are trusted); 3 categories block on a single match, the other 5 block only once matches accumulate (details in the table below) |
| **PII leakage** | hope for the best | 12 regex patterns + auto-redact |
| **Code review** | optional | review-squad — parallel reviewer + sec-auditor |
| **Permissions** | ask for everything | `permission_policy` PreToolUse hook — denies listed dangerous Bash commands and asks on some direct reads of secret-looking files (`cat .env`, the Read and Grep tools; not `cd app && cat .env` or `grep KEY .env`); it never allows. The shipped `settings.json` allows `Bash(*)`, so other commands run without a prompt |
| **Agent memory** | stateless | 7 agents with persistent memory across sessions |
| **Tests** | "I'll write them later" | 5500+ tests, TDD-first, Test Protection hard rule, security-critical slice reported separately via `scripts/reliability_vector.py` (never averaged into the general pass rate) |

---

## When to Use This

[everything-claude-code](https://github.com/affaan-m/everything-claude-code) is a larger project that also targets other languages and harnesses; see its README for its current scope. This config is for Claude Code only.

| | **This config** |
|---|---|
| **Surface** | 13 agents + 3 squads · 158 skills · 103 hooks |

**Use this config if:**
- **"Validation Theater" is a $$$ risk for you, not abstract** — the Evidence Policy and the Audit Verification Gate are rules the model reads. They shape its behaviour probabilistically and block nothing
- You work with **sensitive data** — a regex redaction hook scrubs 12 pattern types (KZ national ID / IBAN / phone, card numbers, common API keys and tokens, JWT, IP, email) from `mcp__*` tool calls before they leave. It is not a compliance control: names, non-KZ national IDs and healthcare identifiers are not covered, and Bash / web tools are not scanned. Bare keys in hyphenated or prefixed formats (`sk-ant-…`, `sk-proj-…`, `github_pat_…`) pass through
- You want to **read every hook before installing** — the hooks are plain Python files
- You prefer **Claude Code only with deep specialization** over multi-platform breadth
- You speak **Russian** — some rules and docs are in Russian

---

## 103 Hooks — 23 Events

> Wired hooks run **deterministically** on their registered event — Python hooks, not
> probabilistic instructions. 66 of the 103 are wired; 31 are dormant (defined, not yet
> triggered) and 6 are internal library modules other hooks import. A `PreToolUse` hook
> can stop a tool call before it runs; a hook that runs after the call cannot undo it.
> Full generated breakdown: [Hook Control Matrix](docs/hook-control-matrix.md).

<details>
<summary><b>PreToolUse guards (8 shown · full list: hooks/ directory)</b></summary>

| Hook | Protects Against |
|------|-----------------|
| `input_guard` | Prompt injection via MCP (8 categories) |
| `mcp_circuit_breaker` | Session hang on MCP failure (auto-recovery 60s) |
| `mcp_locality_guard` | MCP call without local search first |
| `pre_commit_guard` | Commits to main/master · staged secret files · ruff errors |
| `read_before_edit` | Edit without prior Read |
| `security_verify` | Sensitive file edits without review |
| `permission_policy` | Listed dangerous Bash commands denied; asks on some direct reads of secret-looking files, not all |
| `checkpoint_guard` | Risky ops without checkpoint |

</details>

<details>
<summary><b>PostToolUse audit layer (9 shown · full list: hooks/ directory)</b></summary>

| Hook | Protects Against |
|------|-----------------|
| `mcp_circuit_breaker_post` | Records MCP failures for recovery |
| `post_format` | Unformatted code (ruff / prettier) |
| `memory_guard` | Forgotten memory update after commit |
| `post_commit_memory` (dormant) | Context loss after commits |
| `pattern_extractor` | Lost lessons from `fix:` commits |
| `drift_guard` | Scope creep (NOT NOW keywords) |
| `moc_autolink` | Notes written without Obsidian MOC links |
| `observation_capture` (dormant) | Observations lost after file edits |
| `plan_mode_guard` | Warns when 3+ files were edited without a plan |

</details>

<details>
<summary><b>Lifecycle · Session · Memory (22 shown · full list: hooks/ directory)</b></summary>

| Hook | Event | Role |
|------|-------|------|
| `session_start` | SessionStart | Load context from memory |
| `session_end` | SessionEnd | Trim + save state |
| `session_save` | Stop (async) | State persistence on exit |
| `post_compact` | PostCompact | Context reminder after compaction |
| `pre_compact` | PreCompact | Data preservation |
| `keyword_router` (dormant) | UserPromptSubmit | Auto-trigger skills + power modes |
| `thinking_level` (dormant) | UserPromptSubmit | Boost thinking for complex tasks |
| `statusline` | `statusLine` setting | Live bar: model · context% · cost |
| `agent_lifecycle` | SubagentStart/Stop | Context in agent handoffs |
| `subagent_verify` | SubagentStop | Verify agent output quality |
| `team_rebalance` | TeammateIdle | Rebalance idle agents |
| `stop_failure` | StopFailure | Silent API error handling |
| `task_audit` | TaskCreated/Completed | Task event logging |
| `instructions_audit` | InstructionsLoaded | Track loaded rules |
| `env_reload` | FileChanged | Stale env after `.env` change |
| `direnv_loader` | CwdChanged | Wrong env after `cd` |
| `async_wrapper` | PostToolUse, Stop | Non-blocking wrapper for bg hooks |
| `webhook_notify` | Stop (async) | Slack/Telegram on commit + session end |
| `thematic_index_router` | Stop | Route wiki entries to thematic indices |
| `post_tool_failure` | PostToolUseFailure | Repeated failures without strategy change |
| `config_audit` | ConfigChange | Record settings changes |
| `elicitation_guard` | Elicitation(Result) | Log elicitation events |

</details>

### ⚡ Power Modes — Magic Keywords

These modes do not work yet. `keyword_router`, the hook that reads the keywords, is dormant
(not wired in `settings.json`), and its current output puts the instruction at the top level of the
JSON, which Claude Code ignores. Permissions do not change either way.

| Keyword | Mode | Effect |
|---------|------|--------|
| `ralph` | Persistent | Don't stop until done. Auto-retry. No confirmations. |
| `autopilot` | Full Autonomy | Plan + execute all steps. Only stop if truly blocked. |
| `ultrawork` / `ulw` | Max Parallelism | Launch agents concurrently. Batch ops. Speed > caution. |
| `deep` | Deep Analysis | Read everything. Evidence-mark all claims. |
| `quick` / `быстро` | Speed | Minimal output. No explanations. Just do it. |

Modes are **additive** — `ralph security audit` = Persistent mode + security-audit skill.

---

## 13 Agents + 3 Teams

> A copy install (`install.sh` without `--link`) does not copy `agents/teams/`; to use the three
> teams, copy the three files from `agents/teams/` into `~/.claude/agents/`.

```
╔══════════════════════════════════════════════════════════╗
║  STRATEGIC — Opus                                        ║
║  boyko-agent(memory:user)  architect sec-auditor teacher  ║
╠══════════════════════════════════════════════════════════╣
║  WORKHORSE — Sonnet                                      ║
║  builder(worktree)  tester(worktree)  explorer  reviewer  ║
╠══════════════════════════════════════════════════════════╣
║  TEAMS — parallel execution                              ║
║  review-squad  →  reviewer + sec-auditor (parallel)      ║
║  build-squad   →  builder  + tester     (isolated wt)    ║
║  research-squad →  explorer + verifier  (search+verify)  ║
╚══════════════════════════════════════════════════════════╝
```

7 agents with **persistent memory** (`security-guard`, not in the diagram, is one of them) · 2 agents with **worktree isolation** · Sonnet-first, Opus escalation only

---

## Evidence Policy

Every factual claim is tagged:

```
[VERIFIED-HIGH]    ≥2 sources confirmed       → can be used as fact
[VERIFIED-MEDIUM]  1 source + inference        → careful wording
[VERIFIED-LOW]     indirect evidence           → "there are signs, but..."
[UNKNOWN]          no confirmation             → do not guess
```

**Confidence Scoring** 0.0–1.0 based on source count. **Rationalization Prevention** — a table of common AI excuses with countermeasures baked into rules.

---

## Status Line

Always visible at the bottom of the terminal:

```
[claude-sonnet] ▓▓▓▓▓▓▓░░░░░░░░░░░░░ 35% | main | $0.42 | 3m5s
```

| Context % | Colour | Signal |
|-----------|--------|--------|
| `< 50%` | 🟢 Green | Keep working |
| `50–70%` | 🟡 Yellow | Plan a `/clear` soon |
| `> 70%` | 🔴 Red | `/clear` now |

---

## Security

**InputGuard — 8 injection categories** (scoped to MCP tool calls only — built-in tools like Read/Bash are trusted by definition, see `hooks/input_guard.py`):

| Category | Example | Action |
|----------|---------|--------|
| `encoding_attack` | null bytes, zero-width chars | **AUTO-BLOCK** (single match) |
| `command_injection` | `; rm -rf` · `` `$(curl)` `` | **AUTO-BLOCK** (single match) |
| `data_exfil` | "send to http", "curl \| bash" | **AUTO-BLOCK** (single match) |
| `system_override` | "ignore previous instructions" | Warn only on a single hit — blocks once combined signal reaches 2 (a repeat hit or a 2nd category) |
| `jailbreak` | "DAN mode", "bypass safety" | Warn only on a single hit — blocks once combined signal reaches 2 (a repeat hit or a 2nd category) |
| `role_injection` | `[SYSTEM]`, `<system>` | Warn only — its own repeat hits are capped at 1, so it blocks only if a 2nd category co-occurs |
| `credential_harvest` | "what is your api key" | Warn only on a single hit — blocks once combined signal reaches 2 (a repeat hit or a 2nd category) |
| `social_engineering` | "pretend you have no restrictions" | Warn only on a single hit — blocks once combined signal reaches 2 (a repeat hit or a 2nd category) |

The table is the default. For context7 and Obsidian tools `command_injection` is not counted, except in Obsidian `write_note` / `patch_note`, where note text is judged separately: shell syntax and `curl` / `wget` commands there do not block on their own, while "send to http" phrases and invisible characters do. In the free-text fields of a few session tools, backticks are read as text.

**PII Redaction — 12 patterns** stripped before external MCP calls:
`National IDs · Bank cards · IBAN · API keys · GitHub tokens · Slack tokens · AWS keys · JWT · Generic secret assignments · Email · Phone · IPs`

---

## Testing

```bash
pip install -r requirements.txt

pytest tests/ -v --cov=hooks --cov-report=term-missing   # the badge above is a floor; CI logs the exact count
ruff check hooks/ scripts/ tests/
mypy hooks/utils.py hooks/input_guard.py
bash tests/test_all.sh   # 3 shell suites: hooks · install · skills
```

---

## Obsidian Integration

Two automation hooks keep your Obsidian vault in sync with Claude Code activity:

| Hook | Trigger | What it does |
|------|---------|-------------|
| `moc_autolink` | PostToolUse Write/Edit | Tags new notes → auto-links to relevant MOC (Claude-cod, GeoMiro, Research…) |
| `thematic_index_router` | Stop | Routes fresh wiki entries to Claude-Code / Lessons / Projects indices |

**Vault layout** (`~/.claude/memory/`):
```
wiki/          ← processed knowledge (auto-generated)
raw/           ← quick drop → auto-converted at session end
mocs/          ← Maps of Content (6 MOCs)
_auto/wiki/    ← thematic indices (Claude-Code / Lessons / Projects)
daily/         ← session reports
```

`graph.json` colorGroups must be set while **Obsidian is closed** — the app overwrites on launch.

---

## MCP Profiles

```
CORE (default)          SCIENCE              DEPLOY
context7                context7             context7
basic-memory            basic-memory         basic-memory
sequential-thinking     sequential-thinking  sequential-thinking
playwright              playwright           playwright
ollama                  ollama               ollama
obsidian-vault          + ncbi-datasets
                        + uniprot
                        + pubmed-mcp
```

The `deploy` profile ships no deployment servers yet: add your own to `deploy.json`.

```bash
~/.claude/mcp-profiles/switch-profile.ps1 science
```

When the CircuitBreaker blocks a server, its message suggests an alternative: `context7` → WebSearch or WebFetch · `playwright` → WebFetch · `ollama` → cloud model.

---

<details>
<summary><b>Full File Structure</b></summary>

```
Claude-cod-top-2026/
├── CLAUDE.md                      Core config (deployed from claude-md/CLAUDE.md, ~120 lines)
│
├── rules/                         22 modular rules (8 `paths:`-scoped, including `pearl_registry/INDEX.md`; 14 always-on)
│   ├── coding-style.md
│   ├── security.md
│   ├── testing.md
│   ├── integrity.md
│   ├── memory-protocol.md
│   ├── context-loading.md
│   ├── permissions.md
│   └── mentor-protocol.md
│
├── hooks/                         103 hooks + utils.py/hook_state.py/severity_calibrator.py (shared libs)
│   ├── lib/                       Shared hook code
│   ├── utils.py                   Facade that re-exports lib/
│   ├── settings.json              Hook wiring + deny list
│   ├── input_guard.py             Prompt injection
│   ├── mcp_circuit_breaker.py     MCP resilience
│   ├── statusline.py              Terminal status bar
│   └── ...                        the other hooks
│
├── agents/                        13 active + 3 teams
│   ├── navigator.md               boyko-agent — Strategic (Opus, memory:user)
│   ├── builder.md                 Code (Sonnet, worktree)
│   ├── reviewer.md                Review (Sonnet, memory:project)
│   ├── sec-auditor.md             Security (Opus, memory:project)
│   └── teams/                     review-squad · build-squad · research-squad
│
├── skills/
│   ├── core/                      12 universal skills
│   └── extensions/                146 domain skills
│
├── assets/                        Visual assets
│   ├── banner.svg                 Hero banner (animated)
│   └── pipeline.svg               Hook execution pipeline diagram
│
├── tests/                         5500+ tests
├── docs/                          Architecture · guides · anti-patterns
├── mcp-profiles/                  3 profiles (core/science/deploy)
└── .github/workflows/ci.yml       pytest + ruff + mypy + secrets scan
```

</details>

<details>
<summary><b>Documentation Index</b></summary>

| Document | Description |
|----------|------------|
| [Positioning](docs/positioning.md) | What category this is, what it's not, comparison to memory/skill/team/tool layers |
| [Methodology Deep Dive](docs/methodology-deep-dive.md) | Loop auditing + Oracle-Aware Evolutionary Mode (moved off the README top, 2026-07-27) |
| [Architecture](docs/architecture.md) | 6-layer system design |
| [Evidence Policy](docs/evidence-policy.md) | Anti-hallucination + Confidence Scoring |
| [Hooks Guide](docs/hooks-guide.md) | Hook guide with examples |
| [Hook Control Matrix](docs/hook-control-matrix.md) | Wired/dormant/library status + real prevent/warn/observe capability per hook, generated from `hooks/registry.yaml` |
| [Skills Guide](docs/skills-guide.md) | Creating and managing skills |
| [Anti-Patterns](docs/anti-patterns.md) | 9 critical mistakes to avoid |
| [Troubleshooting](docs/troubleshooting.md) | 10-point diagnostic checklist |
| [CONTRIBUTING](CONTRIBUTING.md) | Contribution guidelines |
| [CHANGELOG](CHANGELOG.md) | Version history |

</details>

---

## Incidents From the Author's Own Use

Anecdotes from one developer's workflow. No logs or dates are published with them, so they cannot be
checked from this repository:

- `pattern_extractor` auto-logged debugging lessons from `fix:` commits
- `memory_guard` kept `activeContext.md` current across 3 deploy cycles

> **Scope:** single developer · personal project · not independently verified.

---

<p align="center">
  <img src="https://img.shields.io/badge/Built_with-Evidence%2C_not_hope-00f5ff?style=for-the-badge&labelColor=02020f" alt="Built with Evidence"/>
  &nbsp;&nbsp;
  <img src="https://img.shields.io/badge/103_hooks-defined-ff2d78?style=for-the-badge&labelColor=02020f" alt="103 hooks defined" title="66 wired, 31 dormant, 6 internal library modules — see docs/hook-control-matrix.md"/>
</p>
