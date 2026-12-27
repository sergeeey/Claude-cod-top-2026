#!/bin/bash
# Claude Code Config Installer v11.1
# Interactive installer with backup, conflict resolution, 3 profiles, and --link mode.
# Usage: bash install.sh [OPTIONS] [minimal|standard|full]

set -e

CLAUDE_DIR="$HOME/.claude"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
LINK_MODE=false
NON_INTERACTIVE=false
DRY_RUN=false
CUSTOM_TARGET=false
SYNC_GLOBAL_SKILLS=false
ALLOW_EXTERNAL_SKILLS=false
FORCE_REPLACE=false

# Validate CLAUDE_HOOKS_PYTHON_FLAGS (optional extra interpreter flags for every hook command).
# Prints the accepted value; returns 1 if it must be ignored. Unset or empty is fine (prints nothing).
# WHY a token allowlist and not a character class (independent review, 2026-10-13): the value
# lands between `python` and the hook script, so a flag such as -c, -m, -I or -x changes WHICH
# code runs (-cpass turns every hook, security hooks included, into a silent no-op) even though
# it contains only harmless characters. -S (no site/.pth processing) is the only flag that was
# measured and shown not to change hook output; -s and -B are the harmless neighbours.
validate_hook_python_flags() {
    local raw="${CLAUDE_HOOKS_PYTHON_FLAGS:-}" tok seen=" "
    local -a toks
    [ -z "$raw" ] && return 0
    case "$raw" in
        *[$'\n\r\t']*|" "*|*" ") return 1 ;;
    esac
    IFS=' ' read -r -a toks <<< "$raw"
    # at most 3 tokens (there are only 3 distinct allowed ones) and no repeats
    [ "${#toks[@]}" -gt 0 ] && [ "${#toks[@]}" -le 3 ] || return 1
    [ "${toks[*]}" = "$raw" ] || return 1
    for tok in "${toks[@]}"; do
        case "$tok" in
            -S|-s|-B) ;;
            *) return 1 ;;
        esac
        case "$seen" in
            *" $tok "*) return 1 ;;
        esac
        seen="$seen$tok "
    done
    printf '%s' "$raw"
}

# --- Parse CLI arguments ---
for arg in "$@"; do
    case "$arg" in
        --check-hook-python-flags)
            if flags_ok="$(validate_hook_python_flags)"; then
                echo "OK:${flags_ok}"
                exit 0
            fi
            echo "REJECTED"
            exit 1
            ;;
        --link) LINK_MODE=true ;;
        --non-interactive|--yes|-y) NON_INTERACTIVE=true ;;
        --dry-run) DRY_RUN=true ;;
        --profile=*)
            CLI_PROFILE="${arg#--profile=}"
            # an empty value (an unset variable) must not fall back to a default profile
            if [ -z "$CLI_PROFILE" ]; then
                echo "install.sh: --profile= needs a value: minimal, standard or full. Nothing was installed." >&2
                exit 2
            fi
            ;;
        --target=*)
            CLAUDE_DIR="${arg#--target=}"
            CUSTOM_TARGET=true
            # an empty value (an unset variable) installed into the root of the file system
            if [ -z "$CLAUDE_DIR" ]; then
                echo "install.sh: --target= needs a folder. Nothing was installed." >&2
                exit 2
            fi
            ;;
        --sync-global-skills) SYNC_GLOBAL_SKILLS=true ;;
        --allow-external-skills) ALLOW_EXTERNAL_SKILLS=true ;;
        --force-replace) FORCE_REPLACE=true ;;
        minimal|standard|full|1|2|3) CLI_PROFILE="$arg" ;;
        --help|-h)
            echo "Usage: bash install.sh [OPTIONS] [minimal|standard|full]"
            echo ""
            echo "Options:"
            echo "  --link                 Symlinks instead of copies (auto-update via git pull)"
            echo "  --non-interactive      Skip all prompts, use defaults"
            echo "  --yes, -y              Alias for --non-interactive"
            echo "  --dry-run              Preview every file operation; write/copy/link/clone nothing"
            echo "  --profile=PROFILE      Set profile: minimal, standard, or full"
            echo "  --target=DIR           Install to DIR instead of ~/.claude"
            echo "  --sync-global-skills   Also sync extension skills to ~/.claude/skills (flat)"
            echo "                         (default: on for a normal install; off when --target is set,"
            echo "                         unless this flag is passed explicitly — an isolated"
            echo "                         --target run should never write to the real ~/.claude)"
            echo "  --allow-external-skills  Also clone the last30days-skill from an external, unpinned"
            echo "                         GitHub repo (mvanhorn/last30days-skill) during a"
            echo "                         --non-interactive or full install. Off by default (security"
            echo "                         audit finding, 2026-07-07): a non-interactive install was"
            echo "                         silently cloning unpinned third-party code with no commit"
            echo "                         verification. Interactive installs can still opt in by"
            echo "                         picking last30days's number explicitly from the menu."
            echo "  --force-replace        Let --non-interactive REPLACE an existing, differing"
            echo "                         CLAUDE.md/settings.json instead of skipping it. Off by"
            echo "                         default (external audit finding, 2026-09-02): without this"
            echo "                         flag, --non-interactive used to default every file conflict"
            echo "                         to 'replace' (backed up, not merged) with no prompt --"
            echo "                         silently overwriting a customized live config on a re-run."
            echo "                         A fresh install (no existing file) is unaffected either way."
            echo ""
            echo "Profiles:"
            echo "  minimal   CLAUDE.md + integrity.md + security.md"
            echo "  standard  minimal + all rules + hooks + skills + agents"
            echo "  full      standard + MCP profiles + PII redaction + memory"
            echo ""
            echo "Examples:"
            echo "  bash install.sh --profile=full --non-interactive"
            echo "  bash install.sh --link full"
            echo "  bash install.sh --target=/opt/claude-config minimal"
            echo "  bash install.sh --target=/tmp/test-install --sync-global-skills standard"
            exit 0
            ;;
        # WHY fail-closed and not "(ignored)" (2026-09-11, external audit):
        # this script accepts security- and deployment-relevant flags --
        # --allow-external-skills, --force-replace, --target, --link. Silently
        # ignoring an unrecognised one means a TYPO in such a flag installs
        # something other than what the operator asked for, with a one-line
        # notice scrolling past in a long install log. Fail-open is the wrong
        # default for an installer that lays down a permission policy.
        #
        # Safe to reject here: this loop runs before anything is written, and
        # the positional profile names are already matched above
        # (minimal|standard|full|1|2|3), so a valid invocation never reaches
        # this branch. Exit 2 distinguishes "bad invocation" from 1, which
        # this script uses for runtime failures.
        *)
            echo "install.sh: unknown argument: $arg" >&2
            echo "Run 'bash install.sh --help' for supported flags." >&2
            echo "Nothing was installed." >&2
            exit 2
            ;;
    esac
done

# One absolute spelling of the installation path.
if [[ "$OSTYPE" == "msys" || "$OSTYPE" == "cygwin" ]]; then
    CLAUDE_DIR="${CLAUDE_DIR//\\//}"
fi
case "$CLAUDE_DIR" in
    /* | [A-Za-z]:/* | [A-Za-z]:) ;;
    .) CLAUDE_DIR="$PWD" ;;
    # WHY (sweep 2026-11-29): a relative target was written into the hook commands as it was,
    # so from another working directory they named other files or none
    *) CLAUDE_DIR="${PWD%/}/${CLAUDE_DIR#./}" ;;
esac
# ".." can lead anywhere, the root included, whatever the spelling looks like
case "/$CLAUDE_DIR/" in
    */../*)
        echo "install.sh: --target must not contain '..': $CLAUDE_DIR. Nothing was installed." >&2
        exit 2
        ;;
esac
while [[ "$CLAUDE_DIR" != / ]]; do
    case "$CLAUDE_DIR" in
        */) CLAUDE_DIR="${CLAUDE_DIR%/}" ;;
        */.) CLAUDE_DIR="${CLAUDE_DIR%.}" ;;
        *) break ;;
    esac
