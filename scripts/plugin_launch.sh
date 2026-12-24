#!/bin/sh
# Runs one hook script of the plugin with the first usable Python 3.11+ on this machine.
#
#   sh plugin_launch.sh <script path under the plugin root> [arguments...]
#
# WHY (2026-12-01): the plugin called a bare `python3`, which Windows usually lacks, so its hooks
# never ran there; with onFailure "block" that refused every call. Where one exists, a hook that
# crashes or overruns its timeout still blocks (onFailure). Where none exists the machine must not
# look protected: the session is told, and a protective hook asks the user about the calls that can
# change things or send data. It never answers "allow"; other calls pass unchanged.
here=${0%/*} # no `dirname`: a process costs 0.1 s in Git Bash, on every tool call
name=$1
shift

for candidate in python3 python py python3.14 python3.13 python3.12 python3.11; do
    command -v "$candidate" >/dev/null 2>&1 || continue
    "$candidate" "$here/plugin_launch.py" "$here/../$name" "$@"
    code=$?
    case $code in
        0 | 2) exit "$code" ;;
        90) continue ;; # older than 3.11: it read nothing, try the next
        # killed or crashed hard (abort, kill, segfault, terminate): it had started and may have
        # read stdin, so no other interpreter may rerun it, whatever the check below would say
        134 | 135 | 136 | 137 | 139 | 143) exit "$code" ;;
    esac
    # An interpreter that cannot even start (a Store alias, an empty version-manager shim) is
    # passed over; otherwise the failure is the hook's own and its exit code stands.
    "$candidate" -c "" </dev/null >/dev/null 2>&1 && exit "$code"
done

echo "[plugin hooks] no usable Python 3.11 or later: $name did not run" >&2
ask() {
    printf '%s\n' '{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask", "permissionDecisionReason": "No usable Python 3.11 or later: the protective hooks of this plugin did not check this call. Confirm it only if you trust it. To restore them, install Python 3.11 or later; to stop these questions, disable the plugin."}}'
}
case $name in
    */session_start.py)
        printf '%s\n' '{"systemMessage": "No usable Python 3.11 or later was found, so the hooks of this plugin, the protective ones included, do not run. Bash calls, MCP calls, writes by subagents and reads of paths that look like secrets will ask you to confirm; your Claude Code permission rules still apply. Install Python 3.11 or later, or disable the plugin."}'
        ;;
    */input_guard.py | */redact.py) ask ;; # every MCP call: unchecked data could leave
    */permission_policy.py)
        # Reading and searching pass, unless the path looks like a secret. Every tool_name in
        # the call must be one of them: a call that names another tool, names none, or cannot
        # be read is asked about.
        payload=$(cat)
        names=$(printf '%s' "$payload" | grep -Eo '"tool_name"[[:space:]]*:[[:space:]]*"[^"]*"')
        if [ -z "$names" ] || printf '%s\n' "$names" | grep -Eqv '"(Read|Grep|Glob)"$'; then
            ask
        # the names of SENSITIVE_PATH_PATTERNS in hooks/permission_policy.py (a test compares them)
        elif printf '%s' "$payload" | grep -Eiq '\.env|\.ssh|id_rsa|id_ed25519|id_ecdsa|credentials|\.pem|\.key|\.npmrc|\.netrc|\.aws|\.git-credentials|known_hosts|secret|token|password|gh[/\\]+hosts|\.docker[/\\]+config|\.kube[/\\]+config|\.pgpass|shadow|\.claude\.json|claude_desktop_config\.json|\.mcp\.json|mcp\.json'; then
            ask
        fi
        ;;
    */agent_tool_scope_guard.py)
        # it limits subagents only; the main session was never gated by it. Asked about unless
        # grep ran and found no agent_type (exit 1): a grep that is missing must not mean "no".
        printf '%s' "$(cat)" | grep -q '"agent_type"'
        [ $? -eq 1 ] || ask
        ;;
esac
exit 0
