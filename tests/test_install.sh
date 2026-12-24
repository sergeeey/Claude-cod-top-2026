#!/bin/bash
# Smoke tests for install.sh
# Usage: bash tests/test_install.sh

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PASS=0
FAIL=0

green() { echo -e "\033[0;32m  PASS\033[0m $1"; PASS=$((PASS + 1)); }
red()   { echo -e "\033[0;31m  FAIL\033[0m $1"; FAIL=$((FAIL + 1)); }

echo "=== install.sh smoke tests ==="
echo ""

# Test 1: install.sh exists and is executable-compatible
if [ -f "$SCRIPT_DIR/install.sh" ]; then
    green "install.sh exists"
else
    red "install.sh not found"
fi

# Test 2: --help works
if bash "$SCRIPT_DIR/install.sh" --help 2>/dev/null | grep -q "Usage:"; then
    green "--help prints usage"
else
    red "--help does not print usage"
fi

# Test 3: All 3 profiles mentioned in help
HELP=$(bash "$SCRIPT_DIR/install.sh" --help 2>/dev/null)
for profile in minimal standard full; do
    if echo "$HELP" | grep -q "$profile"; then
        green "--help mentions '$profile' profile"
    else
        red "--help missing '$profile' profile"
    fi
done

# Test 4: --link mentioned in help
if echo "$HELP" | grep -q "\-\-link"; then
    green "--help mentions --link"
else
    red "--help missing --link"
fi

# Test 5: Source files exist for minimal profile
for f in claude-md/CLAUDE.md rules/integrity.md rules/security.md; do
    if [ -f "$SCRIPT_DIR/$f" ]; then
        green "Source file exists: $f"
    else
        red "Source file missing: $f"
    fi
done

# Test 6: Install to tmpdir (minimal, copy mode)
TMPDIR_TEST=$(mktemp -d)
export HOME="$TMPDIR_TEST"
echo "1" | bash "$SCRIPT_DIR/install.sh" 2>/dev/null >/dev/null || true

if [ -f "$TMPDIR_TEST/.claude/CLAUDE.md" ]; then
    green "Minimal install creates CLAUDE.md"
else
    red "Minimal install did not create CLAUDE.md"
fi

if [ -f "$TMPDIR_TEST/.claude/rules/integrity.md" ]; then
    green "Minimal install creates rules/integrity.md"
else
    red "Minimal install did not create rules/integrity.md"
fi

rm -rf "$TMPDIR_TEST"

# Test 7: Install to tmpdir (standard, copy mode)
TMPDIR_TEST=$(mktemp -d)
export HOME="$TMPDIR_TEST"
echo "2" | bash "$SCRIPT_DIR/install.sh" 2>/dev/null >/dev/null || true

if [ -d "$TMPDIR_TEST/.claude/hooks" ]; then
    green "Standard install creates hooks/"
else
    red "Standard install did not create hooks/"
fi

if [ -d "$TMPDIR_TEST/.claude/skills" ] || [ -L "$TMPDIR_TEST/.claude/skills" ]; then
    green "Standard install creates skills/"
else
    red "Standard install did not create skills/"
fi

# WHY (2026-07-29): install.sh used to seed patterns.md/learning_log.md at
# memory/_auto/, the legacy path -- rules/memory-protocol.md documents
# memory/<name>.md (no _auto/) as canonical, and the hooks that read/write
# these files were already migrated there (PR #242/#243). A fresh install
# silently re-creating the _auto/-vs-canonical split was the exact
# regression these two assertions plus their negative-control pair guard.
if [ -f "$TMPDIR_TEST/.claude/memory/patterns.md" ]; then
    green "Standard install seeds patterns.md at canonical path"
else
    red "Standard install did not seed patterns.md at canonical path"
fi

if [ -f "$TMPDIR_TEST/.claude/memory/learning_log.md" ]; then
    green "Standard install seeds learning_log.md at canonical path"
else
    red "Standard install did not seed learning_log.md at canonical path"
fi

if [ ! -f "$TMPDIR_TEST/.claude/memory/_auto/patterns.md" ]; then
    green "Standard install does not seed patterns.md at legacy _auto/ path"