done
ROOT_TARGET=false
case "$CLAUDE_DIR" in
    / | [A-Za-z]:) ROOT_TARGET=true ;;
    # Git Bash spells a drive root /c
    /[A-Za-z] | /cygdrive/[A-Za-z])
        if [[ "$OSTYPE" == "msys" || "$OSTYPE" == "cygwin" ]]; then ROOT_TARGET=true; fi
        ;;
esac
if [ "$ROOT_TARGET" = true ]; then
    echo "install.sh: the target is the root of a file system: $CLAUDE_DIR. Nothing was installed." >&2
    exit 2
fi

GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m'

INSTALLED_FILES=0
SKIPPED_FILES=0
BACKED_UP_FILES=0

log()  { echo -e "${GREEN}[OK]${NC} $1"; }
warn() { echo -e "${YELLOW}[!]${NC} $1" >&2; }
err()  { echo -e "${RED}[ERR]${NC} $1" >&2; exit 1; }
info() { echo -e "${CYAN}[i]${NC} $1" >&2; }

# --- Dry-run wrapper for command-form mutations ---
# WHY: --dry-run must preview without touching the filesystem. Routing raw
# cp/cp-r/git-clone/touch through this prints the command instead of running it.
# File-installing HELPERS (safe_copy*, safe_link*, backup_file, seed_*) are
# guarded separately at function entry. Top-level `mkdir -p` calls route
# through _run too, so --dry-run is truly zero-touch (creates no dirs either).
_run() {
    if [ "$DRY_RUN" = true ]; then
        echo -e "${CYAN}[dry-run]${NC} would run: $*" >&2
    else
        "$@"
    fi
}

# --- Ask user with default (respects --non-interactive) ---
ask() {
    local prompt="$1"
    local default="$2"
    # the answer when the input is closed and nothing was typed; the default unless given
    local closed="${3:-$2}"
    if [ "$NON_INTERACTIVE" = true ]; then
        echo "$default"
        return
    fi
    local result=""
    echo -ne "${BOLD}$prompt${NC} [$default]: " >&2
    # WHY (acceptance 2026-11-29): a closed input is nobody answering, not Enter. `read` fails on
    # it, and also on a last line without a newline, which is an answer.
    if ! read -r result && [ -z "$result" ]; then
        echo "" >&2
        [ "$closed" = "$default" ] || warn "No answer: the input is closed. Taking '$closed'."
        echo "$closed"
        return 0
    fi
    echo "${result:-$default}"
}

# True when no file, folder or link (dangling ones included) is at the path.
nothing_at() {
    [ ! -e "$1" ] && [ ! -L "$1" ]
}

# --- Say so when a protective file is replaced ---
# WHY (acceptance of 1646c55): an explicit replacement dropped a stricter permission policy
# without a word. Repeated in the summary, where it does not scroll away.
REPLACED_PROTECTION=()
is_protective() {
    case "$(basename "$1")" in
        permission_policy.py | input_guard.py | agent_tool_scope_guard.py | redact.py | settings.json) ;;
        *) return 1 ;;
    esac
}

note_replaced_protection() {
    is_protective "$1" || return 0
    local kept="a backup copy is beside it"
    if [ -L "$1" ]; then
        kept="it was a link; the link is gone, its target is untouched"
    elif [ ! -f "$1" ]; then
        return 0
    fi
    local note
    note="SECURITY: replaced $(basename "$1"), which differed from this release ($kept). It may have blocked or asked where the new one does not."
    warn "$note"
    REPLACED_PROTECTION+=("$note")
}

# A kept link to a missing file leaves settings.json calling a hook that cannot run.
note_missing_protection() {
    is_protective "$1" && [ -L "$1" ] && [ ! -e "$1" ] || return 0
    local note
    note="SECURITY: $(basename "$1") is a link to a missing file and was kept. If settings.json calls it, those calls are blocked until the link is fixed."
    warn "$note"
    REPLACED_PROTECTION+=("$note")
}

# A kept settings.json that differs from this release may not call the hooks installed beside it.
# WHY (final-delivery check 2026-12-06): the run printed "Skipped: settings.json" and then
# "Installation complete!", so a user could finish with hook files that protect nothing.
# Two texts, because a differing file is not always an unwired one: an older install of this
# project, or a deliberate edit, still calls hooks. "Protect nothing" is said only when the kept
# file names no hook script at all (found in review, 2026-12-06).
note_unwired_hooks() {
    [ "$(basename "$1")" = "settings.json" ] && [ -f "$1" ] || return 0
    cmp -s "$1" "$2" && return 0
    local note
    if grep -qE 'hooks[/\\]+[A-Za-z0-9_]+\.py' "$1" 2>/dev/null; then
        note="WARNING: your settings.json differs from this release and was kept. It calls some hooks, but hooks added or changed in this release may not be wired. Compare it with hooks/settings.json, or run again with --force-replace (it leaves a copy of your file beside the new one)."
    else
        note="WARNING: your settings.json differs from this release and was kept. It calls none of the hook scripts that were installed, so they protect nothing. To wire them, run again with --force-replace (it leaves a copy of your file beside the new one)."
    fi
    warn "$note"
    REPLACED_PROTECTION+=("$note")
}

# --- Handle file conflict ---
# Returns: "replace", "skip", or "merge" (merge only for specific files)
handle_conflict() {
    local file="$1"
    local supports_merge="$2"
    local candidate="${3:-}"

    # WHY (acceptance of 1646c55): a link whose target is missing counted as "no file" and was
    # replaced. It is the owner's own arrangement and has no content to back up.
    if [ -L "$file" ] && [ ! -e "$file" ]; then
        warn "$file is a link to a missing file: it is kept, also under --force-replace. To install this file, remove the link (the link, not its target) and run again."
        echo "skip"
        return
    fi

    if [ ! -f "$file" ]; then
        echo "replace"
        return
    fi

    # WHY: don't prompt or back up when the incoming content is byte-identical
    # to what's already there — this was firing on every fresh `standard`
    # install because install_minimal + install_rules both write
    # rules/integrity.md and rules/security.md from the same source, creating
    # a pointless backup of an unchanged file on install #1.
    if [ -n "$candidate" ] && cmp -s "$candidate" "$file" 2>/dev/null; then
        echo "skip"
        return
    fi

    # WHY this default split (external audit finding, 2026-09-02): --non-interactive
    # used to fall through to ask()'s unconditional "r" (replace) default here, so a
    # real conflict (existing file, genuinely different content) was silently REPLACED
    # -- backed up, not merged -- on every non-interactive re-run, with no prompt ever
    # shown. Reproduced directly: a customized ~/.claude/CLAUDE.md or settings.json
    # would be clobbered by `install.sh --non-interactive` the moment its content
    # differs even slightly from the template. A fresh install (no existing file,
    # handled above) or byte-identical content (also handled above) is unaffected --
    # this only changes behavior when there is a REAL conflict to resolve. Opt into
    # the old behavior explicitly with --force-replace; the safe default is now to
    # leave the user's existing, customized file alone.
    local non_interactive_default="r"
    if [ "$NON_INTERACTIVE" = true ] && [ "$FORCE_REPLACE" != true ]; then
        non_interactive_default="s"
    fi

    echo "" >&2
    warn "File exists: $file"
    if [ "$supports_merge" = "true" ]; then
        echo "  [r] Replace (backup existing file)" >&2
        echo "  [m] Merge (add our rules to existing)" >&2
        echo "  [s] Skip (keep existing)" >&2
        local choice
        choice=$(ask "Choice" "$non_interactive_default" s)
    else
        echo "  [r] Replace (backup existing file)" >&2
        echo "  [s] Skip (keep existing)" >&2
        local choice
        choice=$(ask "Choice" "$non_interactive_default" s)
    fi

    case "$choice" in
        r|R) echo "replace" ;;
        m|M)
            # WHY (review 2026-11-29): "m" where merging is not offered appended text to
            # settings.json or a hook, which then no longer loaded
            if [ "$supports_merge" = "true" ]; then
                echo "merge"
            else
                warn "Merge is not offered for $file: keeping the existing file"
                echo "skip"
            fi
            ;;
        s|S) echo "skip" ;;
        # WHY (acceptance 2026-11-27): an answer that is not one of the offered letters replaced
        # the user's file; an unclear answer keeps it.
        *)   warn "Unknown choice '$choice': keeping the existing file"; echo "skip" ;;
    esac
}

