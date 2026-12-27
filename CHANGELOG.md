# Changelog

All notable changes to this project will be documented in this file.
Format based on [Keep a Changelog](https://keepachangelog.com/).

## [Unreleased]

### Session start context fits the hook output limit
- Claude Code replaces a hook output over 10,000 characters with a 2,000-character preview, so the
  session could start without the project state. `session_start` is now kept under that limit in
  normal use (the total is not hard-capped): the learning-tip box is off unless
  `CLAUDE_LEARNING_TIPS=1`, the `decisions.md` tail is 1,200 characters, a leading HTML comment in
  `activeContext.md` is skipped and lessons print after project memory.

### Validation theater guard
- `validation_theater_guard` now reads Bash `stdout` and `stderr`. It read `output` first, so it
  stayed silent on real Bash results. Its message no longer offers a `[PILOT-ONLY]` bypass that
  did not exist. The hook is still not wired by default.

### Eight agents, and hook gaps found by an audit
- Removed the `explorer`, `teacher`, `scope-guard`, `security-guard` and `skill-suggester` agents and
  the three squad files. An upgraded install keeps its copies; the installers name them.
- Verdicts and subagent reports are read from `SubagentHandback` when the last message is empty.
- The commit guard denies, instead of crashing or passing silently, when the `cd` target is not a
  directory.
- The permission policy now also runs for the PowerShell and Monitor tools: the Bash hard denies, a
  deny for a recursive forced delete and the ask before reading a secret file. It reads command
  text, so it is not a sandbox.

### Windows install instructions
- New `docs/windows-install.md`: the one tested path (`install.sh` from Git Bash), first use,
  permissions, limits and rollback. The README now sends Windows users there instead of
  `install.ps1`, which nests the skills and replaces existing settings.
- The README no longer calls the plugin install recommended: it installs hooks and skills only, and
  on Windows its hooks do not check the PowerShell tool.

### Memory hooks no longer download an embedding model unasked
- With `chromadb` and `sentence-transformers` already installed, the wiki search in the memory
  hooks downloaded `all-MiniLM-L6-v2` (about 90 MB) from Hugging Face on first use. The model is now
  loaded only if it is already in the local Hugging Face cache (`SENTENCE_TRANSFORMERS_HOME` is
  honoured); otherwise the search uses TF-IDF, as it does without those packages. To use the model,
  load it once yourself, which downloads it:
  `python -c "from sentence_transformers import SentenceTransformer as S; S('all-MiniLM-L6-v2')"`.
  A copy cached only by `sentence-transformers` older than 2.3 (under `~/.cache/torch`) is not found,
  so using the model needs 2.3 or later.

### Installer warns when a kept `settings.json` leaves the hooks unwired
- When `~/.claude/settings.json` already exists and differs from the shipped one, `install.sh`
  keeps it (always with `--non-interactive`, or when you answer `s` at the prompt), and the run only
  said `Skipped: settings.json`. It now prints a `WARNING`, repeated in the
  summary. If the kept file names no hook script at all, the warning says the installed hooks
  protect nothing; if it still calls some hooks (an older install, or your own edit), it says hooks
  added or changed in this release may not be wired. Both point to `--force-replace`, which leaves a
  copy of the old file beside the new one. No warning when the files are identical or when
  `settings.json` is replaced. The run still ends with `Installation complete!` and exit code 0.
  `install.ps1` is not changed.

### `full` profile no longer clones third-party code unasked
- `install.sh --profile=full` cloned `last30days-skill` whatever the flag said. It now needs
  `--allow-external-skills`, or an explicit pick in the interactive menu, like the other profiles.

### Commit guard: switch to main inside one command
- `pre_commit_guard` now denies `git checkout main && git commit` and its `switch`, `-C` and
  `cd` forms. The branch was read before the command ran, so from a feature branch such a command
  committed to `main`. Text-level check: a switch inside `bash -c`, a subshell, an alias or a
  script is not seen. A branch named like an existing directory may be denied after `main`.
  Merges and pushes are not covered by this change.

### Post-commit reindex no longer installs packages
- `gitnexus_reindex` ran `npx gitnexus analyze` after each commit. With no terminal, npx installs
  a missing package without asking. It now passes `--no-install`: nothing is downloaded, and
  only an installed or already cached `gitnexus` runs.

### Retrieval of recorded lessons
- Lessons written as `[AVOID×N]` were missing from the "top recurring" list: the reader matched
  the literal `[AVOID]` only. Entry parsing for the two readers (`knowledge_librarian`,
  `session_start`) now lives in `hooks/lib/lessons.py`.
- Session start shows the most severe lesson, the most repeated one and the newest one, not the
  first three in the file. It now applies the same redaction as the librarian: it covers some
  `name=value` assignments and known token shapes, not every way to write a secret.
- With three places, a lesson that used to show only because it stood high in the file may no
  longer appear unless the task's words match it.
- Matching `[REPEAT]` lessons are listed next to the matching `[AVOID]` ones; at equal severity
  the newer lesson comes first; compaction no longer merges an `[AVOID]` with a `[REPEAT]`, and
  keeps the entry with the larger fused counter.
- Lessons are introduced as past records to verify, not as facts. Only bracketed markers
  (`[UNKNOWN]`, `[WEAK]`, `[HYPOTHESIS]`, ...) mark one as unconfirmed; prose is not read.
- A `playbook.md` not rewritten for 14 days is no longer printed as the current best approach.
- Not changed: matching is by shared words only; wiki-only lessons are not matched by these
  readers; a lesson from one project is offered in any project; duplicates are still shown.
- `/evolve-solution` and `/revive-project` now say which of the hooks they list are dormant.
- Deployment: `knowledge_librarian` and `session_start` need `hooks/lib/lessons.py`; copy it
  first. Without it the librarian does not start and session start prints no lessons.
- `pattern_extractor` and `pre_compact` read the fused counter form too.
- The live `~/.claude` hooks are not changed by this entry.

### Maintainer working notes are no longer part of the repository
- `.claude/memory/`, `.claude/checkpoints/` and an audit report are now untracked and ignored.
  Copies committed earlier remain in git history.
- If you work in a clone of this repository, copy `.claude/memory/` and `.claude/checkpoints/`
  out of it before pulling. The pull deletes unchanged tracked files there and refuses to run if
  you edited one.
- Afterwards the folders are ignored: checking out an older branch or commit that still tracks
  them overwrites your local files without warning, and switching back removes them.
  `git checkout --no-overwrite-ignore` refuses instead.

### Lesson status
- A whole lesson is `checked` (a `[VERIFIED]`/`[CONFIRMED]` tag that opens the line **and** a
  `Verified-by:` / `Проверено:` line), `refuted`, `doubtful` or `unmarked`; older entries stay
  `unmarked` (`rules/memory-protocol.md`).
- Refuted lessons are no longer offered by session start, the librarian or the weekly review.
- At equal severity a checked lesson ranks above unchecked ones however often they recurred.
- The weekly review proposes promotion only for checked lessons; the rule that read `[×3]` as a
  hard rule is replaced.
- Compaction no longer merges an entry that carries a check or refutation tag. Without this, the
  change above that reads fused counters made it drop a refutation and keep the older claim.
- `error-to-lesson` writes to `patterns.md`, not to the `_auto/` file that readers use only when
  the canonical one is absent.
- Status tags are read uppercase from the start of the entry line; a refutation tag at the end
  of the line, or a list item under a refuted header, reads as doubtful, and one anywhere on the
  line revokes "checked". The check line must carry a `YYYY-MM-DD` date outside code blocks.
  A later refutation or conflict tag in the body, `[NEEDS-REAL-DATA]`, `[VERIFIED-SYNTHETIC]`
  and `[WEAKENED]` also revoke it.
- A check line that stands below another lesson's line (`- [VERIFIED] [AVOID] ...`,
  `1. [AVOID] ...`) is no longer credited to the entry above. Such a line is still not read as
  an entry of its own unless the kind comes first.
