"""Small text helpers."""


def count_lines(text):
    """Return the number of lines in text."""
    return len(text.splitlines())


def join_lines(lines):
    """Join lines with newlines, ending with a final newline."""
    return "\n".join(lines) + "\n"


def indent(text, prefix="    "):
    """Add prefix to the start of every non-empty line."""
    return "\n".join(prefix + line if line else line for line in text.split("\n"))
