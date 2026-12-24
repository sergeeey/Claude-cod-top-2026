<#
.SYNOPSIS
    Install Claude Code Configuration on Windows.
.DESCRIPTION
    Installs the same profile layers as install.sh with user-specific path
    substitution for templated files such as CLAUDE.md and settings.json.
.PARAMETER InstallProfile
    Installation profile: minimal, standard, or full.
.PARAMETER Target
    Install only a specific component (e.g. "skills", "rules", "hooks").
    When set, only that component is copied/linked, no CLAUDE.md or settings changes.
.PARAMETER Link
    Use symbolic links for non-templated assets when possible.
.EXAMPLE
    .\install.ps1
    .\install.ps1 -InstallProfile full
    .\install.ps1 -Target skills
    .\install.ps1 -Link
#>
# WHY (sweep 2026-11-29): without this, a mistyped or foreign argument (--dry-run, -WhatIf,
# --profile=minimal) was ignored and a standard install ran.
[CmdletBinding()]
param(
    [ValidateSet("minimal", "standard", "full")]
    # WHY: Alias keeps backward compat with test_install.ps1 which uses -Profile "full"
    [Alias("Profile")]
    [string]$InstallProfile = "standard",
    [ValidateSet("", "skills", "rules", "hooks", "agents", "scripts", "memory")]
    [string]$Target = "",
    [switch]$Link,
    # WHY (F-05, security audit 2026-07-12): parity with install.sh's
    # --allow-external-skills. Without this gate, a "full" profile install
    # silently cloned an unpinned third-party GitHub repo with zero consent.
    [switch]$AllowExternalSkills
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ClaudeDir = Join-Path $env:USERPROFILE ".claude"
$UserHomeForward = ($env:USERPROFILE -replace "\\", "/")
$ClaudeDirForward = ($ClaudeDir -replace "\\", "/")

function Ensure-Directory {
    param([string]$Path)
    if (-not (Test-Path $Path)) {
        New-Item -ItemType Directory -Path $Path -Force | Out-Null
    }
}

function Get-PythonCommand {
    $python = Get-Command python -ErrorAction SilentlyContinue
    if ($python) {
        return ($python.Source -replace "\\", "/")
    }

    $py = Get-Command py -ErrorAction SilentlyContinue
    if ($py) {
        try {
            $resolved = (& py -3 -c "import sys; print(sys.executable)" 2>$null).Trim()
            if ($LASTEXITCODE -eq 0 -and $resolved) {
                return ($resolved -replace "\\", "/")
            }
        } catch {
        }
    }

    return "python"
}

$PythonCmdForward = Get-PythonCommand
# WHY (acceptance 2026-11-27): hook commands are not quoted, so a space splits the path and a
# protective hook that cannot start blocks the call. Prefer PATH resolution over a spaced
# interpreter path; a spaced install path is refused below, before anything is written.
if ($PythonCmdForward -match ' ') {
    $PythonCmdForward = "python"
}
# -Target installs its component whatever the profile says.
$WritesSettings = ($Target -eq "hooks") -or ((-not $Target) -and ($InstallProfile -ne "minimal"))
if ($WritesSettings -and ($ClaudeDirForward -match ' ')) {
    Write-Host "ERROR: the install path contains a space: $ClaudeDirForward. Hooks would not start. Use -InstallProfile minimal, or a profile directory without spaces." -ForegroundColor Red
    exit 1
}

# WHY (security review 2026-11-28): the hooks need Python 3.11. With an older one, or none that
# runs, they cannot start, and the protective hooks then block every call they are wired to. The
# command that is checked is the one written into settings.json. Exit code 3 means "too old".
if ($WritesSettings) {
    $PythonExit = $null
    try {
        & $PythonCmdForward -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 3)"
        $PythonExit = $LASTEXITCODE
    } catch {
    }
    if ($PythonExit -eq 3) {
        Write-Host "ERROR: the hooks need Python 3.11 or later; $PythonCmdForward is older. Put a 3.11 or later 'python' first on PATH. Nothing was changed." -ForegroundColor Red
        exit 1
    }
    if ($PythonExit -ne 0) {
        Write-Host "ERROR: no working Python was found ($PythonCmdForward does not run). The hooks could not start. Put Python 3.11 or later on PATH, or use -InstallProfile minimal. Nothing was changed." -ForegroundColor Red
        exit 1
    }
}

