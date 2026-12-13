"""Checks that keep smolcoder working beyond macOS and Linux."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from smolcoder.core.llm.ollama import _normalise_host
from smolcoder.core.tools.sandbox import too_broad

SRC = Path(__file__).resolve().parent.parent / "src" / "smolcoder"


def _calls():
    for path in sorted(SRC.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                yield f"{path.relative_to(SRC)}:{node.lineno}", node


def _name(func: ast.expr) -> str:
    if isinstance(func, ast.Attribute):
        os_open = isinstance(func.value, ast.Name) and func.value.id == "os" and func.attr == "open"
        return "os.open" if os_open else func.attr      # os.open takes flags, not an encoding
    return func.id if isinstance(func, ast.Name) else ""


def _binary(node: ast.Call) -> bool:
    modes = [a for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
    modes += [k.value for k in node.keywords if k.arg == "mode"]
    return any(isinstance(m, ast.Constant) and "b" in str(m.value) for m in modes)


def test_text_io_names_its_encoding():
    """Without encoding=, Python uses the locale's: cp1252 on most Windows machines, which garbles UTF-8
    files and fails on characters it can't encode. (ruff's unspecified-encoding rule is preview-only and
    doesn't see Path.read_text.)"""
    missing = []
    for where, node in _calls():
        name = _name(node.func)
        kws = {k.arg for k in node.keywords}
        text_run = name == "run" and any(k.arg == "text" for k in node.keywords)
        if name in ("read_text", "write_text", "open", "fdopen") or text_run:
            if "encoding" not in kws and not _binary(node):
                missing.append(where)
    assert not missing, f"text I/O without encoding=: {missing}"


@pytest.mark.parametrize(("value", "url"), [
    ("http://localhost:11434", "http://localhost:11434"),
    ("localhost:11434", "http://localhost:11434"),
    ("0.0.0.0", "http://127.0.0.1:11434"),               # common on Windows; it can't connect to 0.0.0.0
    ("0.0.0.0:11434", "http://127.0.0.1:11434"),
    ("[::]:11434", "http://127.0.0.1:11434"),
    (":11434", "http://127.0.0.1:11434"),
    ("myhost", "http://myhost:11434"),                    # no scheme: Ollama's port
    ("http://myhost", "http://myhost"),                   # a scheme: its own port, as Ollama does
    ("https://ollama.example/", "https://ollama.example"),
    ("http://[::1]:11434", "http://[::1]:11434"),
])
def test_ollama_host_is_read_like_ollama_reads_it(value, url):
    assert _normalise_host(value) == url


def test_filesystem_roots_and_home_are_too_broad(tmp_path):
    assert too_broad(Path(Path.cwd().anchor)) and too_broad(Path.home())
    assert not too_broad(tmp_path)