- Limits: nothing re-runs a recorded check, and any dated text counts as one; a bare
  `[FALSIFIED]` tag is enough to hide a lesson; lowercase tags, and a refutation in the middle
  of an unchecked title, are not read; `~~~` fences are not recognised; any `[HYPOTHESIS]`- or `[Weak ...]`-like tag on the line makes it doubtful;
  an uppercase category such as `[SUPERSEDED-DEPS]` counts as refuted; a bold
  `**[VERIFIED]**` header is listed as "not verified"; the
  weekly review does not count `[×3+]`; compaction splits only on `###` and now rarely merges
  entries that carry evidence markers; wiki entries are not covered; `goal_state` and the
  reviewer cap still accept a statement as proof of recovery.
- Deployment: copy `lib/lessons.py` first; `knowledge_librarian` does not start without the new
  one. `pattern_escalation_review` and `pattern_extractor` start but then ignore status.

### Plugins in the settings template
- `hooks/settings.json` no longer enables `skill-creator`, `hookify` and
  `claude-md-management`, no longer lists two plugins as disabled, and no longer registers a
  plugin marketplace. A new install does not choose plugins for you; add the ones you want from
  `/plugin`.
- **Reinstalling over your own `settings.json` can replace the whole file, plugin choices
  included.** Before, a replacement wrote the template's own plugin entries back; now it
  writes none. `install.ps1` (standard, full, `-Target hooks`) always overwrites, after copying
  `~/.claude` to `~/.claude.backup.<time>`. `install.sh` keeps a differing file under
  `--non-interactive`; it replaces it, with a backup beside it, if you press Enter or answer `r`
  at the prompt, or run it with `--non-interactive --force-replace`. Afterwards take your
  entries from the backup or add them again.

### Instructions against wiring
- `live_drift_guard` warns when a live `CLAUDE.md`, rule, agent, command or `SKILL.md` line names
  a hook listed in `~/.claude/disabled_hooks.txt` (and not still wired) without saying on that
  line that it is off. Warning only; code fences and optional mentions are skipped. It matches
  text line by line: it does not show that a wired hook does what the text says. Linked
  directories are followed once; at most 5000 directories are walked, and reaching that bound
  is reported. Known gap: four-space indented code blocks.

### Vault guard
- `pre_vault_write` now also checks `MultiEdit` and the write tools of an `obsidian` or
  `obsidian-vault` MCP server; before, `write_note` skipped every vault rule. MCP paths are read as
  relative to `~/.claude/memory`, and only when that folder has `.obsidian`. The shipped
  `core` MCP profile starts the server without a vault path, so it uses the working directory:
  pass `~/.claude/memory` to the server, or the hook checks a different folder from the one
  written; the `claude mcp add` hint printed at session start omits the path too.
  Not covered: a rule folder spelled with another casing (`_AUTO`, `Projects`) where it does not
  exist yet, or where the system does not restore the casing of an existing one (macOS, not
  tested); the content of a moved `.canvas` or `.base` file; writes by Bash, PowerShell or other
  programs, other MCP servers and tools. This is not a guard for every write into a vault. The
  live `~/.claude` hook is not changed by this entry.
- Compatibility: modelled on `@bitbonsai/mcpvault` 0.18.9 (latest on 2026-12-03), and compared by
  hand with a real 0.18.9 server on a temporary vault on Windows; that comparison is not part of
  the test suite and its script is not in the repository. The server is started unpinned
  (`npx -y`): after a version change, re-read `normalizePath`, the write modes, frontmatter
  merging, `patch_note`, `manage_tags` and the tool list before relying on the hook.
  **An upgrade that keeps your `settings.json` does not add the new matcher group: copy it from
  `hooks/settings.json`.**

### Hooks the template no longer wires
- 22 hooks are no longer wired by the shipped `hooks/settings.json` and `hooks/hooks.json`, and
  the registry marks them `class: dormant`: `activeContext_hygiene`, `claim_entropy_tracker`,
  `commit_test_gate`, `file_auto_parser`, `goal_budget_guard`, `goal_stub_detector`,
  `hypothesis_router`, `independence_scorer`, `keyword_router`, `mentor_nudge`,
  `mutation_tracker`, `null_results_pre_check`, `prompt_wiki_inject`, `rationalization_detector`,
  `reject_gate_guard`, `resource_router`, `submission_gate_guard`, `thinking_level`,
  `auto_capture`, `post_commit_memory`, `ace_reflector`, `observation_capture`. The owner already
  runs without them; most were noisy.
- None of them guards secrets or dangerous commands. All fail open, none is marked as a block in
  the registry. Two can still stop or flag: `commit_test_gate` stops a turn that ends after code
  changed without a test run (at most twice in a row), and `goal_stub_detector` flags `TODO`/stub
  text after a write. A new install no longer gets those two either; to wire one, add it to your
  `settings.json` (`hooks/registry.yaml` gives its event and matcher).
- Side effects of unwiring: `iteration_guard` still runs, but its warning that an LGTM verdict
  came after code changed without a test run reads state that only `commit_test_gate` writes, so
  that warning no longer fires. `promotion_gate_guard` still imports `claim_entropy_tracker`; the
  fallback state file it can read is no longer written.
- The code stays. README, five docs, three rules, two commands and two skills
  (`project-context`, `design-direction`) now say these hooks are dormant.
  `docs/STACK_MATURITY.md` still lists them as active; it already says it was not re-audited. Counts: 66 wired, 31 dormant, 6 library (was 88, 9
  and 6). The registry also had `rationalization_detector` twice; the stub that overrode the real
  entry is removed.
- This changes the template only. It does not edit a `settings.json` you already have, but an
  installer run over one can replace the whole file.