# Optional interpreter flags for every hook command, e.g. $env:CLAUDE_HOOKS_PYTHON_FLAGS = "-S"
# (skips site-packages and .pth processing; off by default, see docs/perf/REPORT.md).
# Only the exact, case-sensitive tokens -S, -s and -B, separated by single spaces, are accepted:
# a flag such as -c, -m or -I changes WHICH code runs (-cpass would turn every hook into a no-op),
# and a regex with $ would also let a trailing newline through. Same rule as install.sh.
if ($env:CLAUDE_HOOKS_PYTHON_FLAGS) {
    # Ordinal comparisons and an ASCII-only guard: -ceq / -cnotcontains are case-sensitive but
    # still culture-aware, so an ignorable character (U+200B, U+00AD) could compare equal to "-S".
    # At most 3 tokens, no repeats (3 distinct allowed tokens exist).
    $rawFlags = [string]$env:CLAUDE_HOOKS_PYTHON_FLAGS
    $flagTokens = $rawFlags -split ' '
    $allowedFlags = @('-S', '-s', '-B')
    $seenFlags = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::Ordinal)
    $flagsOk = ($flagTokens.Count -gt 0) -and ($flagTokens.Count -le 3) -and
        ($rawFlags -cmatch '\A[-A-Za-z ]+\z') -and
        [string]::Equals($rawFlags, ($flagTokens -join ' '), [StringComparison]::Ordinal)
    foreach ($tok in $flagTokens) {
        $known = $false
        foreach ($allowed in $allowedFlags) {
            if ([string]::Equals($tok, $allowed, [StringComparison]::Ordinal)) { $known = $true }
        }
        if (-not $known -or -not $seenFlags.Add($tok)) { $flagsOk = $false }
    }
    if ($flagsOk) {
        $PythonCmdForward = "$PythonCmdForward $rawFlags"
    } else {
        Write-Host "  WARNING: CLAUDE_HOOKS_PYTHON_FLAGS ignored (allowed: -S, -s, -B separated by single spaces)" -ForegroundColor Yellow
    }
}

Write-Host "Claude Code Configuration Installer (Windows)" -ForegroundColor Cyan
Write-Host "Profile: $InstallProfile | Target: $(if ($Target) { $Target } else { 'all' }) | Link mode: $Link" -ForegroundColor Gray
Write-Host ""

if (Test-Path $ClaudeDir) {
    $BackupDir = "$ClaudeDir.backup.$(Get-Date -Format 'yyyyMMdd_HHmmss')"
    Write-Host "Backing up existing config to $BackupDir..." -ForegroundColor Yellow
    Copy-Item -Path $ClaudeDir -Destination $BackupDir -Recurse -Force
}

Ensure-Directory $ClaudeDir

# WHY (acceptance of 1646c55): a replacement dropped a stricter permission policy without a
# word. This installer replaces every file; for the protective ones it says so.
$ProtectiveNames = @(
    "permission_policy.py", "input_guard.py", "agent_tool_scope_guard.py", "redact.py",
    "settings.json"
)

function Write-ReplacedProtection {
    param([string]$Path)
    $Name = Split-Path -Leaf $Path
    if ($ProtectiveNames -contains $Name) {
        $Where = if ($BackupDir) { "the previous file is in $BackupDir" } else { "no backup" }
        Write-Host "  SECURITY: replaced $Name, which differed from this release ($Where). It may have blocked or asked where the new one does not." -ForegroundColor Yellow
    }
}

function Test-FileDiffers {
    param([string]$From, [string]$To)
    if (-not (Test-Path -LiteralPath $To -PathType Leaf)) {
        return $false
    }
    return (Get-FileHash -LiteralPath $From).Hash -ne (Get-FileHash -LiteralPath $To).Hash
}

# Copying never removes: an upgraded install keeps agents this repo has retired.
function Show-RetiredAgents {
    $names = "explorer", "teacher", "scope-guard", "security-guard", "skill-suggester",
        "teams\build-squad", "teams\review-squad", "teams\research-squad"
    foreach ($name in $names) {
        $old = Join-Path $ClaudeDir "agents\$name.md"
        if (Test-Path $old) { Write-Host "Retired agent still installed (remove it if unmodified): $old" }
    }
}

