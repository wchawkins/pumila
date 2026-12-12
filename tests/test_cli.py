from __future__ import annotations

import pytest

from smolcoder.cli.main import build_parser, main


def tc(name, **args):
    return [{"tool_calls": [{"function": {"name": name, "arguments": args}}]}]


@pytest.fixture
def proj(tmp_path, mock_ollama_host, monkeypatch):
    monkeypatch.setenv("OLLAMA_HOST", mock_ollama_host)
    root = tmp_path / "proj"
    root.mkdir()
    (root / "app.py").write_text("def greet():\n    return 'hi'\n")
    return root


def test_run_full_auto_edits_and_exits_zero(proj, mock, capsys):
    mock.SCRIPT[:] = [tc("edit_file", path="app.py", old_text="'hi'", new_text="'hello'"), [{"content": "Done."}]]
    code = main(["run", "-C", str(proj), "--mode", "full-auto", "make", "greet", "say", "hello"])
    out = capsys.readouterr().out
    assert code == 0
    assert "edit_file" in out and "Done." in out and "✓ done" in out
    assert "'hello'" in (proj / "app.py").read_text()
    assert mock.REQUESTS[0]["messages"][1]["content"] == "make greet say hello"


def test_run_without_terminal_declines_edits(proj, mock, capsys):
    mock.SCRIPT[:] = [tc("write_file", path="x.py", content="x"), [{"content": "ok"}]]
    code = main(["run", "-C", str(proj), "write x"])
    out = capsys.readouterr().out
    assert code == 0 and "No terminal for approvals" in out
    assert not (proj / "x.py").exists()


def test_step_limit_exit_code(proj, mock):
    mock.SCRIPT[:] = [tc("list_dir")] * 3
    assert main(["run", "-C", str(proj), "--max-steps", "2", "loop"]) == 2


def test_refuses_home_directory(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert main(["run", "-C", str(tmp_path), "x"]) == 2
    assert "too broad" in capsys.readouterr().err


def test_options_before_subcommand_are_kept():
    args = build_parser().parse_args(["-m", "gemma4:12b-it-qat", "run", "task"])
    assert args.model == "gemma4:12b-it-qat"
    args = build_parser().parse_args(["run", "--mode", "auto-edit", "task"])
    assert args.mode == "auto-edit"