# --- Backup a single file ---
backup_file() {
    local file="$1"
    [ "$DRY_RUN" = true ] && { [ -f "$file" ] && info "[dry-run] would back up: $file"; return 0; }
    if [ -f "$file" ]; then
        local backup="${file}.backup.$(date +%Y%m%d_%H%M%S)"
        cp "$file" "$backup"
        BACKED_UP_FILES=$((BACKED_UP_FILES + 1))
        info "Backup: $backup"
    fi
}

# --- Create symlink (--link mode) ---
safe_link() {
    local src="$1"
    local dst="$2"
    [ "$DRY_RUN" = true ] && { info "[dry-run] would link: $dst -> $src"; return 0; }

    # Resolve absolute path for symlink target
    local abs_src
    abs_src="$(cd "$(dirname "$src")" && pwd)/$(basename "$src")"

    if [ -L "$dst" ]; then
        # Already a symlink — update if target differs
        local current_target
        current_target="$(readlink "$dst" 2>/dev/null || true)"
        if [ "$current_target" = "$abs_src" ]; then
            info "Link OK: $(basename "$dst")"
            SKIPPED_FILES=$((SKIPPED_FILES + 1))
            return
        fi
        cmp -s "$abs_src" "$dst" 2>/dev/null || note_replaced_protection "$dst"
        rm "$dst"
    elif [ -d "$dst" ]; then
        err "Cannot link file: $dst is a directory. Remove it manually."
    elif [ -f "$dst" ]; then
        cmp -s "$abs_src" "$dst" 2>/dev/null || note_replaced_protection "$dst"
        backup_file "$dst"
        rm "$dst"
    fi

    ln -s "$abs_src" "$dst"
    INSTALLED_FILES=$((INSTALLED_FILES + 1))
    log "Linked: $(basename "$dst") → $(basename "$(dirname "$abs_src")")/$(basename "$abs_src")"
}

# --- Safe copy: handles conflicts ---
safe_copy() {
    local src="$1"
    local dst="$2"
    local supports_merge="${3:-false}"
    [ "$DRY_RUN" = true ] && { info "[dry-run] would install: $dst"; return 0; }

    # --link mode: symlink instead of copy
    if [ "$LINK_MODE" = true ]; then
        safe_link "$src" "$dst"
        return
    fi

    local action
    action=$(handle_conflict "$dst" "$supports_merge" "$src")

    case "$action" in
        replace)
            note_replaced_protection "$dst"
            backup_file "$dst"
            cp "$src" "$dst"
            INSTALLED_FILES=$((INSTALLED_FILES + 1))
            log "Installed: $(basename "$dst")"
            ;;
        merge)
            backup_file "$dst"
            echo "" >> "$dst"
            echo "# --- Merged from claude-code-config $(date +%Y-%m-%d) ---" >> "$dst"
            cat "$src" >> "$dst"
            INSTALLED_FILES=$((INSTALLED_FILES + 1))
            log "Merged: $(basename "$dst")"
            ;;
        skip)
            note_missing_protection "$dst"
            SKIPPED_FILES=$((SKIPPED_FILES + 1))
            info "Skipped: $(basename "$dst")"
            ;;
    esac
}

# --- Safe copy of a whole folder: every file through safe_copy ---
# WHY (found 2026-12-01): `cp -r` overwrote the owner's skill files with no prompt and no backup.
safe_copy_tree() {
    local src_dir="$1"
    local dst_dir="$2"
    local src_file rel
    # WHY fd 3 (acceptance 2026-11-27): a file list on stdin is read by the conflict prompt, so
    # "skip" is ignored and the next file is never installed.
    while IFS= read -r -u 3 src_file; do
        rel="${src_file#"$src_dir"/}"
        [ "$DRY_RUN" = true ] || mkdir -p "$(dirname "$dst_dir/$rel")"
        safe_copy "$src_file" "$dst_dir/$rel"
    done 3< <(find "$src_dir" -type f ! -path '*/__pycache__/*' | sort)
}

# --- Safe copy directory: new files only or with conflict resolution ---
safe_copy_dir() {
    local src_dir="$1"
    local dst_dir="$2"
    local pattern="${3:-*}"
    [ "$DRY_RUN" = true ] && { info "[dry-run] would install dir: $src_dir -> $dst_dir ($pattern)"; return 0; }

    mkdir -p "$dst_dir"
    for src_file in "$src_dir"/$pattern; do
        [ -f "$src_file" ] || continue
        local basename
        basename=$(basename "$src_file")
        safe_copy "$src_file" "$dst_dir/$basename"
    done
}

render_template_file() {
    local src="$1"
    local dst="$2"
    local real_home="$HOME"
    local real_claude="$CLAUDE_DIR"
    local real_python="python"
    local hook_flags=""

    if [[ "$OSTYPE" == "msys" || "$OSTYPE" == "cygwin" ]]; then
        real_home="$(cygpath -m "$HOME" 2>/dev/null || echo "$HOME")"
        real_claude="$(cygpath -m "$CLAUDE_DIR" 2>/dev/null || echo "$CLAUDE_DIR")"
    fi

    if [ -n "$PYTHON_CMD" ]; then
        if [[ "$OSTYPE" == "msys" || "$OSTYPE" == "cygwin" ]]; then
            real_python="$(cygpath -m "$(command -v "$PYTHON_CMD" 2>/dev/null || echo "$PYTHON_CMD")")"
        else
            real_python="$(command -v "$PYTHON_CMD" 2>/dev/null || echo "$PYTHON_CMD")"
        fi
        # Hook commands are not quoted: resolve a spaced interpreter path through PATH instead.
        [[ "$real_python" == *" "* ]] && real_python="$PYTHON_CMD"
    fi

    # Optional interpreter flags for every hook command, e.g. CLAUDE_HOOKS_PYTHON_FLAGS=-S
    # (skips site-packages and .pth processing; measured -20% CPU per hook on a machine
    # with several .pth files, see docs/perf/REPORT.md). Off by default. Only the exact
    # tokens -S, -s and -B are accepted (see validate_hook_python_flags).
    if [ -n "${CLAUDE_HOOKS_PYTHON_FLAGS:-}" ]; then
        if hook_flags="$(validate_hook_python_flags)"; then
            real_python="$real_python $hook_flags"
        else
            echo "  WARNING: CLAUDE_HOOKS_PYTHON_FLAGS ignored (allowed: -S, -s, -B separated by single spaces)" >&2
        fi
    fi

    if [ -n "$PYTHON_CMD" ]; then
        "$PYTHON_CMD" -c "
import sys
content = open(sys.argv[1], 'r', encoding='utf-8').read()
content = content.replace('__USER_HOME__', sys.argv[3])
content = content.replace('__CLAUDE_HOME__', sys.argv[4])
content = content.replace('__PYTHON_CMD__', sys.argv[5])
open(sys.argv[2], 'w', encoding='utf-8').write(content)
" "$src" "$dst" "$real_home" "$real_claude" "$real_python"
    else
        sed \
            -e "s|__USER_HOME__|$real_home|g" \
            -e "s|__CLAUDE_HOME__|$real_claude|g" \
            -e "s|__PYTHON_CMD__|$real_python|g" \
            "$src" > "$dst"
    fi
}