function Install-Files {
    param(
        [string]$Source,
        [string]$Dest,
        [string]$Pattern = "*"
    )

    $SourcePath = Join-Path $ScriptDir $Source
    if (-not (Test-Path $SourcePath)) {
        Write-Host "  Skipping $Source (not found)" -ForegroundColor DarkGray
        return
    }

    $Files = Get-ChildItem -Path $SourcePath -Filter $Pattern -File -ErrorAction SilentlyContinue
    $DestPath = Join-Path $ClaudeDir $Dest
    Ensure-Directory $DestPath

    foreach ($File in $Files) {
        $Target = Join-Path $DestPath $File.Name
        if (Test-FileDiffers $File.FullName $Target) {
            Write-ReplacedProtection $Target
        }
        if ($Link) {
            if (Test-Path $Target) {
                Remove-Item $Target -Force
            }
            New-Item -ItemType SymbolicLink -Path $Target -Target $File.FullName -Force | Out-Null
        } else {
            Copy-Item -Path $File.FullName -Destination $Target -Force
        }
    }

    Write-Host "  $Source -> $Dest ($($Files.Count) files)" -ForegroundColor Green
}

function Install-FlatFile {
    param(
        [string]$Source,
        [string]$Dest
    )

    $SourcePath = Join-Path $ScriptDir $Source
    $DestPath = Join-Path $ClaudeDir $Dest
    Ensure-Directory (Split-Path -Parent $DestPath)
    if (Test-FileDiffers $SourcePath $DestPath) {
        Write-ReplacedProtection $DestPath
    }

    if ($Link) {
        if (Test-Path $DestPath) {
            Remove-Item $DestPath -Force
        }
        New-Item -ItemType SymbolicLink -Path $DestPath -Target $SourcePath -Force | Out-Null
    } else {
        Copy-Item -Path $SourcePath -Destination $DestPath -Force
    }

    Write-Host "  $Source -> $Dest" -ForegroundColor Green
}

function Install-TemplatedFile {
    param(
        [string]$Source,
        [string]$Dest
    )

    $SourcePath = Join-Path $ScriptDir $Source
    $DestPath = Join-Path $ClaudeDir $Dest
    Ensure-Directory (Split-Path -Parent $DestPath)

    $Content = Get-Content $SourcePath -Raw
    $Content = $Content.Replace("__USER_HOME__", $UserHomeForward)
    $Content = $Content.Replace("__CLAUDE_HOME__", $ClaudeDirForward)
    $Content = $Content.Replace("__PYTHON_CMD__", $PythonCmdForward)
    if ((Test-Path -LiteralPath $DestPath -PathType Leaf) -and
        ((Get-Content -LiteralPath $DestPath -Raw) -cne $Content)) {
        Write-ReplacedProtection $DestPath
    }
    Set-Content -Path $DestPath -Value $Content -NoNewline

    Write-Host "  $Source -> $Dest (templated)" -ForegroundColor Green
}

function Install-Skills {
    $SourcePath = Join-Path $ScriptDir "skills"
    $DestPath = Join-Path $ClaudeDir "skills"
    if (-not (Test-Path $SourcePath)) {
        return
    }

    if ($Link) {
        if (Test-Path $DestPath) {
            Remove-Item $DestPath -Force -Recurse
        }
        New-Item -ItemType SymbolicLink -Path $DestPath -Target $SourcePath -Force | Out-Null
    } else {
        Ensure-Directory $DestPath
        Copy-Item -Path "$SourcePath\*" -Destination $DestPath -Recurse -Force
    }

    $SkillCount = (Get-ChildItem -Path $SourcePath -Recurse -File).Count
    Write-Host "  skills ($SkillCount files)" -ForegroundColor Green
}

# WHY pinned to a commit SHA, not left tracking the remote's default branch
# (F-05, security audit 2026-07-12 -- same reasoning as install.sh's
# LAST30DAYS_PINNED_SHA, kept in sync with it): without a pin, the opt-in
# flag can silently pull DIFFERENT upstream code on every future install,
# with zero re-review, even though the user only consented once. To bump:
# verify the new SHA is a real, reviewed commit (see install.sh's WHY
# comment for the verification method), update both constants together.
$Last30DaysPinnedSha = "4bbfee40553d0eb4a25583834335449607c6bea3"