else
    red "Standard install seeded patterns.md at the legacy _auto/ path (regression)"
fi

if [ ! -f "$TMPDIR_TEST/.claude/memory/_auto/learning_log.md" ]; then
    green "Standard install does not seed learning_log.md at legacy _auto/ path"
else
    red "Standard install seeded learning_log.md at the legacy _auto/ path (regression)"
fi

rm -rf "$TMPDIR_TEST"

# Test 8: --target isolation — a custom target must NOT write to the real
# (temp-simulated) ~/.claude/skills/extensions unless --sync-global-skills
# is explicitly passed. WHY: INSTALL-001 — install.sh previously synced
# extension skills to $HOME/.claude regardless of --target, silently
# breaking the isolation a --target caller relies on.
TMP_HOME_ISO=$(mktemp -d)
TMP_TARGET_ISO=$(mktemp -d)
HOME="$TMP_HOME_ISO" bash "$SCRIPT_DIR/install.sh" --profile=standard --target="$TMP_TARGET_ISO" --non-interactive 2>/dev/null >/dev/null || true

if [ -f "$TMP_TARGET_ISO/commands/evolve-solution.md" ]; then
    green "--target isolation: target dir still gets installed (evolve-solution.md)"
else
    red "--target isolation: target dir missing evolve-solution.md"
fi

if [ -f "$TMP_TARGET_ISO/scripts/redact.py" ]; then
    green "--target isolation: target dir still gets installed (redact.py)"
else
    red "--target isolation: target dir missing redact.py"
fi

if [ ! -d "$TMP_HOME_ISO/.claude/skills" ] || [ -z "$(find "$TMP_HOME_ISO/.claude/skills" -type f 2>/dev/null)" ]; then
    green "--target isolation: real ~/.claude/skills untouched"
else
    red "--target isolation: real ~/.claude/skills was written to (isolation broken)"
fi

rm -rf "$TMP_HOME_ISO" "$TMP_TARGET_ISO"

# Test 9: --target + --sync-global-skills — explicit opt-in must still work,
# and must land skills where Claude Code's global discovery actually scans:
# FLAT ~/.claude/skills/<name>/, NOT a nested ~/.claude/skills/extensions/<name>/.
# Regression (HIGH, 2026-07-17): this test previously only asserted "some file
# landed under .../skills/extensions" -- true even while install.sh synced to
# the wrong (nested) path, so the bug shipped with a passing "integration test".
# Pick a real, known extension skill name so this proves discovery-compatible
# placement, not just "a file exists somewhere".
TMP_HOME_OPT=$(mktemp -d)
TMP_TARGET_OPT=$(mktemp -d)
HOME="$TMP_HOME_OPT" bash "$SCRIPT_DIR/install.sh" --profile=standard --target="$TMP_TARGET_OPT" --sync-global-skills --non-interactive 2>/dev/null >/dev/null || true

if [ -f "$TMP_HOME_OPT/.claude/skills/harvest/SKILL.md" ]; then
    green "--sync-global-skills: lands at flat ~/.claude/skills/<name>/ (discovery-compatible)"
else
    red "--sync-global-skills: expected ~/.claude/skills/harvest/SKILL.md, not found"
fi

if [ -d "$TMP_HOME_OPT/.claude/skills/extensions" ]; then
    red "--sync-global-skills: regressed to nested ~/.claude/skills/extensions/ (not scanned by global discovery)"
else
    green "--sync-global-skills: does not create the old nested extensions/ path"
fi

rm -rf "$TMP_HOME_OPT" "$TMP_TARGET_OPT"

# Test 10: --non-interactive must NOT clone last30days (external, unpinned
# repo) without explicit --allow-external-skills.
# Regression (HIGH, external security audit 2026-07-07): "install ALL"
# previously included last30days unconditionally in non-interactive mode --
# a silent, unpinned `git clone` of third-party code with zero consent.
TMP_HOME_EXT=$(mktemp -d)
HOME="$TMP_HOME_EXT" bash "$SCRIPT_DIR/install.sh" --profile=standard --non-interactive 2>/dev/null >/dev/null || true