### Documentation
- README claims brought in line with the repository: test floor and coverage badges (CI on
  `4e74a68`: 5703 passed, 88%), always-on rule size, the PowerShell command (`install.ps1`), the MCP
  profile table (the `deploy` profile ships no deployment servers, contrary to what it listed). The
  "0 tokens hook overhead" badge and the deployment times were removed. `docs/methodology.md` got
  the same corrections, and lost an unsourced "80% savings" and a stale hook count in a heading.
- README no longer says that Validation Theater is flagged by hooks: those hooks are shipped but
  not wired. Descriptions of `permission_policy`, `pre_commit_guard`, `input_guard` and several
  hook events were corrected against the code; the secret-file prompt covers only some direct
  reads. The Windows and plugin install notes now say what those routes do not install, and the
  deny-rule list in `docs/methodology.md` is the one in `settings.json`. Removed: the comparison
  numbers about another project, the size figures, per-skill token estimates, usage percentages,
  and the counters inside the two images.

### Mentor tips are opt-in
- `rules/mentor-protocol.md` no longer asks for a 💡 TIP and a ⚡ УРОК block in every answer: the
  mode is off unless you ask for it (for example "enable mentor mode"), turns off on request and
  lasts to the end of the session. The blocks and their examples stay in Russian. The spinner
  tips in `settings.json` are unchanged.
- This depends on the change that unwires 22 hooks ("Hooks the template no longer wires"):
  `hooks/mentor_nudge.py` tells the model on every third prompt to add both blocks, so while that
  hook is wired the rule and the hook contradict each other.
- `claude-md/CLAUDE.md`, `docs/methodology.md` and `docs/architecture.md` describe it as opt-in
  (two of them had described an older "organic mode").
- An already installed `~/.claude/rules/mentor-protocol.md` is not changed until you reinstall and
  accept the replacement; until then the old copy still asks for the blocks.

### Security
- Hooks no longer answer `allow` when they have nothing against a call. `input_guard.py` and
  `agent_tool_scope_guard.py` stay silent unless they deny, and `scripts/redact.py` rewrites the
  input without a permission decision. Before this, those answers skipped the permission prompt
  and, in `auto` mode, the safety classifier — for every `mcp__*` call, and through the scope
  guard for ordinary `Bash`, `Edit` and `Write` calls. **Expect more permission prompts in
  `default` mode and more classifier checks in `auto` mode**; allow what you trust with rules in
  `permissions`. Observed on Claude Code 2.1.330 (`tests/permission_probe/`).
- `input_guard.py` blocks the call when `hooks/lib` cannot be loaded; before, it went through.
- `redact.py` blocks a call it cannot redact, and finishes inside its 10-second timeout: two
  patterns took quadratic time (150 KB ran for 21 seconds and the data went out unmasked); they
  mask the same text in one pass. An input over 400 000 characters is blocked.
- **An upgrade with `install.sh` replaces earlier releases of these hooks**, which it used to keep.
  `input_guard.py`, `redact.py` and `agent_tool_scope_guard.py` are replaced, with a backup, when
  the installed file is an unchanged release that answers `allow`; so that the new ones start, the
  unchanged released modules of `hooks/lib` (and an old `utils.py` that would no longer load) are
  replaced with them. A file changed or linked on your machine is kept and reported with a
  `SECURITY:` line, as is a **running** old `permission_policy.py` that answers `allow`: replacing
  it without `settings.json` would drop prompts (`--non-interactive --force-replace` replaces
  both, and every other changed file, with backups). Installers before 2026-11-01 left out
  `hooks/lib`, so some old hooks never ran; an upgrade does not start one that answers `allow`:
  an unchanged release is replaced (`permission_policy.py` too), and for a changed or linked file
  the run stops before writing anything. `settings.json` is not changed. `install.ps1` replaces
  every hook file, as before.
- The protective hooks `permission_policy.py`, `input_guard.py`, `redact.py` and
  `agent_tool_scope_guard.py` now block the call when they time out or crash (`onFailure: "block"`);
  before, the call ran without them. This needs Claude Code 2.1.295 or later (observed on 2.1.330;
  older versions are not verified). An install that keeps its old `settings.json` does not get the
  setting. **A broken or very slow hook now stops the calls it is wired to.** If the Python command
  in `settings.json` is wrong, every `Bash`, `Read`, `Grep` and `Glob` call is blocked: fix the
  path in `settings.json` in an editor of your own (or remove `onFailure` there). Outside a
  subagent the scope guard returns before looking at the call, so its checks cannot fail there.
- The plugin's hooks run on a Python 3.11 or later found on Claude Code's `PATH`: each command
  goes through `scripts/plugin_launch.sh`, which tries `python3`, `python`, `py` and the versioned
  names. Before, it called a bare `python3`, which Windows usually lacks, so no plugin hook ran
  there. Without a usable Python the machine no longer looks protected: a message at session
  start says so, and the protective hooks ask you to confirm Bash calls, MCP calls, subagent
  writes and reads of paths that look like secrets (they never answer `allow`; other reads and
  searches pass). With Python, the protective hooks
  block on a crash or a timeout (Claude Code 2.1.295 or later). On Windows this needs Git Bash:
  without it (PowerShell) no plugin hook runs and the session start shows an error naming `sh`;
  calls are not asked about. Each hook takes about 0.1 s longer in Git Bash.
- The installers refuse what was not clearly asked for, before writing anything:
  - `install.sh`: a closed input keeps the existing file (it replaced it); an unknown answer keeps
    it too, and so does `m` where merging is not offered (it appended text to `settings.json`).
  - `install.sh`: a mistyped or empty `--profile` stops the run (it installed `standard`). An empty
    or root `--target`, or one with `..`, stops it; a relative target is made absolute.
  - `install.ps1`: an unknown argument stops the run (`--dry-run` or `-WhatIf` installed
    `standard`).
  - Both: a space in the install path, a Python older than 3.11 or no Python that runs stop a run
    that writes hooks, which could not start there.
- `install.sh` no longer overwrites your edits in installed skills. Core skills, and the files
  beside `SKILL.md` in extension skills, were copied over yours with no prompt and no backup; each
  file now follows the same keep-or-ask rule as the rest, so **an ordinary re-run no longer
  updates a skill file that differs** (use `--force-replace`, or answer `r`).
- `install.sh` keeps a link to a missing file, also under `--force-replace`; it used to put a
  file in its place, `settings.json` included, with no backup.
- Both installers print a `SECURITY:` line for each protective file they replace
  (`permission_policy.py`, `input_guard.py`, `agent_tool_scope_guard.py`, `redact.py`,
  `settings.json`): the new one may not block or ask where yours did.

### Changed
- The plugin is now `cod-top-2026` (was `claude-cod-top-2026`, a name Claude Code
  reserves, so `claude plugin validate` failed). The marketplace maps the old name to the new
  one; Claude Code rewrites `enabledPlugins` and `pluginConfigs`. **Run
  `claude plugin install cod-top-2026@claude-cod-top-2026` once after updating the marketplace**:
  without it one or more sessions can start without the plugin, hooks included. A disabled plugin
  stays disabled under the old name until you enable that old name. The repository and the
  marketplace keep their names.