# WHY: parity with install.sh — last30days is an external git-clone skill,
# not a local extension directory. Without this, Windows installs miss it.
# WHY gated on -AllowExternalSkills (F-05): install.sh has both a SHA pin
# AND an opt-in gate for this exact clone (HIGH finding, external audit
# 2026-07-07); install.ps1 previously had neither, and was the one path
# CI's windows-install job actually exercised on every run.
function Install-ExternalSkills {
    param([switch]$AllowExternalSkills)

    if (-not $AllowExternalSkills) {
        Write-Host "  Skipping last30days (external, unpinned clone) - pass -AllowExternalSkills to include it" -ForegroundColor DarkGray
        return
    }

    $Target = Join-Path $ClaudeDir "skills\last30days"
    if (Test-Path $Target) {
        Write-Host "  last30days already installed" -ForegroundColor DarkGray
        return
    }
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
        Write-Host "  git not found - skip last30days" -ForegroundColor Yellow
        return
    }
    Write-Host "  Cloning last30days-skill (pinned to $Last30DaysPinnedSha)..." -ForegroundColor White
    git clone https://github.com/mvanhorn/last30days-skill.git $Target 2>$null
    if ($LASTEXITCODE -eq 0) {
        git -C $Target checkout --quiet $Last30DaysPinnedSha 2>$null
        if ($LASTEXITCODE -eq 0) {
            Write-Host "  last30days installed (pinned to $Last30DaysPinnedSha)" -ForegroundColor Green
        } else {
            # WHY fail-closed, not fail-open (F-08, external audit 2026-07-15):
            # parity with install.sh -- falling through to unpinned HEAD defeats
            # the pin entirely. Remove the clone instead of running unreviewed code.
            Write-Host "  last30days checkout of pinned commit failed -- removing clone (refusing to run unpinned, unreviewed code)" -ForegroundColor Yellow
            Remove-Item -Recurse -Force $Target -ErrorAction SilentlyContinue
        }
    } else {
        Write-Host "  Failed to clone last30days (network?)" -ForegroundColor Yellow
    }
}

function Install-MemoryTemplates {
    # WHY: Join-Path with 3+ args requires PowerShell 7+. Use nested calls for PS 5.1 compat.
    $TemplatesPath = Join-Path (Join-Path $ScriptDir "memory") "templates"
    if (-not (Test-Path $TemplatesPath)) {
        return
    }

    $MemoryDir = Join-Path $ClaudeDir "memory"
    Ensure-Directory $MemoryDir
    Ensure-Directory (Join-Path $MemoryDir "projects")

    $Count = 0
    foreach ($Template in Get-ChildItem -Path $TemplatesPath -Filter "*.template.md" -File) {
        $TargetName = $Template.BaseName -replace "\.template$", ""
        $TargetPath = Join-Path $MemoryDir "$TargetName.md"
        Copy-Item -Path $Template.FullName -Destination $TargetPath -Force
        $Count += 1
    }

    Write-Host "  memory/templates -> memory ($Count files)" -ForegroundColor Green
}

# Every file settings.json runs, then settings.json itself.
# WHY (found 2026-12-01): hooks/lib was never copied, so the hooks that import it crashed, and
# redact.py was wired by the standard profile and -Target hooks without being installed. With
# onFailure: "block" those crashes block each call. The library goes first, the wiring last.
function Install-HookFiles {
    Install-Files "hooks\lib" "hooks\lib" "*.py"
    Install-Files "hooks" "hooks" "*.py"
    Install-FlatFile "hooks\statusline.py" "statusline.py"
    Install-Files "scripts" "scripts" "redact.py"
    Install-TemplatedFile "hooks\settings.json" "settings.json"
}

# -Target: install only a single component and exit
if ($Target) {
    switch ($Target) {
        "skills"  { Write-Host "Installing skills..." -ForegroundColor White; Install-Skills }
        "rules"   { Write-Host "Installing rules..." -ForegroundColor White; Install-Files "rules" "rules" "*.md" }
        "hooks"   {
            Write-Host "Installing hooks..." -ForegroundColor White
            Install-HookFiles
        }
        "agents"  { Write-Host "Installing agents..." -ForegroundColor White; Install-Files "agents" "agents" "*.md"; Show-RetiredAgents }
        "scripts" { Write-Host "Installing scripts..." -ForegroundColor White; Install-Files "scripts" "scripts" "*.py" }
        "memory"  { Write-Host "Installing memory templates..." -ForegroundColor White; Install-MemoryTemplates }
    }
    Write-Host "`nTarget '$Target' install complete." -ForegroundColor Green
    exit 0
}