if [ ! -d "$TMP_HOME_EXT/.claude/skills/last30days" ]; then
    green "--non-interactive (no flag): last30days NOT cloned by default"
else
    red "--non-interactive (no flag): last30days was cloned without consent"
fi

rm -rf "$TMP_HOME_EXT"

# Test 11: --allow-external-skills is the explicit opt-in for the same case.
# WHY --dry-run: this only needs to prove the flag reaches install_last30days
# (via its own [dry-run] message), not perform a real network clone in CI.
TMP_HOME_EXT_OPT=$(mktemp -d)
OUTPUT_EXT_OPT=$(HOME="$TMP_HOME_EXT_OPT" bash "$SCRIPT_DIR/install.sh" --profile=standard --non-interactive --allow-external-skills --dry-run 2>&1)

if echo "$OUTPUT_EXT_OPT" | grep -q "last30days"; then
    green "--allow-external-skills: last30days reached (opt-in works)"
else
    red "--allow-external-skills: last30days not reached even with explicit opt-in"
fi

rm -rf "$TMP_HOME_EXT_OPT"

# Test 11b: the "full" profile needs the same consent. It cloned last30days
# unconditionally, whatever the flag said (found 2026-12-05).
TMP_HOME_EXT_FULL=$(mktemp -d)
OUTPUT_FULL=$(HOME="$TMP_HOME_EXT_FULL" bash "$SCRIPT_DIR/install.sh" --profile=full --non-interactive --dry-run 2>&1)

if echo "$OUTPUT_FULL" | grep -q "would clone last30days"; then
    red "--profile=full (no flag): would clone last30days without consent"
else
    green "--profile=full (no flag): last30days not cloned"
fi

OUTPUT_FULL_OPT=$(HOME="$TMP_HOME_EXT_FULL" bash "$SCRIPT_DIR/install.sh" --profile=full --non-interactive --allow-external-skills --dry-run 2>&1)

if echo "$OUTPUT_FULL_OPT" | grep -q "would clone last30days"; then
    green "--profile=full --allow-external-skills: last30days reached"
else
    red "--profile=full --allow-external-skills: last30days not reached"
fi


# Interactive "full": answering "a" without the flag must not clone; with the flag the
# profile itself installs it even when the menu answer is "n" (the only case that
# reaches the "full" branch's own call and not the menu's).
OUTPUT_FULL_ALL=$(printf 'a\n' | HOME="$TMP_HOME_EXT_FULL" bash "$SCRIPT_DIR/install.sh" --profile=full --dry-run 2>&1)

# The "Skipping" notice proves the answer was read: the default "n" would not clone either.
if echo "$OUTPUT_FULL_ALL" | grep -q "would clone last30days"; then
    red "interactive full, answer 'a', no flag: would clone last30days without consent"
elif echo "$OUTPUT_FULL_ALL" | grep -q "Skipping last30days"; then
    green "interactive full, answer 'a', no flag: last30days not cloned"
else
    red "interactive full, answer 'a', no flag: the answer was not read"
fi

OUTPUT_FULL_N=$(printf 'n\n' | HOME="$TMP_HOME_EXT_FULL" bash "$SCRIPT_DIR/install.sh" --profile=full --allow-external-skills --dry-run 2>&1)

if echo "$OUTPUT_FULL_N" | grep -q "would clone last30days"; then
    green "interactive full, answer 'n', with flag: last30days reached by the profile"
else
    red "interactive full, answer 'n', with flag: last30days not reached"
fi

rm -rf "$TMP_HOME_EXT_FULL"

# Test 12: last30days-skill clone must be pinned to a reviewed commit SHA,
# not left tracking whatever the remote's default branch currently is.
# Regression (HIGH residual, external re-audit 2026-07-07): even after the
# opt-in fix (Test 10/11), the SAME opt-in flag could still silently pull
# DIFFERENT upstream code on every future install with zero re-review.
# WHY grep the script text, not a real clone: no network dependency, no
# CI flakiness -- this only needs to prove the pin mechanism exists at all.
if grep -q 'LAST30DAYS_PINNED_SHA=' "$SCRIPT_DIR/install.sh" \
    && grep -q 'git -C "\$target" checkout --quiet "\$LAST30DAYS_PINNED_SHA"' "$SCRIPT_DIR/install.sh"; then
    green "last30days-skill clone is pinned to a commit SHA"