safe_copy_template() {
    local src="$1"
    local dst="$2"
    local supports_merge="${3:-false}"
    local action
    local tmp

    # WHY: JSON files cannot be merged by appending text — that produces invalid JSON.
    # Force supports_merge=false for .json so handle_conflict never offers the merge option.
    case "$dst" in *.json) supports_merge="false" ;; esac

    [ "$DRY_RUN" = true ] && { info "[dry-run] would install (templated): $dst"; return 0; }

    tmp="$(mktemp)"
    render_template_file "$src" "$tmp"
    action=$(handle_conflict "$dst" "$supports_merge" "$tmp")

    case "$action" in
        replace)
            note_replaced_protection "$dst"
            backup_file "$dst"
            [ -L "$dst" ] && rm "$dst"
            cp "$tmp" "$dst"
            INSTALLED_FILES=$((INSTALLED_FILES + 1))
            log "Installed: $(basename "$dst")"
            ;;
        merge)
            backup_file "$dst"
            echo "" >> "$dst"
            echo "# --- Merged from claude-code-config $(date +%Y-%m-%d) ---" >> "$dst"
            cat "$tmp" >> "$dst"
            INSTALLED_FILES=$((INSTALLED_FILES + 1))
            log "Merged: $(basename "$dst")"
            ;;
        skip)
            note_missing_protection "$dst"
            note_unwired_hooks "$dst" "$tmp"
            SKIPPED_FILES=$((SKIPPED_FILES + 1))
            info "Skipped: $(basename "$dst")"
            ;;
    esac

    rm -f "$tmp"
}

# --- Layer 1: Core (CLAUDE.md + integrity + security) ---
install_minimal() {
    info "Installing: CLAUDE.md + integrity.md + security.md"
    _run mkdir -p "$CLAUDE_DIR/rules"

    safe_copy_template "$SCRIPT_DIR/claude-md/CLAUDE.md" "$CLAUDE_DIR/CLAUDE.md" "true"
    safe_copy "$SCRIPT_DIR/rules/integrity.md" "$CLAUDE_DIR/rules/integrity.md"
    safe_copy "$SCRIPT_DIR/rules/security.md" "$CLAUDE_DIR/rules/security.md"
}

# --- Layer 2: All rules ---
install_rules() {
    info "Installing: all rules"
    _run mkdir -p "$CLAUDE_DIR/rules"
    safe_copy_dir "$SCRIPT_DIR/rules" "$CLAUDE_DIR/rules" "*.md"
    # WHY an explicit second call: safe_copy_dir globs "$src_dir"/$pattern and
    # skips non-files, so it is FLAT -- rules/pearl_registry/INDEX.md would be
    # shipped in the repo but never land on a clean install, which is exactly
    # the "in the repo but not in the distribution" gap this directory was
    # added to close (2026-09-09). Named explicitly rather than made recursive:
    # rules/ has one nested directory today, and a blanket recursive copy would
    # also sweep in stray runtime junk (a live install already grew a
    # rules/pearl_registry/.claude/state/ directory from a hook that ran with
    # that cwd).
    if [ -d "$SCRIPT_DIR/rules/pearl_registry" ]; then
        _run mkdir -p "$CLAUDE_DIR/rules/pearl_registry"
        safe_copy_dir "$SCRIPT_DIR/rules/pearl_registry" "$CLAUDE_DIR/rules/pearl_registry" "*.md"
    fi
}

# --- Layer 3: Hooks ---
install_hooks() {
    info "Installing: hooks (scripts + statusline)"
    _run mkdir -p "$CLAUDE_DIR/hooks"
    safe_copy_dir "$SCRIPT_DIR/hooks" "$CLAUDE_DIR/hooks" "*.py"
    # WHY: safe_copy_dir copies only the top level, but 76 hooks import the
    # shared helpers as `from lib.<module> import ...`. Without hooks/lib/
    # they fail with ModuleNotFoundError on a clean install (found 2026-10-23).
    safe_copy_dir "$SCRIPT_DIR/hooks/lib" "$CLAUDE_DIR/hooks/lib" "*.py"
    # WHY: statusline.py lives at $HOME/.claude/statusline.py (not in hooks/)
    # because settings.json statusLine.command references it at that path
    safe_copy "$SCRIPT_DIR/hooks/statusline.py" "$CLAUDE_DIR/statusline.py"
    safe_copy_template "$SCRIPT_DIR/hooks/settings.json" "$CLAUDE_DIR/settings.json" "true"
    seed_learning_memory
}

# WHY: the learning hooks (pattern_extractor, ace_reflector, learning_tracker)
# WRITE to ~/.claude/memory/. Without that dir + seeded anchor files the
# writes fail silently and the learning loop never closes (this exact gap scored
# the system 2/10 on a maturity audit). Seed once, idempotently — never clobber
# real accumulated lessons on re-install.
#
# WHY canonical, not _auto/ (fixed 2026-07-29): this used to seed
# memory/_auto/{patterns,learning_log}.md, the legacy path. patterns.md,
# playbook.md, learning_log.md, and decisions.md are all documented canonical
# at memory/<name>.md (rules/memory-protocol.md) and the hooks that read/write
# them were fixed to check canonical first (PR #242, #243) -- seeding the
# legacy path here would have quietly re-created the exact split those PRs
# closed, on every fresh install.
seed_learning_memory() {
    local memory_dir="$CLAUDE_DIR/memory"
    [ "$DRY_RUN" = true ] && { info "[dry-run] would seed: $memory_dir/{patterns,learning_log}.md"; return 0; }
    mkdir -p "$memory_dir"
    if nothing_at "$memory_dir/patterns.md"; then
        cat > "$memory_dir/patterns.md" <<'PATTERNS_EOF'
# Patterns — accumulated lessons

> Auto-filled by pattern_extractor.py after `fix:` commits. Read back at session start.
> Tags: [AVOID] = anti-pattern, [REPEAT] = proven approach, [×N] = recurrence counter.
> Rule: [×3] and above = hard rule, treat as law.

## Debugging and Fixes

## Architecture Decisions
PATTERNS_EOF
        log "Seeded memory/patterns.md"
    fi
    if nothing_at "$memory_dir/learning_log.md"; then
        cat > "$memory_dir/learning_log.md" <<'LOG_EOF'
# Learning Log

> Auto-filled by learning_tracker.py. Read at session start (session_start.py).

## Machine Log
LOG_EOF
        log "Seeded memory/learning_log.md"
    fi
}

# --- Layer 4: Scripts ---
install_scripts() {
    info "Installing: PII redaction scripts"
    _run mkdir -p "$CLAUDE_DIR/scripts"
    safe_copy "$SCRIPT_DIR/scripts/redact.py" "$CLAUDE_DIR/scripts/redact.py"
}

