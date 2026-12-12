from __future__ import annotations

import pytest

from smolcoder.core.tools.edit import EditError, apply_edit, unified_diff

SRC = """def add(a, b):
    return a + b


def sub(a, b):
    return a - b
"""


def test_exact_single_match():
    r = apply_edit(SRC, "    return a + b\n", "    return a + b  # sum\n")
    assert "return a + b  # sum" in r.new_text and r.replacements == 1 and not r.fuzzy


def test_multiple_matches_need_more_context():
    text = "x = 1\nx = 1\n"
    with pytest.raises(EditError, match="matches 2 places"):
        apply_edit(text, "x = 1", "x = 2")
    assert apply_edit(text, "x = 1", "x = 2", replace_all=True).new_text == "x = 2\nx = 2\n"


def test_indentation_tolerant_match_reindents_replacement():
    # Model dropped the indentation of the body.
    old = "def sub(a, b):\nreturn a - b"
    new = "def sub(a, b):\n    return b - a"
    r = apply_edit(SRC, old, new)
    assert r.fuzzy
    assert "def sub(a, b):\n    return b - a\n" in r.new_text
    assert "def add(a, b):\n    return a + b\n" in r.new_text


def test_trailing_whitespace_tolerated():
    r = apply_edit(SRC, "def add(a, b):   \n    return a + b   ", "def add(a, b, c=0):\n    return a + b + c")
    assert "def add(a, b, c=0):\n    return a + b + c\n" in r.new_text


def test_not_found_quotes_closest_lines():
    with pytest.raises(EditError) as e:
        apply_edit(SRC, "def subtract(a, b):\n    return a - b", "x")
    msg = str(e.value)
    assert "not found" in msg and "def sub(a, b):" in msg and "line 5" in msg


def test_not_found_with_nothing_similar():
    with pytest.raises(EditError, match="Read the file again"):
        apply_edit(SRC, "class Unrelated:\n    zzz = 1", "x")


@pytest.mark.parametrize("old,new", [("", "x"), ("same", "same")])
def test_rejects_empty_or_noop(old, new):
    with pytest.raises(EditError):
        apply_edit("same\n", old, new)


def test_deletion():
    r = apply_edit(SRC, "\n\ndef sub(a, b):\n    return a - b\n", "\n")
    assert "sub" not in r.new_text


def test_unified_diff():
    d = unified_diff("m.py", "a\nb\n", "a\nc\n")
    assert "--- a/m.py" in d and "-b" in d and "+c" in d