else
    red "last30days-skill clone has no commit-SHA pin"
fi

# Test 13: a checkout failure against the pinned SHA must remove the clone
# (fail-closed), not silently continue installing whatever HEAD resolved to.
# Regression (F-08, external audit 2026-07-15): the previous behavior only
# printed a warning and left the unpinned, unreviewed clone in place.
# WHY a fake `git` on PATH: succeeds `clone` (creates the target dir so the
# script's own -d check passes) but fails `checkout` -- no network needed,
# deterministic in CI.
TMP_HOME_FAILCLOSED=$(mktemp -d)
FAKE_BIN=$(mktemp -d)
cat > "$FAKE_BIN/git" <<'FAKEGIT'
#!/bin/bash
case "$1" in
    clone) mkdir -p "$3"; exit 0 ;;
    -C) [ "$3" = "checkout" ] && exit 1 || exit 0 ;;
    *) exit 0 ;;
esac
FAKEGIT
chmod +x "$FAKE_BIN/git"

PATH="$FAKE_BIN:$PATH" HOME="$TMP_HOME_FAILCLOSED" bash "$SCRIPT_DIR/install.sh" \
    --profile=standard --non-interactive --allow-external-skills 2>/dev/null >/dev/null || true

if [ ! -d "$TMP_HOME_FAILCLOSED/.claude/skills/last30days" ]; then
    green "last30days: checkout failure removes clone (fail-closed)"
else
    red "last30days: checkout failure left an unpinned clone in place (fail-open regression)"
fi

rm -rf "$TMP_HOME_FAILCLOSED" "$FAKE_BIN"

# Test 14/15: --non-interactive must default to SKIP (not replace) on a real
# conflict -- an existing settings.json whose content differs from the
# template. WHY: external audit finding, 2026-09-02 -- handle_conflict() used
# to fall through to ask()'s unconditional "r" (replace) default even in
# non-interactive mode, so a customized settings.json/CLAUDE.md would be
# silently clobbered (backed up, not merged) on every non-interactive re-run.
# --force-replace is the explicit opt-in to restore the old replace behavior.
TMP_HOME_CONFLICT=$(mktemp -d)
mkdir -p "$TMP_HOME_CONFLICT/.claude"
echo '{"_sentinel": "pre-existing user customization, must survive"}' > "$TMP_HOME_CONFLICT/.claude/settings.json"

# 2>&1: the warning is printed during the run (stderr) and again in the summary (stdout).
CONFLICT_OUT=$(HOME="$TMP_HOME_CONFLICT" bash "$SCRIPT_DIR/install.sh" --profile=standard --non-interactive 2>&1 || true)

if grep -q "_sentinel" "$TMP_HOME_CONFLICT/.claude/settings.json" 2>/dev/null; then
    green "--non-interactive (no flag): existing settings.json conflict defaults to skip"
else
    red "--non-interactive (no flag): existing settings.json was silently replaced (regression)"
fi

# WHY (final-delivery check 2026-12-06): the run said "Skipped: settings.json" and then
# "Installation complete!", with no word that the hooks it had just installed were not wired.
if [ "$(echo "$CONFLICT_OUT" | grep -c "your settings.json differs from this release and was kept")" -ge 2 ] \
   && echo "$CONFLICT_OUT" | grep -q "calls none of the hook scripts that were installed" \
   && echo "$CONFLICT_OUT" | grep -q -- "--force-replace"; then
    green "kept settings.json with no hook calls: warned in the run and in the summary"
else
    red "kept settings.json with no hook calls: warning missing from the run or the summary"
fi

rm -rf "$TMP_HOME_CONFLICT"

TMP_HOME_FORCE=$(mktemp -d)
mkdir -p "$TMP_HOME_FORCE/.claude"
echo '{"_sentinel": "pre-existing user customization, must be replaced"}' > "$TMP_HOME_FORCE/.claude/settings.json"

FORCE_OUT=$(HOME="$TMP_HOME_FORCE" bash "$SCRIPT_DIR/install.sh" --profile=standard --non-interactive --force-replace 2>&1 || true)