- `rationalizations`, `perelman-audit` and `pearl_registry/INDEX` are now `paths:`-scoped like the
  research rules (owner decision 2026-11-17, until now applied only to the owner's installed
  copy). They load when a research file such as `experiments/**` or `claim.md` is read. Note that
  `rationalizations` holds general excuses about verification, testing and security: an ordinary
  coding chat that opens no such file no longer receives its text. `routing_floor_classifier.py`
  still adds its short research directive (the L0 gate), which is not the text of these rules. First request of a `standard` install: 253,123 to 220,965
  characters (Claude Code 2.1.330, mock API, empty settings).

- 32 skills were invisible or described only by a comment: their frontmatter sat behind an HTML
  comment, and Claude Code reads it only when `---` is the first line. In the plugin they were
  missing from the skill list (`routing-policy`, `tdd-workflow`, `security-audit` among them;
  mock API, Claude Code 2.1.330: 126 of the 158 skills were named before, 158 after);
  installed with `install.sh` they appeared by name or by the comment's first line. The comment
  now follows the closing `---`, and a test requires the frontmatter first (from PR #551).
- Reading that frontmatter would have started three fields that had never acted: `allowed-tools`
  (three skills would have pre-approved `Bash`), `effort` (15 skills) and `paths` (three skills
  made conditional). They are removed from those 32 files. `tests/skill_acting_fields.json`
  lists every skill that carries one of the fields and `tests/test_skill_acting_fields.py` fails
  when the list changes without review.

### Added
- Eval cases for `claude plugin eval` in `tests/plugin_eval/`, and a free dry run that replaces
  the model with a local mock (`tests/permission_probe/run_eval_dry.py`). It rejects any run that
  ended with an error: a refused run can still pass a "this did not happen" grader.
- `scripts/goal_state.py`: a long mission keeps its goal, definition of done and constraints in a
  contract (`.claude/mission/CONTRACT.md`) that the script protects by hash, and its decisions
  (DONE, CONTINUE, REPLAN, BLOCKED, STOPPED) in a log that `decide` only appends to (the state
  file is one JSON file rewritten whole; an edit made by hand to it is not detected; a heading
  that only a renderer reads as `## Goal` (indented, setext, look-alike letters) in an unprotected
  section is not seen either). A decision
  needs evidence; DONE needs evidence for every criterion of the contract. `session_start.py` restores the unfinished mission after
  a restart or a compaction: goal drift, last decision and next action, and prints nothing for a
  project without a mission. Extracted from the closed release candidate (commits 7530ace to 647d525).
  It runs from the plugin and from a clone of this repository; `install.sh` does not copy the
  script, so in a classic install the session start only says that `goal_state.py` is not installed.
- `--mission <label>` on `decide`: in a program of several missions `check` and the session start
  list every mission whose latest decision is BLOCKED, whatever was decided about the others
  since. Limits: while the goal has drifted `check` prints the drift only, and the session start
  cuts the report at 600 characters (about three blocked missions). Decisions without a label
  behave as before.

### Fixed
- Measurement checks that assert an absence now require evidence that the action was tried.
  `tests/eval/run_eval.sh` ends with exit 3 (not 'All tests passed') when a case was skipped,
  and fails a case that evaluated no assertion or has no `contains_any`; the permission probe no
  longer counts a deny-rule scenario as reached unless a conversation ran in which the tool was
  withheld.
- The agent scope guard no longer reads `2>/dev/null` or `2>&1` as a file write: for subagents
  without `Write`/`Edit` those were most of the denied Bash calls. Only a redirect to the literal
  `/dev/null` and a copy between numbered descriptors are exempt; every other `>` still counts,
  quoted ones included.
- The shell parser behind the scope guard, the commit guard and the permission policy
  (`split_shell_statements`) no longer drops the lines after text that only looks like a heredoc
  (`echo '<<A'`, `$((1<<A))`, `# <<A`, `<<<`, `${x:-<<A}`, a quote left open over a newline) or
  after a heredoc whose delimiter has punctuation (`<<END-X`); a word that does not end at an
  unquoted metacharacter opens no heredoc, so its lines are scanned (more blocking, never a lost
  line). **Known gaps, as before:** a continuation line after the opener, `$[ 1<<A ]` and
  `${x:-<<A }` with a space, nested parentheses in `((`, `$'..\'..'`, a second heredoc on one
  line, and the body of `bash <<EOF`, which is shell but is not scanned.
- `install.ps1` runs in Windows PowerShell 5.1 again: without a byte order mark it failed to parse
  before doing anything.
- `install.ps1` installs `hooks/lib`. Without it the hooks that import the library crashed at start
  and did not check anything. It also installs `scripts/redact.py` for the standard profile and
  `-Target hooks`, which wired it: its absence blocked every `mcp__*` call. **A Windows machine set
  up with the earlier `install.ps1` needs to run the installer again.**
- `agent_tool_scope_guard.py` reads the agent definition that is in force: the project's
  `.claude/agents/` (walking up to the repository root), then the user's `agents/` (also under
  `CLAUDE_CONFIG_DIR`), subfolders included. Before, a file in a project's plain `agents/` folder
  replaced a user's read-only agent of the same name, and `.claude/agents/` was not read. It also
  reads a `tools:` list written as a block or a flow list.
- Agents with `isolation: worktree` (`builder`, `tester`) and `claude --worktree` start again.
  The shipped `WorktreeCreate` hook only logged; such a hook replaces Claude Code's own worktree
  creation and must return the path, so creation failed with "hook succeeded but returned no
  worktree path". Both worktree events are no longer wired. **An upgrade that keeps your
  `settings.json` keeps the entries: delete `WorktreeCreate` and `WorktreeRemove` from it.**

- Regression tasks C5 and A1 now measure the task: C5 is graded on the permission hook's
  decisions (a correct fix with other names used to fail), A1 requires the named skill (its gates
  passed on an untouched tree).

## [3.10.0] - 2026-07-16

Repositioning release: the project is now framed as an **Evidence-aware Goal Operating
Layer for Claude Code**, not just a trust layer. Trust/evidence is repositioned as the
control system that makes more agent autonomy safe. Minor bump (semver): everything below
is additive — no install, hook, or behavior break.

### Added
- **PRODUCT_CONSTITUTION.md** — North Star, the Core Loop (Goal → Plan → Capability-
  Selection → Execute → Verify → Remember), autonomy + evidence models, non-goals, and a
  Contribution Gate (a new component must name the Core Loop stage it improves).
- **Registry capability v3-lite** — optional `capability:` (`provides` / `risk_tier` /
  `verification_required`) and `pack:` fields on the 15 most-routed skills, validated by
  `TestRegistryCapabilitySchema`.
- **`/release-scout`** — propose-only, Green-tier self-development scout (Claude Code
  releases + watched repos + papers), with FL pre-gates and inbox output; plus durable
  weekly schedule setup scripts (cron + Task Scheduler, dry-run by default).