# --- Layer 4b: Slash commands ---
# WHY: .claude/commands/*.md (e.g. /evolve-solution, /revive-project) were never
# copied to $CLAUDE_DIR/commands by any profile — the files existed in the repo
# but had zero install path, so they were invisible on every fresh install.
install_commands() {
    # WHY commands/ and NOT .claude/commands/ (fixed 2026-09-11): both trees
    # existed with DIFFERENT content, and this line read the wrong one. The
    # root tree is canonical by every measure checked: last touched 2026-07-01
    # vs 2026-06-30 (the .claude/ copy was frozen at its creation commit),
    # 6398 vs 2005 bytes for evolve-solution and 11188 vs 3421 for
    # revive-project, full frontmatter with triggers and a "NOT for" section
    # where the other had none, and it alone carried release-scout.md.
    #
    # Real cost, measured on the maintainer's own install before the fix:
    # ~/.claude/commands/ held the 2005 B and 3421 B versions, so every
    # session had been running the impoverished variants. release-scout.md was
    # never installed by any path at all.
    #
    # .claude/commands/ is deleted in the same change rather than kept in
    # sync: this repo's root CLAUDE.md already warns that two manifests for
    # one artifact set are "easy to desync", and this is that warning cashed
    # in. tests/test_commands_single_tree.py fails if a second tree returns.
    local src="$SCRIPT_DIR/commands"
    [ -d "$src" ] || return 0
    info "Installing: slash commands"
    _run mkdir -p "$CLAUDE_DIR/commands"
    safe_copy_dir "$src" "$CLAUDE_DIR/commands" "*.md"
}