if ! grep -q "_sentinel" "$TMP_HOME_FORCE/.claude/settings.json" 2>/dev/null; then
    green "--force-replace: restores old replace-on-conflict behavior"
else
    red "--force-replace: existing settings.json was NOT replaced despite explicit opt-in"
fi

# Negative control: once settings.json is replaced, the "kept" warning must not appear.
if echo "$FORCE_OUT" | grep -q "differs from this release and was kept"; then
    red "--force-replace: still warns that settings.json was kept"
else
    green "--force-replace: no 'kept settings.json' warning"
fi

# A differing settings.json that still calls the hooks (an older install, or a user edit) gets the
# softer text, never "protect nothing". The file is the one just installed, plus one extra key.
sed '1s/{/{"_user_key": 1,/' "$TMP_HOME_FORCE/.claude/settings.json" > "$TMP_HOME_FORCE/settings.edited" \
    && mv "$TMP_HOME_FORCE/settings.edited" "$TMP_HOME_FORCE/.claude/settings.json"
KEPT_WIRED_OUT=$(HOME="$TMP_HOME_FORCE" bash "$SCRIPT_DIR/install.sh" --profile=standard --non-interactive 2>&1 || true)
if grep -q "_user_key" "$TMP_HOME_FORCE/.claude/settings.json" 2>/dev/null \
   && echo "$KEPT_WIRED_OUT" | grep -q "It calls some hooks, but hooks added or changed in this release may not be wired" \
   && ! echo "$KEPT_WIRED_OUT" | grep -q "protect nothing"; then
    green "kept settings.json that still calls hooks: softer warning, no 'protect nothing'"
else
    red "kept settings.json that still calls hooks: wrong or missing warning"
fi

rm -rf "$TMP_HOME_FORCE"

# Test 16/17/18: extension SKILL.md re-install preserves a live-only enriched
# field by default, and still updates on --force-replace or a fresh install.
# WHY: install_extension_skills() used a blind `cp -r` over skill directories
# with none of the handle_conflict protection Test 14/15 already covers for
# CLAUDE.md/settings.json -- so a live SKILL.md carrying the personal
# `triggers:` frontmatter field (scripts/build_skill_trigger_index.py; never
# committed to this repo by design) was silently destroyed on every
# non-interactive re-run, no error, no sign anything happened. Found while
# triaging live_drift_guard's skills/ coverage (#427/#428), same session.
TMP_HOME_SKILL=$(mktemp -d)
mkdir -p "$TMP_HOME_SKILL/.claude/skills/harvest"
cat > "$TMP_HOME_SKILL/.claude/skills/harvest/SKILL.md" << 'SENTINEL_EOF'
---
name: harvest
description: pre-existing live copy, must survive an ordinary re-install
triggers: [/harvest, "_sentinel_enrichment_must_survive"]
---
# Harvest (old live content)
SENTINEL_EOF

HOME="$TMP_HOME_SKILL" bash "$SCRIPT_DIR/install.sh" --profile=standard --non-interactive 2>/dev/null >/dev/null || true

if grep -q "_sentinel_enrichment_must_survive" "$TMP_HOME_SKILL/.claude/skills/harvest/SKILL.md" 2>/dev/null; then
    green "extension skill re-install (no flag): existing SKILL.md's triggers: field survives"
else
    red "extension skill re-install (no flag): live triggers: field was silently destroyed (regression)"
fi

rm -rf "$TMP_HOME_SKILL"

TMP_HOME_SKILL_FORCE=$(mktemp -d)
mkdir -p "$TMP_HOME_SKILL_FORCE/.claude/skills/harvest"
cat > "$TMP_HOME_SKILL_FORCE/.claude/skills/harvest/SKILL.md" << 'SENTINEL_EOF'
---
name: harvest
description: pre-existing live copy, must be replaced by --force-replace
triggers: [/harvest, "_sentinel_must_be_replaced"]
---
# Harvest (old live content)
SENTINEL_EOF

HOME="$TMP_HOME_SKILL_FORCE" bash "$SCRIPT_DIR/install.sh" --profile=standard --non-interactive --force-replace 2>/dev/null >/dev/null || true

