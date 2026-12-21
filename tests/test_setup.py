"""`pumila setup`: what it reports, what it asks, and that it changes nothing without a yes."""
from __future__ import annotations

import io

import pytest
from rich.console import Console

from pumila.cli import setup as setup_mod
from pumila.cli.main import main
from pumila.cli.setup import Setup
from pumila.core import system
from pumila.core.config import load_config, set_user_setting, user_config_path
from pumila.core.llm import OllamaBackend
from pumila.core.models.catalog import SUGGESTED, optional_extras, recommended


class Answers:
    """Scripted answers to setup's questions; records what was asked."""

    def __init__(self, **answers: bool):
        self.answers = answers          # a word in the question -> the answer
        self.asked: list[str] = []

    def __call__(self, question: str, default: bool) -> bool:
        self.asked.append(question)
        for word, answer in self.answers.items():
            if word in question:
                return answer
        raise AssertionError(f"unexpected question: {question}")


def never(question: str, default: bool) -> bool:
    raise AssertionError(f"--check must not ask anything: {question}")


@pytest.fixture
def machine(monkeypatch):
    """A 16 GB machine with room to spare, git installed, not Windows."""
    state = {"ram": 16.0, "disk": 100.0}
    monkeypatch.setattr(system, "total_ram_gb", lambda: state["ram"])
    monkeypatch.setattr(system, "free_disk_gb", lambda p: state["disk"])
    monkeypatch.setattr(setup_mod.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(system, "PLATFORM", "linux")
    return state


def run(host, check_only=False, ask=never):
    out = io.StringIO()
    s = Setup(Console(file=out, width=200, highlight=False), check_only, ask, OllamaBackend(host))
    return s, out


def drop_model(mock, name):
    mock.MODELS[:] = [m for m in mock.MODELS if m["name"] != name]


async def test_check_reports_a_ready_machine_without_asking(mock_ollama_host, machine):
    s, out = run(mock_ollama_host, check_only=True)
    assert await s.run() == 0
    text = out.getvalue()
    assert "Ollama mock is running" in text and "16 GB memory, 100 GB free" in text
    assert "qwen3.5:9b (7.6 GB, best all-rounder; tested) is installed" in text and "Ready." in text


async def test_check_names_what_is_missing_and_changes_nothing(mock_ollama_host, mock, machine):
    drop_model(mock, "qwen3.5:9b")
    drop_model(mock, "gemma4:12b-it-qat")
    s, out = run(mock_ollama_host, check_only=True)
    assert await s.run() == 1
    text = out.getvalue()
    assert "qwen3.5:9b (7.6 GB" in text and "isn't installed" in text and "Optional: gemma4:12b-it-qat" in text
    assert "Run pumila setup to fix them" in text
    assert not any(m["name"] == "qwen3.5:9b" for m in mock.MODELS)


async def test_downloads_the_recommended_model_after_a_yes(mock_ollama_host, mock, machine):
    drop_model(mock, "qwen3.5:9b")
    drop_model(mock, "gemma4:12b-it-qat")
    answers = Answers(**{"qwen3.5:9b": True, "gemma4": False})
    s, out = run(mock_ollama_host, ask=answers)
    assert await s.run() == 0
    assert answers.asked == ["Download qwen3.5:9b (7.6 GB)?", "Download gemma4:12b-it-qat (7.2 GB), optional?"]
    assert any(m["name"] == "qwen3.5:9b" for m in mock.MODELS)
    assert not any(m["name"] == "gemma4:12b-it-qat" for m in mock.MODELS)
    assert "Downloaded qwen3.5:9b" in out.getvalue()


async def test_a_no_leaves_the_model_missing(mock_ollama_host, mock, machine):
    drop_model(mock, "qwen3.5:9b")
    s, out = run(mock_ollama_host, ask=Answers(**{"qwen3.5:9b": False}))
    assert await s.run() == 1
    assert not any(m["name"] == "qwen3.5:9b" for m in mock.MODELS)


async def test_a_small_machine_gets_the_small_model_and_can_make_it_the_default(mock_ollama_host, mock, machine):
    machine["ram"] = 8.0
    answers = Answers(**{"qwen3.5:4b (4.0 GB)": True, "by default": True})
    s, out = run(mock_ollama_host, ask=answers)
    assert await s.run() == 0
    assert answers.asked[0] == "Download qwen3.5:4b (4.0 GB)?" and "Use qwen3.5:4b by default" in answers.asked[1]
    assert "not tested on pumila's evals" in out.getvalue()
    assert load_config().model == "qwen3.5:4b"


async def test_a_64_gb_mac_is_offered_muse_and_can_make_it_the_default(mock_ollama_host, mock, machine):
    machine["ram"] = 64.0
    answers = Answers(**{"muse-glimmer-1.5:30b-nvfp4 (19.3 GB)": True, "optional": False, "by default": True})
    s, out = run(mock_ollama_host, ask=answers)
    await s.run()                     # the mock reports no tools for a model it doesn't know: not checked here
    assert answers.asked[0] == "Download muse-glimmer-1.5:30b-nvfp4 (19.3 GB)?"
    assert "Use muse-glimmer-1.5:30b-nvfp4 by default" in answers.asked[-1]
    assert load_config().model == "muse-glimmer-1.5:30b-nvfp4"


async def test_little_disk_space_is_pointed_out(mock_ollama_host, mock, machine):
    drop_model(mock, "qwen3.5:9b")
    machine["disk"] = 5.0
    s, out = run(mock_ollama_host, ask=Answers(**{"qwen3.5:9b": False, "gemma4": False}))
    await s.run()
    assert "Only 5 GB free: qwen3.5:9b needs 7.6 GB." in out.getvalue()


async def test_missing_ollama_shows_its_installer_and_runs_it_only_after_a_yes(monkeypatch, machine):
    monkeypatch.setattr(system, "ollama_binary", lambda: None)
    ran = []
    monkeypatch.setattr(setup_mod.subprocess, "run", lambda cmd, check: ran.append(cmd))

    async def no_ollama(self, seconds):
        return None
    monkeypatch.setattr(Setup, "_wait_for_ollama", no_ollama)
    closed = "http://127.0.0.1:9"                 # nothing listens there

    s, out = run(closed, ask=Answers(installer=False))
    assert await s.run() == 1 and ran == []
    text = out.getvalue()
    assert "Ollama isn't installed" in text and "curl -fsSL https://ollama.com/install.sh | sh" in text
    assert "https://ollama.com/download" in text

    s, out = run(closed, ask=Answers(installer=True))
    await s.run()
    assert ran == [["/bin/sh", "-c", "curl -fsSL https://ollama.com/install.sh | sh"]]


async def test_check_never_runs_the_installer(monkeypatch, machine):
    monkeypatch.setattr(system, "ollama_binary", lambda: None)
    monkeypatch.setattr(setup_mod.subprocess, "run", lambda *a, **k: pytest.fail("ran the installer"))
    s, _ = run("http://127.0.0.1:9", check_only=True)
    assert await s.run() == 1


def test_the_installer_is_ollamas_own(monkeypatch):
    monkeypatch.setattr(system, "PLATFORM", "win32")
    assert system.ollama_install_command()[-1] == "irm https://ollama.com/install.ps1 | iex"
    monkeypatch.setattr(system, "PLATFORM", "darwin")
    assert system.ollama_install_command()[-1] == "curl -fsSL https://ollama.com/install.sh | sh"


def test_this_machine_can_be_read(tmp_path):
    ram = system.total_ram_gb()
    assert ram is not None and ram > 1
    assert (system.free_disk_gb(tmp_path / "not" / "made") or 0) > 0


def test_the_command_line_asks_and_a_no_changes_nothing(mock_ollama_host, mock, monkeypatch, machine, capsys):
    monkeypatch.setenv("OLLAMA_HOST", mock_ollama_host)
    drop_model(mock, "qwen3.5:9b")
    asked = []
    monkeypatch.setattr("builtins.input", lambda q: asked.append(q) or "n")
    assert main(["setup"]) == 1
    assert asked[0] == "Download qwen3.5:9b (7.6 GB)? [Y/n] "
    assert not any(m["name"] == "qwen3.5:9b" for m in mock.MODELS)


def test_without_anyone_to_answer_nothing_changes(mock_ollama_host, mock, monkeypatch, machine):
    monkeypatch.setenv("OLLAMA_HOST", mock_ollama_host)
    drop_model(mock, "qwen3.5:9b")

    def eof(question):
        raise EOFError
    monkeypatch.setattr("builtins.input", eof)
    assert main(["setup"]) == 1
    assert not any(m["name"] == "qwen3.5:9b" for m in mock.MODELS)


def test_recommendations_follow_memory():
    assert recommended(16).name == "qwen3.5:9b" and recommended(15.9).name == "qwen3.5:9b"
    assert recommended(None).name == "qwen3.5:9b"
    assert recommended(8).name == "qwen3.5:4b" and optional_extras(8) == []
    assert [m.name for m in optional_extras(32)] == ["gemma4:12b-it-qat"]
    assert [m.name for m in optional_extras(16)] == ["gemma4:12b-it-qat"]    # not a 36 GB model
    assert recommended(64).name == "muse-glimmer-1.5:30b-nvfp4" and recommended(48).name == "qwen3.5:9b"
    assert [m.name for m in optional_extras(64)] == ["qwen3.5:9b", "gemma4:12b-it-qat", "qwen4:35b-a3b-nvfp4"]
    assert sum(m.default for m in SUGGESTED) == 1


def test_setting_the_default_model_keeps_the_rest_of_the_config():
    path = user_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('mode = "auto-edit"\n\n[router]\nmodel = "qwen3.5:0.8b"\n', encoding="utf-8")
    set_user_setting("model", "qwen3.5:4b")
    cfg = load_config()
    assert cfg.model == "qwen3.5:4b" and cfg.mode == "auto-edit" and cfg.router == {"model": "qwen3.5:0.8b"}
    set_user_setting("model", "gemma4:e4b")                # replaced, not added twice
    text = path.read_text(encoding="utf-8")
    assert text.count("model = ") == 2 and load_config().model == "gemma4:e4b"


def test_the_command_line(mock_ollama_host, monkeypatch, machine, capsys):
    monkeypatch.setenv("OLLAMA_HOST", mock_ollama_host)
    assert main(["setup", "--check"]) == 0
    assert "Ready." in capsys.readouterr().out


def test_the_web_ui_gets_the_same_list(mock_ollama_host):
    from fastapi.testclient import TestClient

    from pumila.server.app import create_app
    app = create_app(OllamaBackend(mock_ollama_host), token="t", extra_hosts=("testserver",))
    with TestClient(app) as c:
        r = c.get("/api/models/suggested", headers={"Authorization": "Bearer t"})
    assert r.status_code == 200
    assert [m["name"] for m in r.json()] == [m.name for m in SUGGESTED]
    assert r.json()[0] == {"name": "qwen3.5:9b", "size_gb": 7.6, "min_ram_gb": 16, "note": "best all-rounder",
                           "tested": True, "default": True}


@pytest.mark.parametrize(("ram", "big"), [(16.0, False), (64.0, True)])
def test_the_web_ui_suggests_only_what_fits_this_mac(mock_ollama_host, monkeypatch, ram, big):
    from fastapi.testclient import TestClient

    from pumila.server.app import create_app
    monkeypatch.setattr(system, "unified_memory_gb", lambda: ram)
    app = create_app(OllamaBackend(mock_ollama_host), token="t", extra_hosts=("testserver",))
    with TestClient(app) as c:
        names = [m["name"] for m in c.get("/api/models/suggested", headers={"Authorization": "Bearer t"}).json()]
    assert "qwen3.5:9b" in names
    assert ("muse-glimmer-1.5:30b-nvfp4" in names) is big and ("qwen4:35b-a3b-nvfp4" in names) is big
