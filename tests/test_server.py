"""Web server routes, run against the fake Ollama server."""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from pumila.core import system
from pumila.core.llm import OllamaBackend
from pumila.server.app import UNREACHABLE, create_app

TOKEN = "t" * 43


@pytest.fixture
def client(mock_ollama_host):
    app = create_app(OllamaBackend(mock_ollama_host), token=TOKEN, extra_hosts=("testserver",))
    with TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}) as c:
        yield c


def lines(resp) -> list[dict]:
    return [json.loads(x) for x in resp.text.splitlines() if x.strip()]


def test_health_and_models(client):
    assert client.get("/api/health").json()["ok"] is True
    names = [m["name"] for m in client.get("/api/models").json()]
    assert "qwen3.5:9b" in names


def test_health_when_ollama_down():
    app = create_app(OllamaBackend("http://127.0.0.1:9"), token=TOKEN, extra_hosts=("testserver",))
    with TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}) as c:
        h = c.get("/api/health").json()
        assert h["ok"] is False
        r = c.get("/api/models")
        assert r.status_code == 503
        # A fixed message: the exception's text (addresses, internals) stays in the server log.
        assert h["error"] == r.json()["detail"] == UNREACHABLE
        out = lines(c.post("/api/models/pull", json={"name": "qwen3.5:9b"}))
        assert out == [{"error": UNREACHABLE}]


def test_activate_keeps_one_model_in_memory(client, mock):
    r = client.post("/api/models/activate", json={"name": "qwen3.5:9b", "num_ctx": 8192}).json()
    assert r["ok"] and r["unloaded"] == []
    r = client.post("/api/models/activate", json={"name": "gemma4:12b-it-qat", "num_ctx": 8192}).json()
    assert r["unloaded"] == ["qwen3.5:9b"]
    assert list(mock.LOADED) == ["gemma4:12b-it-qat"]
    assert mock.LOADED["gemma4:12b-it-qat"]["context_length"] == 8192


def test_activate_reloads_a_model_left_at_another_context(client, mock):
    # Another app (Zed's agent) loaded qwen at 262K; the MLX runner keeps that context on a plain load.
    mock.STICKY_CONTEXT = True
    mock.LOADED["qwen3.5:9b"] = {"context_length": 262144}
    r = client.post("/api/models/activate", json={"name": "qwen3.5:9b", "num_ctx": 16384}).json()
    assert r["unloaded"] == [] and r["reloaded_from_ctx"] == 262144
    assert mock.LOADED["qwen3.5:9b"]["context_length"] == 16384
    assert mock.LOADS == [("qwen3.5:9b", 16384)]

    # Already at the wanted context: nothing is reloaded.
    r = client.post("/api/models/activate", json={"name": "qwen3.5:9b", "num_ctx": 16384}).json()
    assert "reloaded_from_ctx" not in r
    assert mock.LOADS == [("qwen3.5:9b", 16384)]


@pytest.mark.parametrize(("ram", "ctx"), [(16.0, 16384), (64.0, 65536)])
def test_activate_without_a_size_loads_at_the_agents_context(client, mock, monkeypatch, ram, ctx):
    # The web page's Load button with no project open: on a 64 GB Mac the agent runs at 64K.
    monkeypatch.setattr(system, "unified_memory_gb", lambda: ram)
    client.post("/api/models/activate", json={"name": "qwen3.5:9b"})
    assert mock.LOADS == [("qwen3.5:9b", ctx)]


def test_activate_missing_model_gives_readable_404(client):
    r = client.post("/api/models/activate", json={"name": "nope:1b"})
    assert r.status_code == 404
    assert r.json()["detail"] == "model 'nope:1b' not found"


def test_chat_streams_saves_and_unloads_other_models(client, mock):
    client.post("/api/models/activate", json={"name": "gemma4:12b-it-qat"})
    conv = client.post("/api/conversations", json={"model": "qwen3.5:9b", "think": True}).json()
    client.patch(f"/api/conversations/{conv['id']}", json={"system_prompt": "Be terse.", "num_ctx": 16384})

    out = lines(client.post(f"/api/conversations/{conv['id']}/chat", json={"content": "Hi there"}))
    assert out[0] == {"thinking": "Let me think."}
    assert "".join(o.get("content", "") for o in out) == "Hello **world**"
    assert out[-1]["done"] is True
    assert list(mock.LOADED) == ["qwen3.5:9b"]  # gemma was unloaded first

    sent = mock.REQUESTS[-1]
    assert sent["messages"][0] == {"role": "system", "content": "Be terse."}
    assert sent["options"]["num_ctx"] == 16384 and sent["think"] is True

    saved = client.get(f"/api/conversations/{conv['id']}").json()
    assert saved["title"] == "Hi there"
    assert [m["role"] for m in saved["messages"]] == ["user", "assistant"]
    assert saved["messages"][1]["thinking"] == "Let me think."


def test_chat_falls_back_when_model_cannot_think(client):
    conv = client.post("/api/conversations", json={"model": "nothink:1b", "think": True}).json()
    out = lines(client.post(f"/api/conversations/{conv['id']}/chat", json={"content": "hi"}))
    assert "notice" in out[0]
    assert "".join(o.get("content", "") for o in out) == "Hello **world**"


def test_pull_and_delete(client):
    out = lines(client.post("/api/models/pull", json={"name": "new:1b"}))
    assert out[-1]["status"] == "success"
    assert client.delete("/api/models/new:1b").json() == {"ok": True}


def test_index_and_static(client):
    assert client.get("/").status_code == 200
    assert client.get("/static/app.js").status_code == 200


def test_the_page_carries_the_new_name_only(client):
    """The wordmark said "smolcoder" after the rename (seen in a browser check)."""
    for path in ("/", "/static/app.js", "/static/agent.js", "/static/favicon.svg"):
        assert "smol" not in client.get(path).text.lower(), path