if ! grep -q "_sentinel_must_be_replaced" "$TMP_HOME_SKILL_FORCE/.claude/skills/harvest/SKILL.md" 2>/dev/null; then
    green "extension skill re-install (--force-replace): SKILL.md is actually replaced"
else
    red "extension skill re-install (--force-replace): SKILL.md was NOT replaced despite explicit opt-in"
fi

rm -rf "$TMP_HOME_SKILL_FORCE"

# Test 19: a FRESH install (nothing pre-existing) must still deliver the real
# repo content, not merely "not crash" -- the fix above narrows an overwrite,
# it must not also narrow a first-time install.
TMP_HOME_SKILL_FRESH=$(mktemp -d)
HOME="$TMP_HOME_SKILL_FRESH" bash "$SCRIPT_DIR/install.sh" --profile=standard --non-interactive 2>/dev/null >/dev/null || true

if [ -f "$TMP_HOME_SKILL_FRESH/.claude/skills/harvest/SKILL.md" ] && \
   ! grep -q "_sentinel" "$TMP_HOME_SKILL_FRESH/.claude/skills/harvest/SKILL.md" 2>/dev/null; then
    green "extension skill fresh install: real repo content lands, no conflict logic short-circuits it"
else
    red "extension skill fresh install: SKILL.md missing or unexpected content"
fi

rm -rf "$TMP_HOME_SKILL_FRESH"

# Test 20: the trigger index is rebuilt from whatever triggers: fields the
# live skills directory ends up with after install -- reviewer item 3
# ("auto-rebuild index"), and the regression test reviewer item 4 asked for
# end-to-end: real repo content present, triggers still present, index valid.
TMP_HOME_INDEX=$(mktemp -d)
mkdir -p "$TMP_HOME_INDEX/.claude/skills/harvest"
cat > "$TMP_HOME_INDEX/.claude/skills/harvest/SKILL.md" << 'SENTINEL_EOF'
---
name: harvest
description: pre-existing live copy
triggers: [/harvest, "_sentinel_enrichment_must_survive"]
---
# Harvest (old live content)
SENTINEL_EOF

HOME="$TMP_HOME_INDEX" bash "$SCRIPT_DIR/install.sh" --profile=standard --non-interactive 2>/dev/null >/dev/null || true

INDEX_FILE="$TMP_HOME_INDEX/.claude/hooks/data/skill_trigger_index.json"
if [ -f "$INDEX_FILE" ] && grep -q "_sentinel_enrichment_must_survive" "$INDEX_FILE"; then
    green "trigger index: rebuilt automatically and reflects the surviving triggers: field"
else
    red "trigger index: not rebuilt, or missing the surviving triggers: entry"
fi

rm -rf "$TMP_HOME_INDEX"

# --- unknown argument must FAIL CLOSED (2026-09-11, external audit) ---
# WHY these three cases and not one: the failure mode that matters is a TYPO in a
# security-relevant flag, which looks nothing like an obviously bogus argument.
# Testing only "--bogus" would pass even if the real fix were a hardcoded list of
# nonsense strings. The third case pins the other direction -- a valid invocation
# must be untouched, since fail-closed parsing is exactly where an over-eager
# reject would silently break normal installs.

if ! bash "$SCRIPT_DIR/install.sh" --definitely-not-a-real-flag >/dev/null 2>&1; then
    green "unknown argument: exits non-zero"
else
    red "unknown argument: exited 0 -- installer is fail-open"
fi

if ! bash "$SCRIPT_DIR/install.sh" --allow-external-skilz >/dev/null 2>&1; then
    green "typoed security flag (--allow-external-skilz): exits non-zero"
else
    red "typoed security flag was IGNORED -- install would proceed unlike requested"
fi

if bash "$SCRIPT_DIR/install.sh" --dry-run --non-interactive minimal >/dev/null 2>&1; then
    green "valid flags + positional profile still accepted"
else
    red "valid invocation broke -- fail-closed parsing rejects a legitimate call"
fi