# --- Link a directory (--link mode): symlink entire dir ---
safe_link_dir() {
    local src_dir="$1"
    local dst_dir="$2"
    [ "$DRY_RUN" = true ] && { info "[dry-run] would link dir: $dst_dir -> $src_dir"; return 0; }

    local abs_src
    abs_src="$(cd "$src_dir" && pwd)"

    if [ -L "$dst_dir" ]; then
        local current_target
        current_target="$(readlink "$dst_dir" 2>/dev/null || true)"
        if [ "$current_target" = "$abs_src" ]; then
            info "Link OK: $(basename "$dst_dir")/"
            SKIPPED_FILES=$((SKIPPED_FILES + 1))
            return
        fi
        rm "$dst_dir"
    elif [ -d "$dst_dir" ]; then
        warn "Directory exists: $dst_dir — linking individual files instead"
        # Fall back to per-file linking
        for src_file in "$src_dir"/*; do
            [ -f "$src_file" ] || continue
            safe_link "$src_file" "$dst_dir/$(basename "$src_file")"
        done
        return
    fi

    ln -s "$abs_src" "$dst_dir"
    INSTALLED_FILES=$((INSTALLED_FILES + 1))
    log "Linked dir: $(basename "$dst_dir")/ → repo"
}

# --- Layer 5a: Core Skills (always installed) ---
install_core_skills() {
    info "Installing: core skills (6 universal skills)"

    if [ "$LINK_MODE" = true ]; then
        # In link mode, symlink each core skill individually
        _run mkdir -p "$CLAUDE_DIR/skills"
        for skill_dir in "$SCRIPT_DIR/skills/core"/*/; do
            [ -d "$skill_dir" ] || continue
            local skill_name
            skill_name=$(basename "$skill_dir")
            safe_link_dir "$skill_dir" "$CLAUDE_DIR/skills/$skill_name"
        done
        for f in "$SCRIPT_DIR/skills/core/"*.md; do
            [ -f "$f" ] || continue
            safe_link "$f" "$CLAUDE_DIR/skills/$(basename "$f")"
        done
        log "Core skills linked"
        return
    fi

    _run mkdir -p "$CLAUDE_DIR/skills"
    for skill_dir in "$SCRIPT_DIR/skills/core"/*/; do
        [ -d "$skill_dir" ] || continue
        local skill_name
        skill_name=$(basename "$skill_dir")
        if [ "$DRY_RUN" = true ]; then
            info "[dry-run] would install core skill: $skill_name"
        else
            safe_copy_tree "${skill_dir%/}" "$CLAUDE_DIR/skills/$skill_name"
        fi
    done
    for f in "$SCRIPT_DIR/skills/core/"*.md; do
        [ -f "$f" ] || continue
        safe_copy "$f" "$CLAUDE_DIR/skills/$(basename "$f")"
    done
    [ "$DRY_RUN" = true ] || log "Core skills installed"
}

# --- Layer 5b: Extension Skills (user picks) ---
install_extension_skills() {
    local extensions_dir="$SCRIPT_DIR/skills/extensions"
    [ -d "$extensions_dir" ] || return

    echo ""
    echo -e "${BOLD}Extension skills (domain-specific, optional):${NC}"
    echo ""

    # Collect available extensions
    local ext_names=()
    local ext_descs=()
    local idx=1

    for skill_dir in "$extensions_dir"/*/; do
        [ -d "$skill_dir" ] || continue
        local name
        name=$(basename "$skill_dir")
        ext_names+=("$name")
        # Extract description from SKILL.md frontmatter
        local desc=""
        if [ -f "$skill_dir/SKILL.md" ]; then
            desc=$(sed -n 's/^description:.*\] *//p' "$skill_dir/SKILL.md" 2>/dev/null | head -1)
        fi
        [ -z "$desc" ] && desc="$name"
        ext_descs+=("$desc")
        echo "  [$idx] $name — $desc"
        idx=$((idx + 1))
    done
    for f in "$extensions_dir/"*.md; do
        [ -f "$f" ] || continue
        local name
        name=$(basename "$f" .md)
        # WHY: last30days is listed separately as an external git-clone entry below
        [ "$name" = "last30days" ] && continue
        ext_names+=("$name")
        ext_descs+=("$name (standalone skill)")
        echo "  [$idx] $name"
        idx=$((idx + 1))
    done

    # Add last30days as a special external entry
    local last30days_idx=$idx
    ext_names+=("last30days")
    ext_descs+=("last30days (external, cloned from GitHub)")
    echo "  [$idx] last30days — last30days (external, cloned from GitHub)"
    idx=$((idx + 1))

    echo ""
    echo "  [a] Install ALL extensions"
    echo "  [n] Skip (none)"
    echo ""
    local choices
    if [ "$NON_INTERACTIVE" = true ]; then
        choices="a"
        info "Non-interactive: installing all extensions"
    else
        choices=$(ask "Extensions (comma-separated numbers, 'a', or 'n')" "n")
    fi

    if [ "$choices" = "n" ] || [ "$choices" = "N" ]; then
        info "Skipping extension skills"
        return
    fi

    if [ "$choices" = "a" ] || [ "$choices" = "A" ]; then
        # WHY exclude last30days_idx here (HIGH, external security audit
        # 2026-07-07): "install ALL" previously included last30days, which
        # is an unpinned `git clone` of a third-party GitHub repo with no
        # commit/hash verification -- a --non-interactive install silently
        # pulled arbitrary external code with zero consent. Interactive
        # installs can still opt in explicitly (see the numbered menu
        # above); "ALL" no longer implicitly includes it unless
        # --allow-external-skills was passed.
        if [ "$ALLOW_EXTERNAL_SKILLS" = true ]; then
            choices=$(seq -s, 1 ${#ext_names[@]})
        else
            choices=$(seq 1 ${#ext_names[@]} | grep -v "^${last30days_idx}$" | paste -sd, -)
            info "Skipping last30days (external, unpinned clone) — pass --allow-external-skills to include it"
        fi
    fi

    # Parse comma-separated choices
    IFS=',' read -ra selected <<< "$choices"
    for pick in "${selected[@]}"; do
        pick=$(echo "$pick" | tr -d ' ')
        # Validate number
        if ! [[ "$pick" =~ ^[0-9]+$ ]] || [ "$pick" -lt 1 ] || [ "$pick" -gt ${#ext_names[@]} ]; then
            warn "Invalid choice: $pick (skipped)"
            continue
        fi
        local sel_name="${ext_names[$((pick - 1))]}"

        # WHY: last30days is an external repo, not a local extension directory
        if [ "$sel_name" = "last30days" ]; then
            # WHY this second gate (defense-in-depth): even if a caller
            # reaches here via a numeric pick in non-interactive mode
            # (e.g. a future bug in the "a" exclusion above), a
            # non-interactive install must still never clone unpinned
            # external code without the explicit flag.
            if [ "$NON_INTERACTIVE" = true ] && [ "$ALLOW_EXTERNAL_SKILLS" != true ]; then
                warn "last30days requires --allow-external-skills in non-interactive mode — skipped"
                continue
            fi
            install_last30days
            continue
        fi

        local src_dir="$extensions_dir/$sel_name"
        local src_file="$extensions_dir/$sel_name.md"

        if [ -d "$src_dir" ]; then
            if [ "$LINK_MODE" = true ]; then
                safe_link_dir "$src_dir" "$CLAUDE_DIR/skills/$sel_name"
            elif [ "$DRY_RUN" = true ]; then
                info "[dry-run] would install extension skill: $sel_name"
            else
                # every file through safe_copy: a differing one (a SKILL.md with a local
                # `triggers:` field, an edited reference) is kept unless replacement is asked
                safe_copy_tree "$src_dir" "$CLAUDE_DIR/skills/$sel_name"
                INSTALLED_FILES=$((INSTALLED_FILES + 1))
            fi
            [ "$DRY_RUN" = true ] || log "Extension installed: $sel_name"
        elif [ -f "$src_file" ]; then
            safe_copy "$src_file" "$CLAUDE_DIR/skills/$sel_name.md"
            [ "$DRY_RUN" = true ] || log "Extension installed: $sel_name"
        fi
    done

    # WHY rebuild the trigger index here rather than leave it to a separate,
    # easy-to-forget manual step: this is the ONE place in install.sh that
    # writes skill content into $CLAUDE_DIR/skills, so it is the natural
    # place to keep the derived index honest. build_skill_trigger_index.py
    # (unlike scripts/add_triggers.py, deliberately NOT called from here --
    # that script is a one-shot personal backfill tool, not a repeatable
    # installer step) only READS whatever `triggers:` fields already exist
    # and is safe to re-run any number of times; it writes nothing if the
    # skills directory doesn't exist or the runtime has no yaml module, and
    # never fails the install.
    if [ "$DRY_RUN" != true ] && [ -n "$PYTHON_CMD" ] && [ -d "$CLAUDE_DIR/skills" ]; then
        "$PYTHON_CMD" "$SCRIPT_DIR/scripts/build_skill_trigger_index.py" \
            --skills-dir "$CLAUDE_DIR/skills" \
            --output "$CLAUDE_DIR/hooks/data/skill_trigger_index.json" \
            >/dev/null 2>&1 || true
    fi
}

# --- Layer 5c: last30days skill (external, cloned from GitHub) ---
# WHY pinned to a commit SHA, not left tracking the remote's default branch
# (HIGH residual, external re-audit 2026-07-07): this repo already went
# opt-in-only for this clone; pinning closes the remaining gap -- without a
# pin, the exact same opt-in flag can silently pull DIFFERENT upstream code
# on every future install, with zero review, even though the user only
# consented once. Verified via `curl https://api.github.com/repos/mvanhorn/
# last30days-skill/commits/main` (not WebFetch, for a precision-critical
# 40-hex-char value) before pinning -- same method used for this repo's own
# CI Action SHA-pinning. To bump: re-run that curl, verify the new SHA is a
# real commit you reviewed, update the constant below.
LAST30DAYS_PINNED_SHA="4bbfee40553d0eb4a25583834335449607c6bea3"

install_last30days() {
    local target="$CLAUDE_DIR/skills/last30days"
    [ "$DRY_RUN" = true ] && { info "[dry-run] would clone last30days -> $target"; return 0; }
    if [ -d "$target" ]; then
        info "last30days-skill already installed at $target"
        return 0
    fi
    info "Cloning last30days-skill (pinned to $LAST30DAYS_PINNED_SHA)..."
    if command -v git >/dev/null 2>&1; then
        git clone https://github.com/mvanhorn/last30days-skill.git "$target" 2>/dev/null
        if [ $? -eq 0 ]; then
            if git -C "$target" checkout --quiet "$LAST30DAYS_PINNED_SHA" 2>/dev/null; then
                log "last30days-skill installed (pinned to $LAST30DAYS_PINNED_SHA)"
            else
                # WHY fail-closed, not fail-open (F-08, external audit 2026-07-15):
                # falling through to "whatever HEAD resolved to" defeats the entire
                # point of pinning -- an unreviewed upstream commit would run with
                # zero indication to the user beyond a warning. Remove the clone
                # entirely instead; the user re-runs install.sh once the pin is
                # fixed rather than silently trusting unpinned code.
                warn "last30days-skill checkout of pinned commit failed -- removing clone (refusing to run unpinned, unreviewed code)"
                rm -rf "$target"
            fi
        else
            warn "Failed to clone last30days-skill (network issue?)"
        fi
    else
        warn "git not found — skip last30days-skill"
    fi
}

# --- Layer 5d: Global Skills Sync ---
# WHY: Skills installed to $CLAUDE_DIR/skills/ are project-local.
# This step additionally syncs ALL extensions to ~/.claude/skills/ (FLAT --
# no extensions/ subdirectory) so they are available in EVERY project on this
# machine without re-installing.
#
# WHY flat, not ~/.claude/skills/extensions/: Claude Code's global skill
# discovery scans ~/.claude/skills/<name>/ directly -- it does not descend
# into a core/extensions split there (that split only exists in THIS repo's
# own skills/ tree, for our own organization). Until 2026-07-17 this function
# synced to the nested .../skills/extensions/ path instead, so skills synced
# by this step were silently invisible to global skill discovery -- deployed,
# but not actually working (found via scripts/check_global_skills.py; see
# project_skills_global_deploy.md memory for the audit trail).
#
# WHY the --target gate: a custom --target is expected to be an isolated
# install (e.g. a verification/test run into a temp dir). Without this gate,
# this step always wrote into the REAL ~/.claude regardless of --target,
# silently breaking the isolation a caller relies on. --target now defaults
# to skipping this step; --sync-global-skills opts back in explicitly.
sync_global_skills() {
    local extensions_dir="$SCRIPT_DIR/skills/extensions"
    local global_skills_dir="$HOME/.claude/skills"

    [ -d "$extensions_dir" ] || return

    if [ "$CUSTOM_TARGET" = true ] && [ "$SYNC_GLOBAL_SKILLS" != true ]; then
        info "Skipping global skills sync because --target was provided."
        info "Use --sync-global-skills to also sync extensions to $global_skills_dir."
        return 0
    fi

    [ "$DRY_RUN" = true ] && { info "[dry-run] would sync extensions -> $global_skills_dir"; return 0; }

    mkdir -p "$global_skills_dir"
    local synced=0
    local skipped=0

    for skill_dir in "$extensions_dir"/*/; do
        [ -d "$skill_dir" ] || continue
        local skill_name
        skill_name=$(basename "$skill_dir")
        local dst="$global_skills_dir/$skill_name"

        # anything already there, a file or a link included, is the owner's
        if ! nothing_at "$dst"; then
            skipped=$((skipped + 1))
        else
            cp -r "$skill_dir" "$dst"
            synced=$((synced + 1))
        fi
    done

    # Also sync flat .md skills (e.g. python-geodata.md)
    for f in "$extensions_dir/"*.md; do
        [ -f "$f" ] || continue
        local fname
        fname=$(basename "$f")
        local dst_f="$global_skills_dir/$fname"
        if nothing_at "$dst_f"; then
            cp "$f" "$dst_f"
            synced=$((synced + 1))
        fi
    done

    if [ "$synced" -gt 0 ]; then
        log "Global sync: $synced new skills → $global_skills_dir"
    fi
    if [ "$skipped" -gt 0 ]; then
        log "Global sync: $skipped skills already present (skipped)"
    fi
}

# --- Layer 6: Agents ---
install_agents() {
    info "Installing: agents (8 agents)"
    if [ "$LINK_MODE" = true ]; then
        safe_link_dir "$SCRIPT_DIR/agents" "$CLAUDE_DIR/agents"
        return
    fi
    _run mkdir -p "$CLAUDE_DIR/agents"
    safe_copy_dir "$SCRIPT_DIR/agents" "$CLAUDE_DIR/agents" "*.md"
    # Copying never removes: an upgraded install keeps agents this repo has retired.
    local old
    for old in explorer teacher scope-guard security-guard skill-suggester \
        teams/build-squad teams/review-squad teams/research-squad; do
        if [ -f "$CLAUDE_DIR/agents/$old.md" ]; then
            info "Retired agent still installed (remove it if unmodified): $CLAUDE_DIR/agents/$old.md"
        fi
    done
}

# --- Layer 7: MCP Profiles ---
install_mcp() {
    info "Installing: MCP profiles (3 profiles + switch script)"
    _run mkdir -p "$CLAUDE_DIR/mcp-profiles"
    for f in "$SCRIPT_DIR/mcp-profiles/"*; do
        [ -f "$f" ] || continue
        safe_copy "$f" "$CLAUDE_DIR/mcp-profiles/$(basename "$f")"
    done
}

# --- Layer 8: Memory templates ---
install_memory() {
    info "Installing: memory templates"
    [ "$DRY_RUN" = true ] && { info "[dry-run] would install memory templates -> $CLAUDE_DIR/memory/"; return 0; }
    mkdir -p "$CLAUDE_DIR/memory/projects"
    for tmpl in "$SCRIPT_DIR/memory/templates/"*.md; do
        [ -f "$tmpl" ] || continue
        local target_name
        target_name=$(basename "$tmpl" .template.md)
        local target="$CLAUDE_DIR/memory/${target_name}.md"
        if ! nothing_at "$target"; then
            info "Memory exists, skipping: ${target_name}.md"
            SKIPPED_FILES=$((SKIPPED_FILES + 1))
        else
            cp "$tmpl" "$target"
            INSTALLED_FILES=$((INSTALLED_FILES + 1))
            log "Memory template: ${target_name}.md"
        fi
    done
}

# --- Old hooks that answer "allow" ---
# WHY (found 2026-12-01, owner decision the same day): an upgrade keeps files that differ, so the
# guard, redactor and scope guard of earlier releases went on skipping the permission prompt. The
# script replaces only unchanged released versions, with the library they need, and reports every
# file it leaves that can answer "allow". It runs before the copy, in every mode but --link,
# which replaces all of them anyway.
GRANT_REPORT=""
upgrade_granting_hooks() {
    [ "$LINK_MODE" = true ] && return 0
    local flags=()
    [ "$DRY_RUN" = true ] && flags+=(--dry-run)
    [ "$NON_INTERACTIVE" = true ] && [ "$FORCE_REPLACE" = true ] && flags+=(--replaces-changed)
    local script="$SCRIPT_DIR/scripts/upgrade_granting_hooks.py"
    GRANT_REPORT="$("$PYTHON_CMD" "$script" "$SCRIPT_DIR" "$CLAUDE_DIR" ${flags[@]+"${flags[@]}"})" || {
        [ -z "$GRANT_REPORT" ] || echo "$GRANT_REPORT" >&2
        err "The check of installed hooks that answer \"allow\" stopped the run (see above). No hooks were installed."
    }
    [ -z "$GRANT_REPORT" ] || echo "$GRANT_REPORT" >&2
}

# ============================================================
# MAIN
# ============================================================

echo ""
echo -e "${BOLD}╔══════════════════════════════════════════════╗${NC}"
echo -e "${BOLD}║   Claude Code Config Installer v11.1        ║${NC}"
echo -e "${BOLD}║   Evidence Policy · Hooks · Skills · MCP    ║${NC}"
echo -e "${BOLD}╚══════════════════════════════════════════════╝${NC}"
if [ "$LINK_MODE" = true ]; then
    echo ""
    echo -e "${CYAN}  Mode: --link (symlinks → auto-update via git pull)${NC}"
fi
echo ""

# --- Find a working Python interpreter ---
# WHY: On Windows, `python3` may be a Microsoft Store stub (exit code 49).
# We must verify the interpreter actually runs, not just exists in PATH.
PYTHON_CMD=""
# True only for an interpreter that runs and reports a version below 3.11.
python_too_old() {
    local code=0
    "$1" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 3)' &>/dev/null || code=$?
    [ "$code" -eq 3 ]
}

find_python() {
    # Try common names first; one the hooks can run on is preferred over the first that works
    for cmd in python3 python; do
        if command -v "$cmd" &>/dev/null; then
            if "$cmd" --version &>/dev/null 2>&1; then
                if ! python_too_old "$cmd"; then
                    PYTHON_CMD="$cmd"
                    return 0
                fi
                [ -n "$PYTHON_CMD" ] || PYTHON_CMD="$cmd"
            fi
        fi
    done
    # Windows: search common install locations
    if [[ "$OSTYPE" == "msys" || "$OSTYPE" == "cygwin" ]]; then
        local win_home
        win_home="$(cygpath -u "$USERPROFILE" 2>/dev/null || echo "$HOME")"
        for pydir in "$win_home/AppData/Local/Programs/Python"/Python3*/python.exe \
                     "/c/Python3"*/python.exe \
                     "/c/Program Files/Python3"*/python.exe; do
            if [ -x "$pydir" ] && "$pydir" --version &>/dev/null 2>&1; then
                PYTHON_CMD="$pydir"
                return 0
            fi
        done
    fi
    [ -n "$PYTHON_CMD" ]
}

if find_python; then
    log "Python found: $PYTHON_CMD ($("$PYTHON_CMD" --version 2>&1))"
else
    warn "Python not found. Hooks require Python 3.11+."
    warn "Install Python and re-run, or choose 'minimal' profile."
fi

# Profile selection
echo -e "${BOLD}Choose installation profile:${NC}"
echo ""
echo "  [1] minimal   — CLAUDE.md + integrity.md + security.md"
echo "                   3 files, ~100 lines. Evidence Policy + basic security."
echo ""
echo "  [2] standard  — minimal + все rules + hooks + skills + agents"
echo "                   Full config without MCP profiles."
echo ""
echo "  [3] full      — standard + MCP-профили + PII redaction + memory templates"
echo "                   Everything included."
echo ""

# Use CLI profile if provided, otherwise ask interactively
if [ -n "${CLI_PROFILE:-}" ]; then
    PROFILE_NUM="$CLI_PROFILE"
elif [ "$NON_INTERACTIVE" = true ]; then
    PROFILE_NUM="standard"
    info "Non-interactive: defaulting to 'standard' profile"
else
    PROFILE_NUM=$(ask "Profile (1/2/3)" "1")
fi

case "$PROFILE_NUM" in
    1|minimal)  PROFILE="minimal" ;;
    2|standard) PROFILE="standard" ;;
    3|full)     PROFILE="full" ;;
    # WHY (acceptance 2026-11-29): a mistyped profile installed "standard", with its hooks and
    # permissions, although something else was asked for
    *)          err "Unknown profile '$PROFILE_NUM': use minimal, standard or full (1, 2, 3). Nothing was installed." ;;
esac

echo ""
info "Selected profile: $PROFILE"
echo ""

# WHY refuse before writing anything (acceptance 2026-11-27): hook commands in settings.json are
# not quoted, so a space splits the path; a protective hook that cannot start blocks the call.
if [ "$PROFILE" != "minimal" ]; then
    [[ "$CLAUDE_DIR" == *" "* ]] &&
        err "The install path contains a space: $CLAUDE_DIR. Hooks would not start. Use a path without spaces (--target=...) or --profile=minimal."
    [ -n "$PYTHON_CMD" ] ||
        err "No working Python was found. The hooks could not start, and the protective ones would block the calls they are wired to. Nothing was installed. Install Python 3.11 or later, or use --profile=minimal."
    # an older Python cannot load the hooks, and the protective ones then block every call
    if python_too_old "$PYTHON_CMD"; then
        err "The hooks need Python 3.11 or later; $PYTHON_CMD is $("$PYTHON_CMD" --version 2>&1). Nothing was installed."
    fi
    [[ "$PYTHON_CMD" == *" "* ]] &&
        err "The Python path contains a space: $PYTHON_CMD. Put python on PATH without spaces, or use --profile=minimal."
fi

# Check symlink permissions on Windows (--link mode), only after the run is known to go ahead.
if [ "$LINK_MODE" = true ] && [ "$DRY_RUN" = false ]; then
    if [[ "$OSTYPE" == "msys" || "$OSTYPE" == "cygwin" || "$OSTYPE" == "win32" ]]; then
        mkdir -p "$CLAUDE_DIR"
        # a name of this run: a leftover link would make ln write inside what it points to
        probe="$CLAUDE_DIR/.symlink_test.$$"
        rm -f "$probe"
        if ! ln -s "$SCRIPT_DIR/install.sh" "$probe" 2>/dev/null; then
            err "--link mode requires Developer Mode or Administrator rights on Windows.\n       Enable: Settings → For Developers → Developer Mode"
        fi
        rm -f "$probe"
    fi
fi

if [ "$PROFILE" != "minimal" ]; then
    upgrade_granting_hooks
fi

# Execute installation
case "$PROFILE" in
    minimal)
        install_minimal
        ;;
    standard)
        install_minimal
        install_rules
        install_hooks
        install_scripts
        install_commands
        install_core_skills
        install_extension_skills
        sync_global_skills
        install_agents
        ;;
    full)
        install_minimal
        install_rules
        install_hooks
        install_scripts
        install_commands
        install_core_skills
        install_extension_skills
        # third-party code needs consent in this profile too; install.ps1 already asks for it
        # No "skipped" message here: the menu above may already have cloned it on an
        # explicit interactive pick, and it prints its own notice when it excludes it.
        if [ "$ALLOW_EXTERNAL_SKILLS" = true ]; then
            install_last30days
        fi
        sync_global_skills
        install_agents
        install_mcp
        install_memory
        ;;
