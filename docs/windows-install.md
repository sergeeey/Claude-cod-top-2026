# Installing on Windows

## What was tested, and what was not

Version: commit `24e7c9e` (2026-12-08).

Tested on one Windows 11 machine with Python 3.13.2, Git 2.51.1 and Claude Code 2.1.330,
`install.sh` run from Git Bash with the `standard` profile:

- Install into an empty profile (a separate configuration and home folder, signed in to the same
  account), then one task in a small throwaway project: the model fixed a failing test, committed on
  a new branch, and its commit on `main` was refused by the hook. The task ran headless
  (`claude -p`, default permission mode, `claude-haiku-5-5`) with the account's plugins and
  connectors loaded. An interactive session was not tested.
- Install over a small stand-in configuration of four files (own `CLAUDE.md`, `settings.json`, one
  hook, one skill), then the rollback below: the four files were unchanged after the install and
  matched by hash after the rollback. Claude Code was not started on that configuration.

Not tested: upgrading from an earlier version, a real configuration of your own, macOS, Linux and
the plugin install. Nothing here shows that this configuration does better than Claude Code without
it.

Do not use `install.ps1` on Windows. It copies the skills into `skills/core/` and
`skills/extensions/`, so none of them ends up at `skills/<name>/`, and it replaces your
`settings.json` and `CLAUDE.md` (it copies the old folder first).

## Before you start

- Git for Windows (Git Bash).
- Python 3.11 or later on `PATH`, installed at a path without spaces.
- A Windows user name without spaces. The installer refuses to put hooks under a path with a space.
- Claude Code 2.1.295 or later. The permission, input and agent-scope hooks and the redactor are set
  to block a call when they crash or time out; older versions let the call through. The commit guard
  does not have this setting.

## If you already have `~/.claude/settings.json`

Stop here and read this first. The command below keeps your `CLAUDE.md`, your `settings.json` and
other files of the same name (the exception is some protective hooks left by an earlier release of
this project). As a result **the hooks are not wired**. The installer prints `Skipped: settings.json` and a
`WARNING: your settings.json differs from this release and was kept` line, repeated in the summary, but it
still ends with `Installation complete!`. Hook files without entries in `settings.json` protect nothing.

To replace your files with the shipped ones instead, add `--force-replace` to the command. It
replaces every differing file, `CLAUDE.md` and `settings.json` included, and leaves a copy beside
each one; you then move your own settings back by hand. This was not tested.

Do not paste the `hooks` section of `hooks/settings.json` into your own file. Its commands contain
placeholders that only the installer fills in, and several of these hooks block a call when they
cannot run, so Claude Code would stop being able to run commands or read files.

## Keep a copy (PowerShell)

Close Claude Code. If a folder `.claude.before-cod-top` already exists in your home folder, rename it
first, otherwise the copy goes inside it.

```powershell
if (Test-Path "$HOME\.claude") { Copy-Item "$HOME\.claude" "$HOME\.claude.before-cod-top" -Recurse }
```

The copy holds your credentials and session history. Do not share it, and delete it once you are
satisfied.

## Install (in a Git Bash window)

Open Git Bash itself: `bash` typed in PowerShell may start WSL. Keep this page open in your browser:
the version checked out below does not contain it, and its README still suggests `install.ps1`.

```bash
git clone https://github.com/sergeeey/Claude-cod-top-2026.git
cd Claude-cod-top-2026
git checkout 24e7c9ea5d7a372f78acec108f6c2e85e21bfa67
bash install.sh --profile=standard --non-interactive
```

It took about 4–5 minutes on the test machine. In the test, a second run of the same version left the installed files with the
same content, although the summary still reported some files as installed.

**This command does not upgrade an earlier installation.** A newer version run this way keeps every
installed file that differs from it, `settings.json` included, whether or not you edited it, so hooks
it adds or fixes are not active. The exception is some protective hooks of earlier releases, which are
replaced; the installer may also stop with an error about them before installing any hooks.

## First use

1. Edit the `IDENTITY` section of `~/.claude/CLAUDE.md`: your language and role.
2. Add `.claude/` to the `.gitignore` of your project. The hooks write their own files there, such as
   `.claude/memory/_auto/`.
3. Open a new terminal in your project and run `claude`.
4. Give it a task with a checkable result, for example: "Find why this test fails, fix the code
   without changing the test, run the tests and commit on a new branch. Do not push."

To check that the hooks are wired, use a throwaway repository with a `main` branch and at least one
commit, and ask for an empty commit directly on `main`. The refusal must come from the hook and name
`Direct commit to 'main' branch is not allowed` (or, if the command switches to `main` first, say
that this is a direct commit to `main`). A refusal in the model's own words does not show that the
hooks are running.

The hook reads the branch before a command runs. So while the repository is on `main`, one command
that creates a branch and commits (`git checkout -b fix && git commit ...`) is refused as well.
Create the branch in its own command, then commit.

## What the install does and does not turn on

- It does not enable any plugin and adds no plugin marketplace to your settings.
- It does not clone `last30days` (an external, unpinned repository). The installer says so and shows
  the flag, `--allow-external-skills`, that opts in.
- The 💡 TIP and ⚡ УРОК blocks of the mentor rule are off until you ask for them.
- The installer installs no Python packages. If the Python that runs the hooks already has
  `chromadb` and `sentence-transformers` (2.3 or later), the memory search uses the
  `all-MiniLM-L6-v2` model only when it is already in your Hugging Face cache; the hooks do not
  download it. To use it, download it once yourself (about 90 MB):
  `python -c "from sentence_transformers import SentenceTransformer as S; S('all-MiniLM-L6-v2')"`.
- It wires the hooks listed in `docs/hook-control-matrix.md` as wired. Hooks listed there as dormant
  have their files installed but are not called; wiring one is your own edit of `settings.json`.

## Permissions

The shipped `settings.json` allows these without a prompt: `Bash(*)`, `Read`, `Write`, `Edit`,
`NotebookEdit`, `Grep`, `Glob`, `Task`, `Skill`, `WebFetch` and `WebSearch`. Only the deny list and
the hooks limit this: they deny listed dangerous commands and sending a secret-looking file to a
network program, and ask before a direct read of such a file. This is not a sandbox. The checks read
the command text, so a command inside a script, an alias, a subshell or `bash -c` can get past them. If you do
not want shell commands to run without a prompt, remove `Bash(*)` from `permissions.allow`; the
other entries stay.

Claude Code on Windows also has a PowerShell tool. The shipped `Bash(...)` deny rules turn it off
(seen on 2.1.330), so commands go through Git Bash. If you turn it back on, by setting
`CLAUDE_CODE_USE_POWERSHELL_TOOL=1` or by adding a `PowerShell(...)` permission rule to a settings
file, only the permission policy checks what runs there (its hard denies and the ask before reading
a secret file). The deny list and the other shell hooks, the commit guard included, do not.

## Roll back

Close every Claude Code session. If there was no `~/.claude` before the install:

```powershell
Rename-Item "$HOME\.claude" ".claude.removed"
```

If you made the copy, run these one after the other:

```powershell
Rename-Item "$HOME\.claude" ".claude.removed"
```

```powershell
Rename-Item "$HOME\.claude.before-cod-top" ".claude"
```

Session history created after the install stays in `.claude.removed`. The `.claude/` folders that the
hooks created inside your projects stay too; delete them yourself if you do not want them.
