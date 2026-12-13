"""Search/replace editing, the edit format small models get right most often.

The model sends the exact text to replace and its replacement. Matching is
exact first. If that fails, looser matches are tried, each only when it finds
exactly one place, to forgive the slips small models make when copying text:
  1. line-number prefixes copied from read_file ("   12| ") are dropped;
  2. indentation and trailing whitespace are ignored;
  3. blank lines are ignored as well (models often collapse two blank lines into one).
When nothing matches, the error quotes the closest lines in the file so the
model can correct its `old_text`.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass


class EditError(Exception):
    pass


@dataclass
class EditResult:
    new_text: str
    replacements: int
    fuzzy: bool
    note: str = ""       # how a loose match differed, for the tool's reply


_LINE_NUMBER = re.compile(r"^\s*\d+\| ?")


def _strip_line_numbers(text: str) -> str | None:
    """Text without read_file's "   12| " prefixes, if every non-blank line has one."""
    lines = text.split("\n")
    nonblank = [x for x in lines if x.strip()]
    if not nonblank or not all(_LINE_NUMBER.match(x) for x in nonblank):
        return None
    return "\n".join(_LINE_NUMBER.sub("", x, count=1) for x in lines)


# Seen in the evals: a model sure its code was broken "rewrote" it with the same text, again and again.
NO_CHANGE = ("old_text and new_text are identical; nothing to change.\n"
             "Your new_text is exactly the text it would replace, so the file would stay as it is. If something "
             "still looks wrong, it isn't in this text: run the tests or re-read the file to find where it is.")


def apply_edit(original: str, old: str, new: str, replace_all: bool = False) -> EditResult:
    if old == "":
        raise EditError("old_text is empty. To create a file use write_file; to add text, "
                        "include a nearby existing line in old_text and repeat it in new_text.")
    if old == new:
        raise EditError(NO_CHANGE)

    notes = []
    if old not in original:
        stripped = _strip_line_numbers(old)
        if stripped is not None:
            old = stripped
            new = _strip_line_numbers(new) or new
            notes.append("removed copied line numbers")
            if old == new:
                raise EditError(NO_CHANGE)

    count = original.count(old)
    if count == 1 or (count > 1 and replace_all):
        return EditResult(original.replace(old, new), count, fuzzy=bool(notes), note=", ".join(notes))
    if count > 1:
        raise EditError(f"old_text matches {count} places. Include more surrounding lines so it matches "
                        "exactly one, or set replace_all to true.")

    fuzzy = _fuzzy_line_match(original, old)
    if fuzzy is not None:
        notes.append("ignored indentation and trailing spaces")
    else:
        fuzzy = _fuzzy_line_match(original, old, skip_blank=True)
        if fuzzy is not None:
            notes.append("ignored indentation and blank lines")
    if fuzzy is not None:
        start, end, indent_fix = fuzzy
        lines = original.splitlines(keepends=True)
        replacement = _reindent(new, indent_fix)
        if replacement and not replacement.endswith("\n") and end < len(lines):
            replacement += "\n"
        return EditResult("".join(lines[:start]) + replacement + "".join(lines[end:]), 1, fuzzy=True,
                          note=", ".join(notes))

    raise EditError("old_text was not found in the file." + _closest_hint(original, old))


def _norm(line: str) -> str:
    return line.strip()


def _fuzzy_line_match(original: str, old: str,
                      skip_blank: bool = False) -> tuple[int, int, tuple[str, str]] | None:
    """Find a unique block of lines equal to `old` when indentation/trailing spaces are ignored.

    With skip_blank, blank lines are ignored on both sides too, so the block
    may hold more or fewer blank lines than `old`. Returns (start_line,
    end_line, (old_indent, file_indent)) so the replacement can be
    re-indented to match the file.
    """
    file_lines = original.splitlines()
    old_lines = old.strip("\n").splitlines()
    if skip_blank:
        old_lines = [x for x in old_lines if x.strip()]
    if not old_lines:
        return None
    target = [_norm(x) for x in old_lines]
    # positions[k] is the file line behind normed[k]
    positions = [i for i, x in enumerate(file_lines) if x.strip()] if skip_blank else list(range(len(file_lines)))
    normed = [_norm(file_lines[i]) for i in positions]
    n = len(target)
    hits = [k for k in range(len(normed) - n + 1)
            if normed[k] == target[0] and normed[k:k + n] == target]
    if len(hits) != 1:
        return None
    i, end = positions[hits[0]], positions[hits[0] + n - 1] + 1
    first_old = next((x for x in old_lines if x.strip()), "")
    first_file = next((x for x in file_lines[i:end] if x.strip()), "")
    old_indent = first_old[: len(first_old) - len(first_old.lstrip())]
    file_indent = first_file[: len(first_file) - len(first_file.lstrip())]
    return i, end, (old_indent, file_indent)


def _reindent(text: str, indent_fix: tuple[str, str]) -> str:
    old_indent, file_indent = indent_fix
    out = []
    for line in text.strip("\n").splitlines():
        if not line.strip():
            line = ""                       # no stray whitespace on blank lines
        elif old_indent == file_indent:
            pass
        elif line.startswith(old_indent):
            line = file_indent + line[len(old_indent):]
        else:
            line = file_indent + line.lstrip()
        out.append(line)
    return "\n".join(out) + "\n" if out else ""


def _closest_hint(original: str, old: str, context: int = 2) -> str:
    file_lines = original.splitlines()
    old_lines = [x for x in old.strip("\n").splitlines() if x.strip()]
    if not file_lines or not old_lines:
        return ""
    anchor = old_lines[0].strip()
    scores = [(difflib.SequenceMatcher(None, anchor, line.strip()).ratio(), i)
              for i, line in enumerate(file_lines)]
    best, idx = max(scores)
    if best < 0.5:
        return " Read the file again (read_file) and copy old_text exactly."
    lo, hi = max(0, idx - context), min(len(file_lines), idx + len(old_lines) + context)
    snippet = "\n".join(f"{n + 1:>5}| {file_lines[n]}" for n in range(lo, hi))
    return (f" The closest text is near line {idx + 1}:\n{snippet}\n"
            "Copy old_text exactly from the file (without the line numbers).")


def to_lf(text: str) -> tuple[str, bool]:
    """The text with CRLF line endings as LF, and whether it was CRLF throughout.

    Edits are matched and diffed on LF text (models write LF), then written back with
    the file's own line endings (`restore_endings`), so a CRLF file stays CRLF. A file
    that mixes both is left as it is.
    """
    crlf = text.count("\r\n")
    if crlf and crlf == text.count("\n"):
        return text.replace("\r\n", "\n"), True
    return text, False


def restore_endings(text: str, crlf: bool) -> str:
    """LF text back in the file's line endings (see `to_lf`)."""
    if not crlf:
        return text
    return text.replace("\r\n", "\n").replace("\n", "\r\n")


def unified_diff(path: str, before: str, after: str, context: int = 3) -> str:
    before, after = before.replace("\r\n", "\n"), after.replace("\r\n", "\n")   # a stray \r garbles terminals
    return "".join(difflib.unified_diff(
        before.splitlines(keepends=True), after.splitlines(keepends=True),
        fromfile=f"a/{path}", tofile=f"b/{path}", n=context,
    ))
