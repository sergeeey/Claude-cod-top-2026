#!/usr/bin/env python3
"""
CogniML Redaction Hook for Claude Code.
Cleans PII/secrets before sending to external MCP servers.
PreToolUse hook — receives JSON on stdin, returns on stdout.
"""

import json
import re
import sys

# === PII and secrets patterns ===
# NOTE: National ID and IBAN patterns below are examples using Kazakhstan formats.
# Replace with your region's patterns (e.g., SSN for US, PESEL for Poland, Aadhaar for India).
PATTERNS = [
    # Example: 12-digit national ID (YYMMDD + gender digit 1-6 + 5 digits)
    (r"\b\d{2}[01]\d[0-3]\d[1-6]\d{5}\b", "[REDACTED:NATIONAL_ID]"),
    # Bank cards: 16 digits in groups of 4
    (r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}\b", "[REDACTED:CARD]"),
    # Example: IBAN (KZ format — replace prefix for your country)
    (r"\bKZ\d{2}[A-Z0-9]{16}\b", "[REDACTED:IBAN]"),
    # API keys
    (r"\b(sk-[a-zA-Z0-9]{20,})\b", "[REDACTED:API_KEY]"),
    (r"\b(ghp_[a-zA-Z0-9]{36,})\b", "[REDACTED:GITHUB_TOKEN]"),
    # one attempt per run of token characters, from its first "xoxb-" (see the JWT note); the
    # `keep` group is the part of the run before the token and stays in the text
    (
        r"(?<![a-zA-Z0-9-])(?=(?P<keep>(?:(?!\bxoxb-)[a-zA-Z0-9-])*))(?P=keep)"
        r"\bxoxb-[a-zA-Z0-9-]{50,}\b",
        "[REDACTED:SLACK_TOKEN]",
    ),
    (r"\b(AKIA[0-9A-Z]{16})\b", "[REDACTED:AWS_KEY]"),
    # JWT tokens (from CogniML)
    # one attempt per run of token characters: starting at every "eyJ" took quadratic time (21 s
    # on 150 KB), past the hook's timeout, and a timed-out hook does not block. If the first
    # "eyJ" of a run is not followed by a token, no later one in it can be. A lookahead and a
    # back-reference take the run in one step that is never retried (also before Python 3.11).
    (
        r"(?<![a-zA-Z0-9_-])(?=(?P<keep>(?:(?!eyJ)[a-zA-Z0-9_-])*))(?P=keep)"
        r"eyJ[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]{10,}",
        "[REDACTED:JWT]",
    ),
    # Generic token/password/secret assignments (from CogniML)
    (
        r"(?i)(api[_-]?key|token|secret|password|bearer)\s*[:=]\s*['\"]?[\w\-\.]{8,}['\"]?",
        "[REDACTED:SECRET]",  # WHY: replacement fn never expands regex backreferences
    ),
    # IP addresses
    (r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b", "[REDACTED:IP]"),
    # Email
    # bounded repetitions: unbounded ones took quadratic time on long dotted text, past the
    # hook's timeout, and a timed-out hook does not block. No leading \b: of an over-long
    # address the tail with the domain is still redacted.
    (r"[A-Za-z0-9._%+-]{1,256}@[A-Za-z0-9.-]{1,255}\.[A-Za-z]{2,63}\b", "[REDACTED:EMAIL]"),
    # Example: phone pattern (+7 7XX XXX XXXX — replace for your region)
    (r"\+?7[\s-]?7\d{2}[\s-]?\d{3}[\s-]?\d{2}[\s-]?\d{2}\b", "[REDACTED:PHONE]"),
]

# Exceptions: ClinVar, dbSNP, genomic coords, simple decimals, git SHA
EXCEPTIONS = [
    r"VCV\d+",
    r"rs\d+",
    r"chr\d+:\d+",
    r"\b\d+\.\d+(?!\.\d)\b",  # decimal like 73.3, but NOT IP-like 1.2.3.4
    r"\b[a-f0-9]{40}\b",
]


# The largest input that is redacted; a bigger one is blocked. WHY: the hook has 10 seconds, and
# the slowest input measured (2026-11-29, this pattern set, one desktop CPU) took 0.6 s at
# 150 000 characters and 4.4 s at 600 000. A run that overruns does not block the call, so the
# limit leaves room for a slower or busy machine. Every string counts, keys too, plus one each.
MAX_TOTAL_CHARS = 400_000


def total_chars(obj) -> int:
    if isinstance(obj, str):
        return len(obj) + 1
    if isinstance(obj, dict):
        return sum(total_chars(k) + total_chars(v) for k, v in obj.items())
    if isinstance(obj, list):
        return sum(map(total_chars, obj)) + 1
    return 1


def should_exclude(match_text: str) -> bool:
    for exc_pattern in EXCEPTIONS:
        if re.match(exc_pattern, match_text):
            return True
    return False


def redact(text: str) -> str:
    for pattern, replacement in PATTERNS:

        def replace_if_not_excluded(m, repl=replacement):
            keep = m.groupdict().get("keep") or ""
            if should_exclude(m.group(0)[len(keep) :]):
                return m.group(0)
            return keep + repl

        text = re.sub(pattern, replace_if_not_excluded, text)
    return text


def clean(obj):
    """Recursively redact PII/secrets from strings, dict values, AND dict keys.

    WHY keys too, not just values (HIGH, external re-audit 2026-07-07):
    mirrors the exact bug hooks/input_guard.py's collect_strings() already
    fixed -- a secret can appear as a dict KEY (e.g. a credentials mapping
    where the token itself is the key: {"sk-...": "description"}), and the
    old value-only redaction let it reach an external MCP server unredacted.
    """
    if isinstance(obj, str):
        return redact(obj)
    elif isinstance(obj, dict):
        return {(redact(k) if isinstance(k, str) else k): clean(v) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [clean(item) for item in obj]
    return obj


def _emit(output: dict) -> None:
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", **output}}))


def _read_stdin() -> str:
    # utf-8 whatever the console code page is, and without the byte-order mark some clients send
    buffer = getattr(sys.stdin, "buffer", None)
    text = buffer.read().decode("utf-8-sig") if buffer else sys.stdin.read()
    return text.removeprefix("\ufeff")


def main() -> None:
    # WHY no import from hooks/lib: an upgrade can leave an older library next to this script,
    # and a failed import would let every call out unredacted.
    # WHY only on a change, and no permission decision (B2/B3): this is the only shipped hook
    # that rewrites MCP input, and it must not authorise the call it rewrites.
    try:
        data = json.loads(_read_stdin())
        tool_input = data.get("tool_input", {})
        size = total_chars(tool_input)
        if size > MAX_TOTAL_CHARS:
            _emit(
                {
                    "permissionDecision": "deny",
                    "permissionDecisionReason": (
                        f"[redact] input too large to redact within the time limit ({size} "
                        f"characters, limit {MAX_TOTAL_CHARS}); not sent. Send it in smaller parts."
                    ),
                }
            )
            sys.exit(0)
        redacted = clean(tool_input)
        if redacted != tool_input:
            _emit({"updatedInput": redacted})
    except Exception as exc:  # what cannot be read or redacted must not go out
        _emit(
            {
                "permissionDecision": "deny",
                "permissionDecisionReason": (
                    f"[redact] could not redact this call ({type(exc).__name__}); not sent."
                ),
            }
        )
    sys.exit(0)


if __name__ == "__main__":
    main()
