"""Second half of plugin_launch.sh: check the version, then run the hook as `__main__`.

Kept readable by old interpreters on purpose, so that they answer 90 instead of failing.
Exit 90 is read by plugin_launch.sh as "try another Python"; nothing has been read from stdin.
"""

import os
import runpy
import sys

TOO_OLD = 90
# a command that starts a second script (async_wrapper.py) names the interpreter by this word
INTERPRETER = "__python__"


def main(argv):
    if sys.version_info < (3, 11):  # noqa: UP036 -- telling old interpreters apart is the job
        return TOO_OLD
    script = os.path.abspath(argv[1])
    sys.argv = [script] + [sys.executable if word == INTERPRETER else word for word in argv[2:]]
    sys.path.insert(0, os.path.dirname(script))
    runpy.run_path(script, run_name="__main__")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