esac

# Write marker for auto-update (--link mode only)
if [ "$LINK_MODE" = true ]; then
    if [ "$DRY_RUN" = true ]; then
        info "[dry-run] would write auto-update marker: $CLAUDE_DIR/.claude-code-config-repo"
    else
        echo "$SCRIPT_DIR" > "$CLAUDE_DIR/.claude-code-config-repo"
        log "Auto-update marker saved (SessionStart will git pull)"
    fi
fi

# Summary
echo ""
echo -e "${BOLD}═══════════════════════════════════════════════${NC}"
if [ "$DRY_RUN" = true ]; then
    echo -e "${CYAN}Dry-run complete — no files written, copied, linked, backed up, or cloned.${NC}"
    echo -e "${CYAN}(Nothing was created — not even directories. Re-run without --dry-run to install.)${NC}"
else
    echo -e "${GREEN}Installation complete!${NC}"
fi
echo ""
if [ -n "$GRANT_REPORT" ]; then
    echo "$GRANT_REPORT"
    echo ""
fi
if [ "${#REPLACED_PROTECTION[@]}" -gt 0 ]; then
    printf '%s\n' "${REPLACED_PROTECTION[@]}"
    echo ""
fi
echo "  Profile:  $PROFILE"
if [ "$LINK_MODE" = true ]; then
    echo "  Mode:     symlink (auto-update)"
