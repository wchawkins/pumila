"""Settings by this Mac's memory: only a measured tier is applied by itself; setup offers the others."""
from __future__ import annotations

import io

import pytest
from rich.console import Console

from pumila.cli.session import Session
from pumila.cli.setup import Setup
from pumila.core import system
from pumila.core.config import Config, load_config, user_config_path
from pumila.core.llm import OllamaBackend
from pumila.core.models import catalog
from pumila.core.models.catalog import SUGGESTED, TIERS, MachineTier, tier_for
from pumila.core.system import unified_memory_gb as real_unified_memory_gb  # before conftest replaces it


@pytest.fixture
def mac(monkeypatch):
    """An Apple Silicon Mac; set state["ram"] to its memory."""
    state = {"ram": 16.0}
    monkeypatch.setattr(system, "unified_memory_gb", lambda: state["ram"])
    return state


@pytest.fixture
def measured_24(monkeypatch):
    """As if the 24 GB tier had been measured."""
    tiers = tuple(MachineTier(t.min_ram_gb, t.label, t.model, t.num_ctx, True, t.note) if t.min_ram_gb == 23 else t
                  for t in TIERS)
    monkeypatch.setattr(catalog, "TIERS", tiers)


def test_tiers_follow_memory():
    assert tier_for(8).model == "qwen3.5:4b" and tier_for(14.9).num_ctx == 8192
    assert tier_for(16).num_ctx == 16384 and tier_for(15.9).tested
    assert tier_for(24).num_ctx == 32768 and tier_for(48).num_ctx == 32768 and not tier_for(48).tested
    assert tier_for(63.9).num_ctx == 65536 and tier_for(64).tested
    assert tier_for(128).model == "muse-glimmer-1.5:30b-nvfp4"
    assert tier_for(None) == tier_for(16)
    assert all(any(m.name == t.model for m in SUGGESTED) for t in TIERS)     # setup recommends each tier's model


def test_the_measured_tier_is_the_built_in_defaults():
    t = tier_for(16)
    assert (t.model, t.num_ctx) == (Config().model, Config().num_ctx)


@pytest.mark.parametrize("ram", [8.0, 16.0, 24.0, 48.0])
def test_without_a_measured_tier_nothing_changes(mac, ram):
    mac["ram"] = ram
    cfg = load_config()
    assert (cfg.model, cfg.num_ctx) == (Config().model, Config().num_ctx) and not cfg.sources


def test_a_measured_tier_is_applied_and_says_so(mac, measured_24):
    mac["ram"] = 32.0
    cfg = load_config()
    assert cfg.num_ctx == 32768 and cfg.sources == {"num_ctx": "this Mac (32 GB)"}


def test_a_64_gb_mac_gets_its_measured_context_but_keeps_its_model(mac):
    mac["ram"] = 64.0
    cfg = load_config()
    assert cfg.num_ctx == 65536 and cfg.sources == {"num_ctx": "this Mac (64 GB)"}
    assert cfg.model == Config().model          # its model may not be installed: setup offers it instead


def test_your_config_and_the_project_still_decide(mac, measured_24, tmp_path):
    mac["ram"] = 32.0
    user_config_path().write_text("num_ctx = 16384\n", encoding="utf-8")
    assert load_config().num_ctx == 16384
    user_config_path().write_text("", encoding="utf-8")
    (tmp_path / ".pumila").mkdir()
    (tmp_path / ".pumila" / "config.toml").write_text("num_ctx = 65536\n", encoding="utf-8")
    cfg = load_config(tmp_path)
    assert cfg.num_ctx == 32768 and any("only lower it" in n for n in cfg.notes)
    (tmp_path / ".pumila" / "config.toml").write_text("num_ctx = 8192\n", encoding="utf-8")
    assert load_config(tmp_path).num_ctx == 8192


def test_only_apple_silicon_counts(monkeypatch):
    monkeypatch.setattr(system, "total_ram_gb", lambda: 64.0)
    for platform_name, machine, expected in [("linux", "x86_64", None), ("win32", "AMD64", None),
                                             ("darwin", "x86_64", None), ("darwin", "arm64", 64.0)]:
        monkeypatch.setattr(system, "PLATFORM", platform_name)
        monkeypatch.setattr(system.platform, "machine", lambda m=machine: m)
        real_unified_memory_gb.cache_clear()
        assert real_unified_memory_gb() == expected
    real_unified_memory_gb.cache_clear()


async def test_status_names_this_mac(mac, measured_24, tmp_path, mock_ollama_host):
    mac["ram"] = 24.0
    console = Console(file=io.StringIO(), width=200, highlight=False)
    s = Session(load_config(overrides={"ollama_host": mock_ollama_host}), tmp_path, console, interactive=False)
    await s.command("/status")
    assert "[this Mac (24 GB)]" in console.file.getvalue()


def run_setup(host, ask, check_only=False):
    out = io.StringIO()
    return Setup(Console(file=out, width=200, highlight=False), check_only, ask, OllamaBackend(host)), out


def test_an_8_gb_mac_is_offered_a_smaller_context(mac, mock_ollama_host):
    mac["ram"] = 8.0
    asked = []
    s, _ = run_setup(mock_ollama_host, lambda q, d: asked.append(q) or False)
    s.default_context()
    assert "Use an 8K context" in asked[0]


def test_setup_offers_an_unmeasured_context_and_a_no_changes_nothing(mac, mock_ollama_host):
    mac["ram"] = 32.0
    asked = []
    s, out = run_setup(mock_ollama_host, lambda q, d: asked.append((q, d)) or False)
    s.default_context()
    assert asked and "Use a 32K context" in asked[0][0] and asked[0][1] is False      # no is the default
    assert "Not yet measured" in out.getvalue() and load_config().num_ctx == 16384


def test_setup_sets_the_context_after_a_yes(mac, mock_ollama_host):
    mac["ram"] = 32.0
    s, _ = run_setup(mock_ollama_host, lambda q, d: True)
    s.default_context()
    cfg = load_config()
    assert cfg.num_ctx == 32768 and cfg.sources["num_ctx"] == "user config"


def never(question, default):
    raise AssertionError(f"unexpected question: {question}")


@pytest.mark.parametrize("ram", [16.0, None])
def test_setup_asks_nothing_on_a_measured_or_unknown_machine(mac, mock_ollama_host, ram):
    mac["ram"] = ram
    s, out = run_setup(mock_ollama_host, never)
    s.default_context()
    assert out.getvalue() == ""


def test_setup_leaves_a_context_you_set_and_check_only_reports(mac, mock_ollama_host):
    mac["ram"] = 32.0
    s, out = run_setup(mock_ollama_host, never, check_only=True)
    s.default_context()
    assert "a 32K context" in out.getvalue()
    user_config_path().write_text("num_ctx = 20000\n", encoding="utf-8")
    s, out = run_setup(mock_ollama_host, never)
    s.default_context()
    assert out.getvalue() == ""
