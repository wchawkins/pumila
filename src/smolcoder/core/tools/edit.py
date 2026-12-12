"""Search/replace editing, the edit format small models get right most often.

The model sends the exact text to replace and its replacement. Matching is
exact first; if that fails, a match that ignores indentation and trailing
whitespace is tried. When nothing matches, the error quotes the closest
lines in the file so the model can correct its `old_text`.
"""
from __future__ import annotations

import difflib
from dataclasses import dataclass


class EditError(Exception):
    pass


@dataclass
class EditResult:
    new_text: str
    replacements: int
    fuzzy: bool


def apply_edit(original: str, old: str, new: str, replace_all: bool = False) -> EditResult:
    if old == "":
        raise EditError("old_text is empty. To create a file use write_file; to add text, "
                        "include a nearby existing line in old_text and repeat it in new_text.")
    if old == new:
        raise EditError("old_text and new_text are identical; nothing to change.")

    count = original.count(old)
    if count == 1 or (count > 1 and replace_all):
        return EditResult(original.replace(old, new), count, fuzzy=False)
    if count > 1:
        raise EditError(f"old_text matches {count} places. Include more surrounding lines so it matches "
                        "exactly one, or set replace_all to true.")

    fuzzy = _fuzzy_line_match(original, old)
    if fuzzy is not None:
        start, end, indent_fix = fuzzy
        lines = original.splitlines(keepends=True)
        replacement = _reindent(new, indent_fix)
        if replacement and not replacement.endswith("\n") and end < len(lines):
            replacement += "\n"
        return EditResult("".join(lines[:start]) + replacement + "".join(lines[end:]), 1, fuzzy=True)

    raise EditError("old_text was not found in the file." + _closest_hint(original, old))


def _norm(line: str) -> str:
    return line.strip()


def _fuzzy_line_match(original: str, old: str) -> tuple[int, int, tuple[str, str]] | None:
    """Find a unique block of lines equal to `old` when indentation/trailing spaces are ignored.

    Returns (start_line, end_line, (old_indent, file_indent)) so the
    replacement can be re-indented to match the file.
    """
    file_lines = original.splitlines()
    old_lines = old.strip("\n").splitlines()
    if not old_lines:
        return None
    target = [_norm(x) for x in old_lines]
    normed = [_norm(x) for x in file_lines]
    n = len(target)
    hits = [i for i in range(len(normed) - n + 1)
            if normed[i] == target[0] and normed[i:i + n] == target]
    if len(hits) != 1:
        return None
    i = hits[0]
    first_old = next((x for x in old_lines if x.strip()), "")
    first_file = next((x for x in file_lines[i:i + n] if x.strip()), "")
    old_indent = first_old[: len(first_old) - len(first_old.lstrip())]
    file_indent = first_file[: len(first_file) - len(first_file.lstrip())]
    return i, i + n, (old_indent, file_indent)


def _reindent(text: str, indent_fix: tuple[str, str]) -> str:
    old_indent, file_indent = indent_fix
    if old_indent == file_indent:
        return text.strip("\n") + "\n" if text.strip() else ""
    out = []
    for line in text.strip("\n").splitlines():
        if line.startswith(old_indent):
            line = file_indent + line[len(old_indent):]
        elif line.strip():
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


def unified_diff(path: str, before: str, after: str, context: int = 3) -> str:
    return "".join(difflib.unified_diff(
        before.splitlines(keepends=True), after.splitlines(keepends=True),
        fromfile=f"a/{path}", tofile=f"b/{path}", n=context,
    ))
