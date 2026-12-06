# Installing on Windows

## What was tested, and what was not

Version: commit `621ef9e` (2026-12-05).

One path was tested: Windows 11, `install.sh` run from Git Bash, the `standard` profile, into an
empty profile (no existing `~/.claude`). Python 3.13.2, Git 2.51.1, Claude Code 2.1.330. This was a
single machine; the empty profile was a separate configuration and home folder on it, signed in to
the same account.

Not tested: installing over existing settings, upgrading from an earlier version, macOS, Linux and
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
this project). As a result **the hooks are not wired**, and the installer does not warn you: it prints `File exists` and `Skipped: settings.json`, then `Installation complete!`. Hook
files without entries in `settings.json` protect nothing.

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

Open Git Bash itself: `bash` typed in PowerShell may start WSL.

```bash
git clone https://github.com/sergeeey/Claude-cod-top-2026.git
cd Claude-cod-top-2026
git checkout 621ef9e043d86e35aea3beaf6b6cb51d34ca300e
bash install.sh --profile=standard --non-interactive
```

It takes 3–4 minutes. In the test, a second run of the same version left the installed files with the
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

## Permissions

The shipped `settings.json` allows these without a prompt: `Bash(*)`, `Read`, `Write`, `Edit`,
`NotebookEdit`, `Grep`, `Glob`, `Task`, `Skill`, `WebFetch` and `WebSearch`. Only the deny list and
the hooks limit this: they deny listed dangerous commands and sending a secret-looking file to a
network program, and ask before a direct read of such a file. This is not a sandbox. The checks read
the command text, so a command inside a script, an alias or `bash -c` can get past them. If you do
not want shell commands to run without a prompt, remove `Bash(*)` from `permissions.allow`; the
other entries stay.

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