Write-Host "Installing CLAUDE.md..." -ForegroundColor White
Install-TemplatedFile "claude-md\CLAUDE.md" "CLAUDE.md"

Write-Host "Installing core rules..." -ForegroundColor White
Install-Files "rules" "rules" "integrity.md"
Install-Files "rules" "rules" "security.md"

if ($InstallProfile -eq "minimal") {
    Write-Host "`nMinimal install complete." -ForegroundColor Green
    exit 0
}

Write-Host "Installing rules..." -ForegroundColor White
Install-Files "rules" "rules" "*.md"

Write-Host "Installing hooks..." -ForegroundColor White
Install-HookFiles

# WHY: learning hooks WRITE to memory\. Without the dir + anchor files the
# writes fail silently and the learning loop never closes. Seed idempotently.
#
# WHY canonical, not _auto\ (fixed 2026-07-29): this used to seed
# memory\_auto\{patterns,learning_log}.md, the legacy path. patterns.md,
# playbook.md, learning_log.md, and decisions.md are all documented canonical
# at memory\<name>.md (rules/memory-protocol.md) and the hooks that read/write
# them were fixed to check canonical first (PR #242, #243) -- seeding the
# legacy path here would have quietly re-created the exact split those PRs
# closed, on every fresh install.
Write-Host "Seeding learning memory..." -ForegroundColor White
$MemorySeedDir = Join-Path $ClaudeDir "memory"
Ensure-Directory $MemorySeedDir
$PatternsFile = Join-Path $MemorySeedDir "patterns.md"
if (-not (Test-Path $PatternsFile)) {
    @"
# Patterns — accumulated lessons

> Auto-filled by pattern_extractor.py after ``fix:`` commits. Read back at session start.
> Tags: [AVOID] = anti-pattern, [REPEAT] = proven approach, [x N] = recurrence counter.

## Debugging and Fixes

## Architecture Decisions
"@ | Set-Content -Path $PatternsFile -Encoding UTF8
    Write-Host "  seeded memory\patterns.md" -ForegroundColor Green
}
$LogFile = Join-Path $MemorySeedDir "learning_log.md"
if (-not (Test-Path $LogFile)) {
    @"
# Learning Log

> Auto-filled by learning_tracker.py. Read at session start.

## Machine Log
"@ | Set-Content -Path $LogFile -Encoding UTF8
    Write-Host "  seeded memory\learning_log.md" -ForegroundColor Green
}

Write-Host "Installing skills..." -ForegroundColor White
Install-Skills

Write-Host "Installing agents..." -ForegroundColor White
Install-Files "agents" "agents" "*.md"
Show-RetiredAgents

if ($InstallProfile -eq "standard") {
    Write-Host "`nStandard install complete." -ForegroundColor Green
    exit 0
}

Write-Host "Installing scripts..." -ForegroundColor White
Install-Files "scripts" "scripts" "*.py"

Write-Host "Installing MCP profiles..." -ForegroundColor White
Install-Files "mcp-profiles" "mcp-profiles" "*"

Write-Host "Installing memory templates..." -ForegroundColor White
Install-MemoryTemplates

Write-Host "Installing external skills..." -ForegroundColor White
Install-ExternalSkills -AllowExternalSkills:$AllowExternalSkills

New-Item -ItemType File -Path (Join-Path $ClaudeDir ".first-run") -Force | Out-Null

# WHY: warn if git identity is unset — otherwise agent commits get a placeholder author.
$GitEmail = ""
try { $GitEmail = (git config --global user.email) 2>$null } catch {}
if ([string]::IsNullOrWhiteSpace($GitEmail) -or $GitEmail -match 'your_email|placeholder|example\.com|почт') {
    Write-Host "`n! git identity not set — agent commits here would get a placeholder author." -ForegroundColor Yellow
    Write-Host '  Fix once:  git config --global user.email "you@example.com"' -ForegroundColor Yellow
    Write-Host '             git config --global user.name  "Your Name"' -ForegroundColor Yellow
}

Write-Host "`nFull install complete." -ForegroundColor Green
Write-Host "Run 'claude' to start using the configuration." -ForegroundColor Cyan