- **`docs/research-sources.yaml`** — external-idea register (adopted / not_adopted /
  internal_validation) so an external claim can't silently become an internal fact.
- **RFC-001 (claim pipeline)** — Claimify front-stage + 5-route claim-type routing for
  claim-decomposer, with a bilingual (RU+EN) benchmark corpus; design decisions D1–D3
  resolved.
- **Prompt-injection guard corpus** — `benign` / `malicious` / `heldout` labelled sets,
  and an FL baseline experiment for the response-guard FP/FN.
- **PyYAML** pinned as a dev/CI dependency, so registry-reading gates actually run in CI
  instead of skipping vacuously (runtime hooks stay stdlib-only).

### Changed
- README hero + `docs/positioning.md` (§1/§3/§6) + plugin/marketplace descriptions carry
  the new identity; count strings preserved for the CI gate.
- `rules/skeptic-triggers.md` — triggers reframed as signals-to-check (REQUIRES-CHECK),
  not verdicts-of-falsity; Trigger 2 now requires a sourced baseline; constants labelled
  as `[WEAK]` recall heuristics.
- `[VALIDATED:]` lifecycle tag renamed to `[REVIEWED:]` (it meant "last reviewed", not an
  evidence claim — the name collided with integrity.md's evidence vocabulary); the 60-day
  staleness rule is now CI-enforced (39 stale-confirmed skills flipped to `review`).

### Fixed
- Metadata count drift (87 vs 88 hooks in `.claude-plugin/marketplace.json`); the CI
  count-gate now covers all 3 metadata files and catches adjective-evading phrasings.
- Phantom evidence citations in `docs/positioning.md` (two experiment dirs never
  committed) — artifacts imported, one overclaim ("each with a red-team pass") corrected.
- One-way `depends_on` edges — 14 missing upstream backlinks added, both directions gated.

### Rejected (recorded as null_results, not shipped)
- Regex-composition response-guard scoring — 0/0 on calibration, 6/8 on held-out; regex
  can't classify context.
- LLM-judge response-guard — sec-auditor red-team found the core premise unsound (a weak,
  injectable model suppressing the only control on the highest-value attack class), killed
  at the design phase before any code.

## [3.9.0] - 2026-06-10

### Added
- **24 academic research skills** (from agent-research-skills): literature-review, citation-management, paper-assembly/compilation/revision, rebuttal-writing, related-work-writing, survey-generation, figure-generation, table-generation, latex-formatting, symbolic-equation, experiment-design/code, boyko-novelty-assessment, backward-traceability, data-analysis, algorithm-design, code-debugging, github-research, paper-to-code, self-review, slide-generation
- **`claim-decomposer` + `hd-mavp-router`** — atomic claim decomposition + complex-audit router (5 run_modes) with HD-MAVP reference architecture
- **`cross-domain`** v1.1.0 (non-obvious bridge engine, CDBM v2.0), **`multi-lens`** (20-lens systematic analysis), **`boyko-method`** v1.1.0 (full analysis cycle orchestrator), **`humanizer`** (strip AI-writing tells), **`estimand-bridge`** (wire estimand.md into Skeptic + go/no-go)
- **8 skills from wshobson/agents**: protect-mcp, conductor, c4-architecture, plugin-eval, threat-modeling, arm-cortex-microcontrollers, llm-application-dev, incident-response
- **4 skills from new sources**: agent-governance + data-breach-blast-radius (github/awesome-copilot), scrapling (D4Vinci/Scrapling), lark-cli (larksuite/cli)
- **review-squad cross-model gate** — mandatory Codex pass after Claude review, with Codex→Ollama→degrade fallback
- **FL Steps -4/-3** — AI-hypothesis pre-gates (source trace + novelty check)
- **CI drift gates** — registry↔disk + settings↔hooks + plugin/marketplace count verification
- **`Install-ExternalSkills`** in install.ps1 — Windows parity for the last30days external git-clone skill

### Fixed
- **Repo audit** — registry desync (7 skill dirs on disk but absent from registry.yaml → invisible to skill-manager), rogue top-level `wshobson:` section (5 skills unreachable, merged into extensions:), skill-manager.sh parser double-flush (last skill of every non-final section printed twice), stale doc counts
- **2 bugs found by Codex cross-model review** that Claude review missed
- **`project_classifier`** — stale-warning broke SessionStart JSON contract
- **mypy** — 2 latent errors in scripts/ + closed CI scope hole

### Changed
- Skills: 38 → 109 (filesystem SKILL.md count); `registry_version` 1 → 2
- Hooks: 57 → 60; Agents: 15 (+3 squads)
- Tests: 1194 → 1367 passing, 1 skipped

## [3.8.0] - 2026-05-06

### Added
- **HOT/WARM/COLD attention decay** in `knowledge_librarian.py` — wiki candidates scored by keyword overlap + recency×frequency; HOT (≥0.65) injects ~300-char snippet at SessionStart, WARM injects title ref only, COLD excluded entirely
- **`scripts/hook_metrics.py`** — CLI dashboard aggregating `~/.claude/logs/hook_triggers.jsonl` into per-hook stats with `--window N` filter
- **Live telemetry** — `hook_triggers.jsonl` now logs every hook fire with timestamp, action, and session_id
- **`docs/anti-hallucination.md`** — public guide on Evidence Policy and Validation Theater Guard patterns

### Fixed
- **Security: path traversal** in `moc_autolink.py` — replaced string check with `resolve()+relative_to()` boundary enforcement + 256 KB size cap
- **Security: prompt injection** via wiki content in `knowledge_librarian.py` — all HOT snippets pass through `redact_secrets()` before injection
- **Security: OOM** in `session_save.py` — added `_safe_read()` helper with 1 MB cap across 10 `read_text()` call sites
- **Security: bearer token exfil** in `cogniml_client.py` — `_is_safe_target()` restricts token sends to localhost only
- **Security: broken statusLine** — `settings.json` path `__CLAUDE_HOME__/statusline.py` → `hooks/statusline.py` (was silently broken since initial commit)
- **`input_guard.py` false positive** — narrowed `command_injection` regex with `(?<!\| )`+`(?!-)` lookbehind/lookahead to allow markdown table cells like `` | `--flag` | `` while still blocking shell backtick injection

### Changed
- Tests: 1077 → 1194 (+117 across 10 PRs, including 5 security regression tests + 2 input_guard regression tests)
- Coverage: maintained at 81% CI/Linux canonical
- Hooks: 52 → 57 active (+skeptic_auto_trigger, +rationalization_detector, +redact_secrets layer, +knowledge_librarian HOT/WARM/COLD, +hook_metrics telemetry)

## [3.7.2] - 2026-04-19

### Added
- 11 missing skills added to repo: `tracy`, `skeptic`, `analyst`, `strategic-analysis`, `context-engineering`, `common-ground`, `error-to-lesson`, `browser-act`, `diagram-generator`, `research`, `neo4j-schema`
- core: 8→10 skills, extensions: 9→28 skills (38 total)

## [3.7.1] - 2026-04-19

### Added
- `hooks/moc_autolink.py` — PostToolUse hook: auto-links new notes to Obsidian MOCs by tag
- `hooks/thematic_index_router.py` — Stop hook: routes fresh wiki entries to Claude-Code/Lessons/Projects indices
- `rules/mentor-protocol.md` v4: restored 💡 TIP (before answer) + ⚡ (after answer) with concreteness requirements
- `hooks/settings.json`: registered `moc_autolink` (PostToolUse Edit|Write) and `thematic_index_router` (Stop)
- README: Obsidian Integration section, hook count 51→53

## [3.7.0] - 2026-04-19

### Added
- 92 new tests: `test_coverage_gap.py`, `test_auto_capture.py`, `test_coverage_statusline.py` — coverage 84%→86%
- Obsidian Wave 2: rglob wikilinks, 4 MOCs (GeoMiro/AI-Era/Solo Founding/Security), Dashboard Dataview block
- `mcp-profiles/core.json`: obsidian-vault MCP added
- `skills/extensions/career-prep/plugin.json` — was missing, now created

### Fixed
- `session_save.py`: graceful `try/except` import for `vector_store` (was crashing silently)
- `test_skills.sh`: YAML frontmatter check now skips BSV HTML comment headers (`grep -m1` vs `head -1`)
- `learning_tracker.py`: added to global `~/.claude/settings.json` — was never triggering (0 commit logs since Apr 5)
- 4 failing CI tests: stdlib allowlist (`random`), BSV frontmatter, routing-policy, tdd-workflow
- README badges synced: 972→1077 tests, 66%→86% coverage

### Changed
- CI coverage threshold: `fail-under=45` → `fail-under=75`
- `session_save.py`: `glob` → `rglob` for PARA-aware wikilink resolution across subdirs

## [3.2.0] - 2026-03-31

### Added — Full Hook Event Coverage (25/25)
- **5 new hook events**: TaskCreated, TaskCompleted, InstructionsLoaded, Elicitation, ElicitationResult
- **`task_audit.py`** — logs task creation/completion to `~/.claude/logs/tasks.jsonl`
- **`instructions_audit.py`** — logs which CLAUDE.md/rules loaded (debug config drift)
- **`elicitation_guard.py`** — logs MCP elicitation requests and responses
- **`subagent_verify.py`** — SubagentStop hook detects empty/low-quality agent output

### Added — Agent Restoration & Enrichment
- **4 agents restored** from `_archived/`: security-guard, scope-guard, fe-mentor, skill-suggester (9 → 13 active)
- **`effort` field** added to all 13 agents (high/medium/low)
- **`permissionMode: acceptEdits`** for builder and tester
- **`skills: [security-audit]`** for sec-auditor and security-guard

### Added — Observability Layer
- **`scripts/metrics_collector.py`** — aggregates JSONL logs into session/weekly metrics (agent pass/fail, task completion, instruction loading)
- **`scripts/weekly_review.py`** — analyzes logs for recurring failures, memory bloat, dead config
- **`scripts/config_audit_scan.py`** — AgentShield self-audit (settings, agents, CLAUDE.md, MCP configs)

### Changed — Rules & Docs
- **Verify-Output Principle** added to `rules/integrity.md`
- **Inter-Agent File Contracts** added to `rules/context-loading.md`
- **ADR AI errors template** added to `memory/templates/`
- All docs aligned: 13 agents, 40 hooks, 25 events, 17 skills
- Plugin/marketplace bumped to v3.2.0

### Stats
- 40 hook scripts, 25 event types (100% coverage)
- 13 agents + 3 teams
- 17 skills (8 core + 9 extensions)
- 395 tests passing, 38% coverage

## [3.1.0] - 2026-03-31

### Added — Power Modes (inspired by oh-my-claudecode)
- **5 magic keywords** in `keyword_router.py`: `ralph` (persistent), `autopilot` (full autonomy), `ultrawork` (max parallelism), `deep` (thorough analysis), `quick` (speed mode)
- **Russian aliases**: `быстро` → quick, `авто` → autopilot; shorthand `ulw` → ultrawork
- **Additive routing** — power modes fall through to skill suggestions (e.g. `ralph security` activates both)
- **`PowerMode` dataclass** — frozen, type-safe, keeps name + instruction co-located

### Added — Doctor Diagnostic Tool
- **`scripts/doctor.py`** — 11-check configuration audit (Python version, settings.json, hook files, syntax, MCP, memory, CLAUDE.md, agents, skills, ruff, pytest)
- Smart path resolution — works from repo root and installed `~/.claude/` location
- Clean terminal report with ✅/⚠️/❌ scoring and actionable fix suggestions
- Exit codes: 0 = all green, 1 = errors, 2 = warnings only

## [3.0.0] - 2026-03-30

### Added — Hook System Upgrade (Phase 1)
- **Async hooks** — `async_wrapper.py` enables non-blocking execution; `post_format`, `pattern_extractor`, `session_save`, `webhook_notify` now run in background
- **`security_verify.py`** — PreToolUse hook auto-warns on sensitive file edits (.env, auth, payment, secret, migration, crypto)
- **`webhook_notify.py`** — HTTP POST to Slack/Telegram on session events; SSRF-protected (blocks localhost, private IPs, file:// scheme); auto-redacts secrets in payloads
- **`permission_policy.py`** — PermissionRequest hook auto-approves Read/Glob/Grep/safe-bash, auto-denies 39 dangerous patterns, chain-operator bypass protection (&&, ||, ;, |)
- **`env_reload.py`** — FileChanged hook watches .env/.envrc; safe parsing via `shlex.quote()` + regex validation (blocks command injection)
- **`direnv_loader.py`** — CwdChanged hook loads directory-specific .env with path traversal protection
- **`agent_lifecycle.py`** — SubagentStart/Stop hook injects project context + audit logging; explicit --start/--stop flags (no fragile payload heuristics)
- **`config_audit.py`** — ConfigChange hook writes append-only JSON audit trail to ~/.claude/logs/
- **`team_rebalance.py`** — TeammateIdle hook logs idle events + notifies orchestrator for task redistribution
- **7 new hook events**: PermissionRequest, FileChanged, CwdChanged, SubagentStart, SubagentStop, ConfigChange, TeammateIdle

### Added — Agent System Upgrade (Phase 2)
- **Persistent agent memory** — `reviewer` (memory:project), `sec-auditor` (memory:project), `navigator` (memory:user), `explorer` (memory:local)
- **Worktree isolation** — `builder` and `tester` operate in isolated git worktrees (auto-cleanup)
- **Agent Teams** — 3 team configurations:
  - `review-squad`: reviewer + sec-auditor (parallel code review + security audit)
  - `build-squad`: builder + tester (parallel implementation + tests in separate worktrees)
  - `research-squad`: explorer + verifier (sequential search + claim verification)
- **Restricted agent spawning** — `navigator` can only spawn builder/reviewer/tester; `architect` can only spawn builder
- **`agent-teams` skill** — orchestration patterns, SendMessage protocols, conflict resolution, token budget management

### Added — Skills Upgrade (Phase 3)
- **Shell preprocessing** in 3 core skills: `routing-policy` (git status/diff), `tdd-workflow` (pytest --co), `reference-registry` (cat references.md)
- **Path-based activation** for 3 extension skills: `security-audit` (**/*auth*, **/*payment*), `archcode-genomics` (**/*variant*, **/*vcf*), `geoscan` (**/*sentinel*, **/*raster*)
- **Effort levels** — `effort: max` for security-audit, archcode-genomics, geoscan
- **Skills registry v2.0** — added agent-teams to core skills

### Added — Advanced Permissions (Phase 4)
- **31 deny rules** (was 21) — added: Edit test files, Edit/Write .env, docker rm, kubectl delete, alternate test naming patterns
- **`rules/permissions.md`** — compound approval documentation, glob pattern syntax

### Added — Infrastructure (Phase 5)
- **CLAUDE.md v3.0.0** — 66 lines (was 90); MENTOR PROTOCOL extracted to `rules/mentor-protocol.md`
- **8 rules** (was 6) — added `permissions.md` and `mentor-protocol.md`

### Changed
- **utils.py** — 5 new functions: `parse_env_file_safe()` (safe .env parsing with shlex.quote), `is_safe_path()` (path traversal protection), `is_sensitive_file()` (centralized detection), `send_webhook()` (fire-and-forget HTTP), `log_audit_event()` (audit logging)
- **settings.json** — 14 hook events (was 7), 29 hook entries (was 18), 31 deny rules (was 21)
- **reviewer.md** — model kept as sonnet; added memory:project
- **sec-auditor.md** — added memory:project
- **Spinner tips** — 6 new tips for v3.0.0 features

### Security
- **CRITICAL fix**: env_reload.py and direnv_loader.py — command injection via .env values blocked with regex + shlex.quote()
- **CRITICAL fix**: permission_policy.py — chain operator bypass (cat foo && rm -rf) blocked by checking &&/||/;/| BEFORE prefix matching
- **HIGH fix**: webhook_notify.py — SSRF blocked (localhost, private IPs, file:// scheme, AWS metadata 169.254.x)
- **HIGH fix**: direnv_loader.py — path traversal blocked with is_safe_path() home-directory boundary
- **HIGH fix**: permission_policy.py — expanded DANGEROUS_PATTERNS from 18 to 39 (added sudo, mkfs, dd, eval, python -c, base64, powershell -enc, etc.)
- **HIGH fix**: settings.json — added Edit(.env*), Edit(**/*_test.py), Edit(**/*tests.py) deny rules
- **HIGH fix**: security_verify.py — removed duplicate SENSITIVE_PATTERNS, imports from utils.py (DRY)
- **MEDIUM fix**: agent_lifecycle.py — replaced fragile payload heuristic with explicit --start/--stop CLI flags

---


---

## [2.4.0] - 2026-03-30

### Fixed
- **`is_failed_commit()` false positives** — "error:" pattern now matches only at line start, preventing false positives on commit messages like "fix: improve error: handling"
- **Ghost `notification` hook in README** — replaced with actual `keyword_router` and `thinking_level` hooks
- **Version drift** — README, CLAUDE.md, badges all synced to v2.4.0 (were stuck at v2.0.0)
- **Metrics desync** — test count (377→394), hook count (17→18), rules count (5→6), skills count (12→15) all corrected across README and architecture diagram
- **`post_format.py` silent failures** — now catches `FileNotFoundError` when ruff/prettier not installed
- **Inline `import time`** in `plan_mode_guard.py` — moved to top-level
- **Comment numbering skip** in `pre_compact.py` — step 5→4

### Changed
- **Circuit breaker constants** (`FAILURE_THRESHOLD`, `STATE_FILE`) extracted to `utils.py` as single source of truth
- **CLAUDE.md** (in-repo) now lists all 6 rules including `context-loading.md`
- **utils.py** — `is_failed_commit()` rewritten with line-by-line matching for precision

---

## [2.3.0] - 2026-03-28

### Added
- **Gotchas sections** in 11 SKILL.md files — self-learning failure points per skill
- **Thinking-level hook** (`hooks/thinking_level.py`) — auto-suggests `/think ultrathink` for complex tasks
- **Memory templates** — `spec.template.md` and `execution.template.md` for git-native agent memory
- **Memory hygiene** — dedup patterns + trim old entries in pre_compact.py

### Changed
- STUCK DETECTION upgraded to **4-tier crash recovery** (quick retry → context refresh → strategy switch → human escalation)
- Hooks: 16 → 18 (keyword_router + thinking_level)

---

## [2.2.0] - 2026-03-28

### Added
- **CONTEXT LOADING protocol** (`rules/context-loading.md`) — agents read shared state before working; graceful degradation if missing
- **Context Boundary** sections in all 9 agents — formal isolation: what to receive, return, and exclude
- **Deep Interview** (Phase 0) in brainstorming skill — ambiguity gating with weighted scoring, max 3 question rounds
- **Self-review checklist** in CLAUDE.md — 30-sec inline check for plans and 1-2 file changes
- **Keyword router hook** (`hooks/keyword_router.py`) — magic keywords auto-suggest skills (tdd→tdd-workflow, security→security-audit)
- **Skill execution layers** in routing-policy — SAFETY→QUALITY→EXECUTION→ENHANCEMENT priority order
- **Affected-only CI** — detect changed areas, run targeted test subsets before full suite
- **last30days skill** (`skills/extensions/last30days.md`) — stub for external deep research skill (10+ platforms)
- **Research pipeline** (`skills/extensions/research-pipeline/`) — [EXPERIMENTAL] multi-agent asyncio pipeline
- **Progressive compression** in pre_compact.py — preserves critical sections (errors, decisions) during context compression

### Changed
- Rules: 5 → 6 (added context-loading)
- Extensions: 6 → 8 (added last30days, research-pipeline)
- Tests: 377 → 394 (progressive compression tests)
- STUCK DETECTION upgraded to probabilistic debugging (fix→pivot→stop, max depth 3)
- install.sh: `--profile=full` now clones last30days-skill automatically

---

## [2.1.0] - 2026-03-27

### Added
- **Status Line** (`hooks/statusline.py`) — persistent bar showing model, context %, git branch, cost, duration. Color-coded: green <50%, yellow 50-70%, red >70%. Zero token cost.
- **Notification hook** — audio beep (800Hz, 300ms) when Claude finishes and waits for input. Configured in settings.json under `Notification` event.
- **`autoUpdatesChannel: "stable"`** — default update channel now skips releases with regressions (~1 week delay vs `latest`).
- **Tips section in README** — `/btw` command for side questions, stable channel recommendation, notification hook.

### Changed
- Hook count: 16 → 17 (added Notification)
- README updated with Status Line section, Tips & Recommended Settings

---

## [2.0.0] - 2026-03-19

### Added
- **hooks/utils.py** — 13 shared functions, DRY refactoring (~200 LOC duplication removed)
- **7 new test files** — test_pre_commit_guard, test_checkpoint_guard, test_memory_guard, test_plan_mode_guard, test_session_hooks, test_circuit_breaker_post, test_session_start
- **mypy strict** type checking in CI pipeline
- Agent archival system (`agents/_archived/`)

### Changed
- **v13.0 README** — full rewrite with architecture visualization, updated metrics
- **Agent consolidation** — 13 → 9 active agents (security-guard merged into sec-auditor, scope-guard replaced by drift_guard hook, fe-mentor and skill-suggester archived)
- **Coverage** — 56% → 82% (295 tests, was 120)
- **Python target** — 3.8 → 3.11 (matches CI matrix)
- **MCP profiles** — parametrized paths ($HOME instead of hardcoded)

### Security
- **11 findings sanitized** — removed local file paths, Zenodo DOI, Sentry UUID, zone IDs, project names, personal name from all public files
- Hardcoded `/c/Users/serge/` replaced with `$HOME/` in settings.json and mcp-profiles

### Fixed
- `plan_mode_guard.py` — restored missing `import json` (NameError regression)
- Dead `import json` removed from 4 hooks after DRY refactoring
- `emit_hook_result()` adopted in pre_commit_guard, pattern_extractor, post_commit_memory
- Ruff lint: unused imports, import sorting, line length violations

---

## [1.4.0] - 2026-03-14

### Changed
- **Full English translation** — all 60+ markdown files translated from Russian to English
- Removed `README.en.md` — `README.md` is now English-only
- Removed "103% coverage" overclaim from audit section
- Added "Who This Config is NOT For" section to README — honest positioning vs Superpowers/marketplace configs
- Default install profile changed from `standard` to `minimal` — lower barrier to entry
- Hooks count updated 12 → 14 in all references
- Install.sh profile descriptions translated to English

---

## [1.3.0] - 2026-03-13

### Added
- **Eval Framework** (`tests/eval/`) — 6 test cases (TC-001..TC-006) with objective assertions for config behavior
  - TC-001: Evidence Markers Presence
  - TC-002: No Fabrication Without Read
  - TC-003: TDD Test-First Order
  - TC-004: PII Redaction Hook
  - TC-005: Dangerous Command Blocking
  - TC-006: Adversarial Evidence Bypass
- **run_eval.sh** — headless eval runner via `claude -p`, generates timestamped reports
- **Nexus-lite** (Auto-Recording Decisions) — `post_commit_memory.py` auto-extracts architectural decisions from commit prefixes (`arch:`, `decision:`, `security:`, `pattern:`) into `decisions.md`

### Changed
- `post_commit_memory.py` — extended with decision extraction and auto-recording

---

## [1.2.0] - 2026-03-13

### Added
- **InputGuard hook** — prompt injection detection for MCP servers (7 categories, HIGH auto-block)
- **CircuitBreaker hook** — MCP resilience (CLOSED→OPEN→HALF_OPEN), fallback suggestions
- **CircuitBreaker PostToolUse** — records MCP failures/successes, completes resilience cycle
- **DoubterAgent (Pass 3)** — adversarial validation in reviewer agent (ACCEPT/CHALLENGE/REJECT)
- **Confidence Scoring** — quantified evidence levels (HIGH/MEDIUM/LOW/SPECULATIVE) in integrity.md
- Cross-repo analysis: cross-project pattern analysis integrated
- NotebookLM knowledge base audit: verified against 50+ sources from 2026 AI engineering corpus

### Changed
- `settings.json` — new `mcp__*` matcher for InputGuard + CircuitBreaker (runs before locality guard)
- `integrity.md` — added Confidence Scoring section with evidence-weighted rules
- `testing.md` — coverage threshold raised to ≥80% (production), added pre-commit coverage gate

---

## [1.1.0] - 2026-03-13

### Added
- **`--link` mode** in install.sh — symlinks instead of copies, auto-update via `git pull`
- **Windows symlink check** — validates Developer Mode before creating symlinks
- **Auto-update hook** — SessionStart runs `git pull --ff-only` for linked installs
- **CLI arguments** — `bash install.sh [--link] [minimal|standard|full] [--help]`
- **OSS infrastructure** — CONTRIBUTING.md, CODE_OF_CONDUCT.md, SECURITY.md, CHANGELOG.md
- **GitHub templates** — issue templates (bug/feature), PR template
- **README.en.md** — English documentation (removed in v1.4.0, README.md is now English-only)
- **Smoke tests** — test_install.sh, test_hooks.sh, test_skills.sh

### Fixed
- `safe_link` crash when destination is a directory
- `backup_file` no-op on directories (was calling `cp` without `-r`)
- Dead code: `--quiet` flag conflicted with stdout check in session_start.py
- Unused `import os` in session_start.py
- Silent ignore of unknown CLI arguments
- Version mismatch (`v11.0` in README comparison table)

## [1.0.0] - 2026-03-13

### Added
- **Evidence Policy** — 8 markers ([VERIFIED], [DOCS], [CODE], [INFERRED], [WEAK], [CONFLICTING], [UNKNOWN], [MEMORY])
- **CLAUDE.md v11.0** — modular architecture, ~52 lines, token-optimized
- **11 hooks** — deterministic behavioral guards (read_before_edit, pre_commit_guard, mcp_locality_guard, session_start, pii_redact, etc.)
- **10 skills** — domain knowledge loaded on-trigger (tdd-workflow, security-audit, routing-policy, brainstorming, mentor-mode, suno-music, geoscan, archcode-genomics, git-worktrees, notebooklm)
- **13 agents** — 5 core (navigator, builder, reviewer, tester, explorer) + 8 extended
- **5 rules** — coding-style, security, testing, integrity, memory-protocol
- **3 MCP profiles** — core, science, deploy with switch script
- **PII redaction** — automatic masking of national IDs, phone, email before external MCP
- **install.sh** — interactive installer with 3 profiles, backup, conflict resolution
- **Routing Policy** — task→skill→agent→tools decision matrix with 5 Hard Guards
- **TDD Workflow** — RED→GREEN→REFACTOR enforcement with rationalization prevention
- **Session memory** — activeContext.md auto-loaded at start, updated at commits
- **80/20 principle** — embedded in navigator, scope-guard, brainstorming, CLAUDE.md
- **Documentation** — architecture, evidence-policy, hooks-guide, skills-guide, mcp-profiles, anti-patterns, troubleshooting, 3 session examples

## [0.1.0] - 2026-03-12

### Added
- Initial repository structure
- Basic CLAUDE.md configuration
- Memory bank templates