# Test: CLAUDE_HOOKS_PYTHON_FLAGS is opt-in and accepts ONLY the exact tokens -S, -s, -B.
# WHY a table of rejects: the value lands between `python` and the hook script, so flags
# that pass a character filter still change WHICH code runs (-cpass makes every hook a
# silent no-op, -m runs a module, -I breaks sibling imports); found by independent review.
# --check-hook-python-flags validates the value without a full (85 s) install.
check_flags() { CLAUDE_HOOKS_PYTHON_FLAGS="$1" bash "$SCRIPT_DIR/install.sh" --check-hook-python-flags 2>/dev/null; }
for ok_value in "-S" "-s" "-B" "-S -B" "-S -s -B"; do
    if [ "$(check_flags "$ok_value")" = "OK:$ok_value" ]; then
        green "flags: '$ok_value' accepted"
    else
        red "flags: '$ok_value' was rejected"
    fi
done
for bad_value in "-cpass" "-S -c" "-m" "-mhttp.server" "-I" "-i" "-x" "-E" "-O" "-u" "-X dev" "-W error" \
    "-b" "S" "-S;id" "-S\$(id)" "-S\`id\`" "-S&&id" "-S|id" " -S" "-S " "-S  -B" "-S"$'\n' "-S"$'\n'"id" "-S"$'\t'"-B" \
    "-S -" "-" "--version" "-Sc" "-S -S" "-S -B -s -S" "-S -B -s -B" \
    "-S"$'\xe2\x80\x8b' "-"$'\xc2\xad'"S" $'\xef\xbc\x8d'"S" "-S"$'\xc2\xa0' "-"$'\xe2\x84\xaa'; do
    if check_flags "$bad_value" >/dev/null; then
        red "flags: hostile or semantic value accepted: $(printf '%q' "$bad_value")"
    else
        green "flags: rejected $(printf '%q' "$bad_value")"
    fi
done
if [ "$(CLAUDE_HOOKS_PYTHON_FLAGS= bash "$SCRIPT_DIR/install.sh" --check-hook-python-flags 2>/dev/null)" = "OK:" ]; then
    green "flags: empty value accepted as 'no flags'"
else
    red "flags: empty value produced flags"
fi

hook_cmds() { grep -o '"command": *"[^"]*hooks/[a-z_]*\.py"' "$1/.claude/settings.json" 2>/dev/null; }

TMP_FLAGS_OFF=$(mktemp -d)
env -u CLAUDE_HOOKS_PYTHON_FLAGS HOME="$TMP_FLAGS_OFF" bash "$SCRIPT_DIR/install.sh" --profile=standard --non-interactive >/dev/null 2>&1 || true
if [ -n "$(hook_cmds "$TMP_FLAGS_OFF")" ] && ! hook_cmds "$TMP_FLAGS_OFF" | grep -qE ' -[SsB] '; then
    green "CLAUDE_HOOKS_PYTHON_FLAGS unset: hook commands carry no extra flags (default unchanged)"
else
    red "CLAUDE_HOOKS_PYTHON_FLAGS unset: hook commands changed or none rendered"
fi
rm -rf "$TMP_FLAGS_OFF"

TMP_FLAGS_ON=$(mktemp -d)
HOME="$TMP_FLAGS_ON" CLAUDE_HOOKS_PYTHON_FLAGS="-S -B" bash "$SCRIPT_DIR/install.sh" --profile=standard --non-interactive >/dev/null 2>&1 || true
TOTAL_CMDS=$(hook_cmds "$TMP_FLAGS_ON" | wc -l)
FLAGGED_CMDS=$(hook_cmds "$TMP_FLAGS_ON" | grep -c ' -S -B ' || true)
if [ "$TOTAL_CMDS" -gt 0 ] && [ "$TOTAL_CMDS" -eq "$FLAGGED_CMDS" ]; then
    green "CLAUDE_HOOKS_PYTHON_FLAGS='-S -B': all $TOTAL_CMDS hook commands carry the flags"
else
    red "CLAUDE_HOOKS_PYTHON_FLAGS='-S -B': only $FLAGGED_CMDS of $TOTAL_CMDS hook commands carry the flags"
fi
rm -rf "$TMP_FLAGS_ON"

echo ""
echo "=== Results: $PASS passed, $FAIL failed ==="
exit $FAIL
