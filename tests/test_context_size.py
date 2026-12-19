"""/context <size> and the step-down when the model runs out of GPU memory (core/context_size.py)."""
from __future__ import annotations

from dataclasses import replace

import pytest

from pumila.core import context_size
from pumila.core.context_size import label, memory_warning, parse_size, step_down
from pumila.evals import EvalResult

from .test_agent import collect, make_agent, say, tc, types

# What a 16 GB Mac's runner reported when a 32K context ran it out of memory (results.jsonl, 2026-12-13).
METAL_OOM = ("mlx runner failed: panic: mlx: [METAL] Command buffer execution failed: Insufficient Memory "
             "(00000008:kIOGPUCommandBufferCallbackErrorOutOfMemory). at /Users/runner/work/ollama/ollama/build/"
             "darwin-sources/_deps/mlx-c-src/mlx/c/transforms.c")


@pytest.fixture
def proj(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "app.py").write_text("def greet():\n    return 'hi'\n")
    return root


@pytest.mark.parametrize(("text", "n"), [("32k", 32768), ("32K", 32768), ("32768", 32768), ("1.5k", 1536),
                                         ("128k", 131072), ("65,536", 65536), (" 8k ", 8192)])
def test_sizes_parse(text, n):
    assert parse_size(text) == n


@pytest.mark.parametrize("text", ["", "big", "32kb", "-8k", "1.3", "32 m"])
def test_non_sizes_dont(text):
    assert parse_size(text) is None


def test_labels_and_step_downs():
    assert (label(32768), label(131072), label(5000)) == ("32K", "128K", "5,000")
    assert step_down(32768) == 16384 and step_down(131072) == 65536
    assert step_down(12288) == 8192                     # never below the floor
    assert step_down(8192) is None and step_down(4096) is None


def test_memory_warning_follows_the_measured_tiers():
    assert memory_warning(16384, 16) == ""                       # what's measured to work on 16 GB
    note = memory_warning(32768, 16)
    assert "16K is the largest size measured to work on a Mac with 16 GB" in note and "steps back down" in note
    assert "haven't been measured on a Mac with 32 GB" in memory_warning(65536, 32)
    assert memory_warning(32768, 32) == ""                       # the 24–48 GB tier's size
    assert memory_warning(131072, 64) == ""                      # 128K was measured on 64 GB, past its 64K default
    assert "128K is the largest size measured to work on a Mac with 64 GB or more" in memory_warning(262144, 64)
    assert memory_warning(1_048_576, None) == ""                 # not Apple Silicon: nothing to go on


# ---------------------------------------------------------------- Agent.set_context

async def test_set_context_changes_the_session_and_the_next_load(mock_ollama_host, mock, proj):
    mock.SCRIPT[:] = [say("Hi.")]
    agent = make_agent(mock_ollama_host, proj, mode="read-only")
    ok, message = await agent.set_context("32k")
    assert ok and agent.config.num_ctx == 32768 and agent.start_config.num_ctx == 16384
    assert "32K tokens for this session (was 16K)" in message and "num_ctx = 32768" in message
    await collect(agent, "hello")
    assert mock.REQUESTS[-1]["options"]["num_ctx"] == 32768
    assert mock.LOADED["qwen3.5:9b"]["context_length"] == 32768


@pytest.mark.parametrize(("text", "says"), [("lots", "isn't a size"), ("1k", "from 2K to 256K"),
                                            ("512k", "256K, the most qwen3.5:9b takes")])
async def test_set_context_refuses_what_cant_work(mock_ollama_host, mock, proj, text, says):
    agent = make_agent(mock_ollama_host, proj)
    ok, message = await agent.set_context(text)
    assert not ok and says in message and agent.config.num_ctx == 16384


async def test_a_project_cap_still_applies(mock_ollama_host, mock, proj):
    agent = make_agent(mock_ollama_host, proj)
    agent.start_config = replace(agent.config, num_ctx=8192, sources={"num_ctx": "project config"})
    agent.config = agent.start_config
    ok, message = await agent.set_context("32k")
    assert not ok and "caps the context at 8K" in message
    assert (await agent.set_context("4k"))[0]


async def test_shrinking_below_the_conversation_says_it_will_be_trimmed(mock_ollama_host, mock, proj):
    agent = make_agent(mock_ollama_host, proj)
    agent.messages = [{"role": "system", "content": "x"}, {"role": "user", "content": "word " * 9000}]
    ok, message = await agent.set_context("4k")
    assert ok and "trims or summarises it first" in message


# ---------------------------------------------------------------- running out of GPU memory

async def test_out_of_memory_steps_down_and_carries_on(mock_ollama_host, mock, proj):
    mock.SCRIPT[:] = [tc("list_dir", path="."), [{"error": METAL_OOM}], say("Done.")]
    agent = make_agent(mock_ollama_host, proj, mode="read-only", num_ctx=32768)
    events = await collect(agent, "list the files")
    assert types(events) == ["tool_call", "tool_result", "notice", "content", "done"]
    assert events[-1].reason == "complete"
    assert "ran out of GPU memory at 32K tokens of context; carrying on at 16K" in events[2].text
    assert agent.config.num_ctx == 16384 and agent.stats["memory_stepdowns"] == 1
    assert events[-1].stats["memory_stepdowns"] == 1
    retry = mock.REQUESTS[-1]
    assert retry["options"]["num_ctx"] == 16384
    assert retry["messages"] == mock.REQUESTS[-2]["messages"]      # the same step again: nothing was added
    assert ("qwen3.5:9b", 16384) in mock.LOADS


async def test_out_of_memory_gives_up_after_two_step_downs(mock_ollama_host, mock, proj):
    mock.SCRIPT[:] = [[{"error": METAL_OOM}]] * 3
    agent = make_agent(mock_ollama_host, proj, mode="read-only", num_ctx=65536)
    events = await collect(agent, "list the files")
    assert types(events) == ["notice", "notice", "error", "done"] and events[-1].reason == "error"
    assert agent.config.num_ctx == 16384 and agent.stats["memory_stepdowns"] == 2
    assert "ran out of GPU memory at 16K" in events[2].message and "/context 8k" in events[2].message


async def test_out_of_memory_at_the_floor_ends_the_run(mock_ollama_host, mock, proj):
    mock.SCRIPT[:] = [[{"error": METAL_OOM}]]
    agent = make_agent(mock_ollama_host, proj, mode="read-only", num_ctx=8192)
    events = await collect(agent, "list the files")
    assert types(events) == ["error", "done"] and agent.config.num_ctx == 8192
    assert "Insufficient Memory" in events[0].message                # Ollama's own words are kept


def test_eval_results_record_step_downs():
    assert EvalResult("t", "debug", "m", 0).memory_stepdowns == 0
    assert context_size.MAX_STEP_DOWNS == 2
