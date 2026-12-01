#!/bin/sh
# Runs one hook script of the plugin with the first usable Python 3.11+ on this machine.
#
#   sh plugin_launch.sh <script path under the plugin root> [arguments...]
#
# WHY (2026-12-01): the plugin called a bare `python3`, which Windows usually lacks, so its hooks
# never ran there; with onFailure "block" that refused every call. Where no usable Python exists
# this script exits 0, so nothing is blocked, and says that the hook did not run. Where one
# exists, a hook that crashes or overruns its timeout still blocks (onFailure).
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
case $name in
    */session_start.py)
        printf '%s\n' '{"systemMessage": "No usable Python 3.11 or later was found, so the hooks of this plugin, the protective ones included, do not run."}'
        ;;
esac
exit 0