fi
echo "  Installed: $INSTALLED_FILES files"
echo "  Skipped:   $SKIPPED_FILES files"
echo "  Backed up: $BACKED_UP_FILES files"
echo ""
echo -e "${BOLD}Next steps:${NC}"
echo "  1. Adapt IDENTITY section in ~/.claude/CLAUDE.md"
echo "  2. Restart Claude Code"
echo "  3. Run /context to verify configuration loaded"
if [ "$PROFILE" != "minimal" ] && { [ "$CUSTOM_TARGET" != true ] || [ "$SYNC_GLOBAL_SKILLS" = true ]; }; then
    echo ""
    echo -e "  ${CYAN}All extension skills synced to ~/.claude/skills/${NC}"
    echo -e "  ${CYAN}(available in every project on this machine)${NC}"
elif [ "$CUSTOM_TARGET" = true ]; then
    echo ""
    echo -e "  ${CYAN}Extension skills were NOT synced to ~/.claude — --target was isolated.${NC}"
    echo -e "  ${CYAN}Re-run with --sync-global-skills to enable that.${NC}"
fi
STEP=4
if [ "$LINK_MODE" = true ]; then
    echo "  $STEP. To update config: cd $(pwd) && git pull"
    STEP=$((STEP + 1))
fi
if [ "$PROFILE" = "full" ]; then
    echo "  $STEP. Set MCP profile:"
    echo "     bash ~/.claude/mcp-profiles/switch-profile.sh core"
    echo "     # or on Windows: powershell ~/.claude/mcp-profiles/switch-profile.ps1 core"
fi
echo ""
# WHY: a real install on a work PC left git user.email unset, so commits made by
# agents landed with a literal template placeholder as the author. Warn at install
# time — cheap to fix now, annoying to rewrite later.
if command -v git >/dev/null 2>&1; then
    GIT_EMAIL="$(git config --global user.email 2>/dev/null || true)"
    if [ -z "$GIT_EMAIL" ] || printf '%s' "$GIT_EMAIL" | grep -qiE 'your_email|placeholder|почт|example\.com'; then
        echo -e "${BOLD}⚠ git identity not set${NC} — agent commits here would get a placeholder author."
        echo "  Fix once:  git config --global user.email \"you@example.com\""
        echo "             git config --global user.name  \"Your Name\""
        echo ""
    fi
fi
echo -e "${CYAN}Documentation: docs/ directory in this repository${NC}"
echo -e "${CYAN}Troubleshooting: docs/troubleshooting.md${NC}"

# WHY: first-run marker triggers a welcome message on next session_start.
# session_start.py checks for this file, shows onboarding, then deletes it.
_run touch "$CLAUDE_DIR/.first-run"
