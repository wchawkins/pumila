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


# Seen in the baseline evals: gemma4 collapsed two blank lines into one line holding a space (29 of 31 misses).
SETTINGS = ('import os\n\nTIMEOUT = os.environ.get("APP_TIMEOUT", 30)\n\n\n'
            "def deadline(start):\n    return start + TIMEOUT\n")


def test_blank_lines_collapsed_still_match():
    old = 'import os\n \nTIMEOUT = os.environ.get("APP_TIMEOUT", 30)\n \ndef deadline(start):\n'
    new = 'import os\n \nTIMEOUT = int(os.environ.get("APP_TIMEOUT", 30))\n \ndef deadline(start):\n'
    r = apply_edit(SETTINGS, old, new)
    assert r.new_text == ('import os\n\nTIMEOUT = int(os.environ.get("APP_TIMEOUT", 30))\n\ndef deadline(start):\n'
                          "    return start + TIMEOUT\n")
    assert r.fuzzy and "blank lines" in r.note


def test_blank_line_match_must_be_unique():
    text = "a = 1\n\nb = 2\n# again\na = 1\n\n\nb = 2\n"    # two places once blank lines are ignored
    with pytest.raises(EditError, match="not found"):
        apply_edit(text, "a = 1\nb = 2", "a = 3\nb = 4")
    assert apply_edit(text.replace("# again\na = 1", "# again\nc = 1"), "a = 1\nb = 2", "a = 3\nb = 4").new_text \
        .startswith("a = 3\nb = 4\n# again")


def test_copied_line_numbers_are_removed():
    old = '    3| TIMEOUT = os.environ.get("APP_TIMEOUT", 30)'
    new = '    3| TIMEOUT = int(os.environ.get("APP_TIMEOUT", 30))'
    r = apply_edit(SETTINGS, old, new)
    assert 'TIMEOUT = int(os.environ.get("APP_TIMEOUT", 30))\n' in r.new_text and "3|" not in r.new_text
    assert "line numbers" in r.note
    # new_text without the prefixes is used as written
    r = apply_edit(SETTINGS, old, 'TIMEOUT = 5')
    assert "TIMEOUT = 5\n" in r.new_text


def test_exact_match_has_no_note():
    r = apply_edit(SETTINGS, "return start + TIMEOUT", "return start + TIMEOUT * 2")
    assert not r.fuzzy and r.note == ""
