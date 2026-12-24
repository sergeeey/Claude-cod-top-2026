"""A text that only looks like a heredoc must not hide the lines after it.

`split_shell_statements` drops the body of a heredoc: it is data, not commands. The search for the
opening `<<` read any `<<` as one, so a `<<` that bash does not read as a heredoc swallowed every
later line, and a write on one of them went unseen by the scope guard (found 2026-12-02 by an
independent review, in main as well). Cases that bash does not treat as a heredoc start:

- a `<<` inside quotes: `echo '<<A'`
- a here-string `<<<`
- a shift inside arithmetic: `$((1<<A))`
- a `<<` after a comment sign
- and the delimiter itself is the whole word, quotes removed: `<<"A"B` ends at a line `AB`, not `A`.

Real heredocs keep their body out of the scan, which the other tests of the parser pin.
"""

import re

import pytest
from agent_tool_scope_guard import _bash_looks_like_write
from lib.security import split_shell_statements

HIDDEN_WRITE = "echo x > f"

FALSE_STARTS = [
    "echo '<<A'",
    'echo "<<A"',
    "echo 'a' '<<A'",
    "echo \\<<A",
    "cat <<< x",
    "cat <<<x",
    "echo $((1<<A))",
    "echo $(( 1 << N )) done",
    "echo x # <<A",
    "ls  # then <<EOF",
    'cat <<"A"B\nAB',
    # the word after << is not a delimiter bash would read here (found by acceptance 2026-12-02)
    "echo ${x:-<<A}",
    "echo ${x:-<<''A}",
    'echo ${x:-<<""A}',
    "echo $[1<<A]",
    "echo $[1<<''A]",
    "cat <<A{x}",
    "cat <<A$B",
    "cat <<A\\B",
    "cat <<''A",
]

PUNCTUATED_DELIMITERS = ["END-X", "E.X", "A:B", "A/B", "A@B", "A=B", "'END-OF FILE'"]

REAL_HEREDOCS = [
    "cat <<EOF\n" + HIDDEN_WRITE + "\nEOF",
    "cat <<'EOF'\n" + HIDDEN_WRITE + "\nEOF",
    'cat <<"EOF"\n' + HIDDEN_WRITE + "\nEOF",
    "cat <<-EOF\n\t" + HIDDEN_WRITE + "\n\tEOF",
    "cat <<EOF | grep x\n" + HIDDEN_WRITE + "\nEOF",
    "python - <<PY\nprint(1)\nPY",
    'cat <<"A"B\n' + HIDDEN_WRITE + "\nAB",
]


@pytest.mark.parametrize("first_line", FALSE_STARTS)
def test_a_line_that_is_not_a_heredoc_start_hides_nothing(first_line):
    command = first_line + "\n" + HIDDEN_WRITE

    assert HIDDEN_WRITE in split_shell_statements(command)
    assert _bash_looks_like_write(command)


@pytest.mark.parametrize("command", REAL_HEREDOCS)
def test_a_real_heredoc_keeps_its_body_out_of_the_scan(command):
    assert not any(HIDDEN_WRITE in s for s in split_shell_statements(command))


@pytest.mark.parametrize("word", PUNCTUATED_DELIMITERS)
def test_a_delimiter_with_punctuation_is_the_whole_word(word):
    delimiter = word.replace("'", "")
    body = f"cat <<{word}\n{HIDDEN_WRITE}\n{delimiter}"

    # the body stays data, and the line after the terminator is a command again
    assert not any(HIDDEN_WRITE in s for s in split_shell_statements(body))
    assert _bash_looks_like_write(body + "\n" + HIDDEN_WRITE)
    # a line that only starts like the delimiter does not close it
    prefix = re.split(r"[-.:/@=]", delimiter)[0]
    if prefix != delimiter:
        early = f"cat <<{word}\n{prefix}\n{HIDDEN_WRITE}\n{delimiter}"
        assert not any(HIDDEN_WRITE in s for s in split_shell_statements(early))


@pytest.mark.parametrize("space", [" ", "\t", " ", "\x0b"], ids=["space", "tab", "nbsp", "vt"])
@pytest.mark.parametrize("quote", ["'", '"'])
def test_a_quoted_delimiter_with_trailing_whitespace_still_closes(space, quote):
    # bash closes the heredoc at the line `A<space>`; a parser that never closed it dropped the rest
    command = f"cat <<{quote}A{space}{quote}\nbody\nA{space}\n{HIDDEN_WRITE}"

    assert HIDDEN_WRITE in split_shell_statements(command)
    assert _bash_looks_like_write(command)


def test_the_delimiter_is_the_whole_word_with_quotes_removed():
    # bash ends this heredoc at the line AB: the write after it is a command again
    command = 'cat <<"A"B\nbody\nA\nAB\n' + HIDDEN_WRITE

    assert HIDDEN_WRITE in split_shell_statements(command)


def test_text_after_a_real_heredoc_is_still_scanned():
    assert _bash_looks_like_write("cat <<EOF\nbody\nEOF\n" + HIDDEN_WRITE)


@pytest.mark.parametrize(
    "command",
    [
        "git commit -m 'fix <<EOF handling'",
        "git commit -m \"$(cat <<'EOF'\nfix: a > b in the text\nEOF\n)\"",
        "grep -n '<<' file.txt",
        "echo $((1<<3)); ls",
        "cat <<< 'hello' | wc -c",
    ],
)
def test_ordinary_commands_are_not_writes(command):
    assert not _bash_looks_like_write(command)


@pytest.mark.parametrize(
    "command",
    [
        # a quote that stays open over the newline hides the `<<` of the next line; the write after
        # the closing quote is a command again
        'echo "text\n<<A\nmore"; echo x > f',
        "echo 'text\n<<A\nmore'; echo x > f",
        # a heredoc opener inside $( ) inside double quotes is real, and its body is data...
        # ...but the line after the substitution closes is code
        'echo "$(cat <<EOF\nbody\nEOF\n)"\necho x > f',
        # a false start inside a command substitution
        "echo $(echo '<<A')\necho x > f",
    ],
)
def test_quotes_and_substitutions_that_span_lines(command):
    assert _bash_looks_like_write(command)


def test_a_heredoc_inside_a_substitution_keeps_its_body_out_of_the_scan():
    command = "git commit -m \"$(cat <<'EOF'\nfix: a > b\nEOF\n)\""

    assert not any(" > " in s for s in split_shell_statements(command))
