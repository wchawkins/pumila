"""The router: cheap rules first, a classifier only when it could change the answer, and no needless swaps."""
from __future__ import annotations

import pytest

from smolcoder.core.llm import OllamaBackend
from smolcoder.core.router import Router, rule_category
from tests.test_agent import collect, make_agent, say, types

CTX = 16384
SPLIT_ROLES = {"debug": ["gemma4:12b-it-qat", "qwen3.5:9b"], "code_edit": ["qwen3.5:9b", "gemma4:12b-it-qat"]}


def classifier_calls(mock):
    return [r for r in mock.REQUESTS if r.get("format")]


@pytest.mark.parametrize("task,category", [
    ("Fix the crash when the config file is missing", "debug"),
    ("Add a --verbose flag to the CLI", "code_edit"),
    ("Explain how the checkpoint module works", "explain"),
    ("Propose an architecture for plugin support", "plan"),
    ("What's a monad?", "quick"),
    ("The greet command prints nothing when I pass --name, why?", None),   # about the code: not "quick"
    ("Make it nicer", None),
    ("Add error handling", None),          # mixed signals -> unsure
])
def test_rule_category(task, category):
    assert rule_category(task)[0] == category


@pytest.fixture
def proj(tmp_path):
    (tmp_path / "app.py").write_text("x = 1\n")
    return tmp_path


@pytest.fixture
def backend(mock_ollama_host):
    return OllamaBackend(mock_ollama_host)


async def test_explicit_mention_wins(backend, mock):
    r = Router(backend)
    d = await r.route("@property is odd here, use @gemma4 please", "qwen3.5:9b", "qwen3.5:9b", CTX)
    assert d.model == "gemma4:12b-it-qat" and "@gemma4" in d.reason
    d = await r.route("refactor with @qwen3.5:9b", "gemma4:12b-it-qat", "qwen3.5:9b", CTX)
    assert d.model == "qwen3.5:9b"


async def test_models_without_tools_are_never_chosen(backend, mock):
    d = await Router(backend).route("@nothink:1b do it", None, "qwen3.5:9b", CTX)
    assert d.model == "qwen3.5:9b"


async def test_classifier_skipped_when_it_cannot_change_the_answer(backend, mock):
    d = await Router(backend).route("Make it nicer", "qwen3.5:9b", "qwen3.5:9b", CTX)
    assert d.model == "qwen3.5:9b" and "every kind of task" in d.reason
    assert classifier_calls(mock) == []


async def test_classifier_uses_loaded_model_at_same_num_ctx(backend, mock):
    await backend.load("qwen3.5:9b", CTX)
    mock.LOADS.clear()
    mock.CLASSIFY["category"] = "code_edit"
    d = await Router(backend, roles=SPLIT_ROLES).route("Make it nicer", "qwen3.5:9b", "qwen3.5:9b", CTX)
    assert d.category == "code_edit" and d.model == "qwen3.5:9b" and "classified" in d.reason
    [call] = classifier_calls(mock)
    assert call["model"] == "qwen3.5:9b" and call["options"]["num_ctx"] == CTX
    assert mock.LOADS == []          # no reload, no swap


async def test_no_classifier_if_it_would_reload(backend, mock):
    d = await Router(backend, roles=SPLIT_ROLES).route("Make it nicer", "qwen3.5:9b", "qwen3.5:9b", CTX,
                                                       loaded_ctx=8192)   # e.g. loaded by the chat tab at 8K
    assert d.model == "qwen3.5:9b" and "reloading" in d.reason and classifier_calls(mock) == []


async def test_dedicated_classifier_uses_small_context(backend, mock):
    mock.CLASSIFY["category"] = "debug"
    d = await Router(backend, roles=SPLIT_ROLES, classifier_model="nothink:1b").route(
        "Make it nicer", "qwen3.5:9b", "qwen3.5:9b", CTX, loaded_ctx=CTX)
    [call] = classifier_calls(mock)
    assert call["model"] == "nothink:1b" and call["options"]["num_ctx"] == 2048
    assert d.category == "debug" and d.model == "qwen3.5:9b"     # gemma ranks first, but within the margin


async def test_no_classifier_when_nothing_is_loaded(backend, mock):
    d = await Router(backend, roles=SPLIT_ROLES).route("Make it nicer", None, "qwen3.5:9b", CTX)
    assert d.model == "qwen3.5:9b" and classifier_calls(mock) == []


async def test_switch_margin(backend, mock):
    # gemma is second for code edits (score 0.85 vs 1.0): within the default margin, so keep it loaded.
    d = await Router(backend).route("Add a --verbose flag", "gemma4:12b-it-qat", "qwen3.5:9b", CTX)
    assert d.model == "gemma4:12b-it-qat" and "keeping the loaded model" in d.reason and "~5 s" in d.reason
    # With a tighter margin the better model is worth the swap.
    d = await Router(backend, switch_margin=0.1).route("Add a --verbose flag", "gemma4:12b-it-qat", "qwen3.5:9b", CTX)
    assert d.model == "qwen3.5:9b" and "ranks best" in d.reason


async def test_images_go_to_a_vision_model(backend, mock):
    mock.CAPABILITIES["qwen3.5:9b"] = ["completion", "tools"]
    try:
        d = await Router(backend).route("what's in this screenshot?", "qwen3.5:9b", "qwen3.5:9b", CTX, has_images=True)
    finally:
        mock.CAPABILITIES["qwen3.5:9b"] = ["completion", "tools", "thinking", "vision"]
    assert d.model == "gemma4:12b-it-qat" and d.category == "vision"


async def test_agent_auto_routes_once_per_task(mock_ollama_host, mock, proj):
    agent = make_agent(mock_ollama_host, proj, model="auto", router={"roles": SPLIT_ROLES})
    assert agent.auto and agent.model == "qwen3.5:9b"
    mock.SCRIPT[:] = [say("Found it.")]
    events = await collect(agent, "Fix the crash in app.py")       # debug -> gemma ranks first
    assert types(events) == ["route", "content", "done"]
    assert events[0].model == "gemma4:12b-it-qat" and "debug" in events[0].reason
    assert agent.model == "gemma4:12b-it-qat"
    assert list(mock.LOADED) == ["gemma4:12b-it-qat"]              # still one model in memory
    assert [r["model"] for r in mock.REQUESTS] == ["gemma4:12b-it-qat"]

    agent.set_model("qwen3.5:9b")
    assert not agent.auto
    mock.SCRIPT[:] = [say("ok")]
    assert "route" not in types(await collect(agent, "Fix the crash again"))


def test_router_config_from_user_toml(tmp_path, monkeypatch):
    from smolcoder.core.config import load_config
    cfg_file = tmp_path / "config.toml"
    cfg_file.write_text('model = "auto"\n[router]\nswitch_margin = 0.05\nroles = { debug = ["gemma4:12b-it-qat"] }\n')
    monkeypatch.setenv("SMOLCODER_CONFIG", str(cfg_file))
    cfg = load_config(tmp_path)
    assert cfg.model == "auto" and cfg.router["switch_margin"] == 0.05
    (tmp_path / ".smolcoder").mkdir()
    (tmp_path / ".smolcoder" / "config.toml").write_text('[router]\nmodel = "x"\n')
    assert any("router" in n for n in load_config(tmp_path).notes)   # a project can't change the router
