"""Agent sessions over HTTP, against a real uvicorn server (approvals happen mid-stream)."""
from __future__ import annotations

import json
import socket
import threading
import time

import httpx
import pytest
import uvicorn

from pumila.core.llm import OllamaBackend
from pumila.server.app import create_app

TOKEN = "a" * 43


def tc(name, **args):
    return [{"tool_calls": [{"function": {"name": name, "arguments": args}}]}]


@pytest.fixture
def server(mock_ollama_host):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    app = create_app(OllamaBackend(mock_ollama_host), token=TOKEN)
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    while not srv.started:
        time.sleep(0.02)
    with httpx.Client(base_url=f"http://127.0.0.1:{port}", headers={"Authorization": f"Bearer {TOKEN}"},
                      timeout=10) as client:
        yield client
    srv.should_exit = True
    t.join(5)


@pytest.fixture
def proj(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "app.py").write_text("x = 1\n")
    return root


def new_session(client, proj, **kw):
    r = client.post("/api/agent/sessions", json={"workspace": str(proj), **kw})
    assert r.status_code == 200, r.text
    return r.json()


def test_run_with_approval_then_undo(server, mock, proj):
    s = new_session(server, proj)
    assert s["mode"] == "ask" and s["model"] == "qwen3.5:9b" and s["name"] == "proj"
    mock.SCRIPT[:] = [tc("edit_file", path="app.py", old_text="x = 1", new_text="x = 2"), [{"content": "Done."}]]

    events = []
    with server.stream("POST", f"/api/agent/sessions/{s['id']}/run", json={"task": "set x to 2"}) as r:
        for line in r.iter_lines():
            ev = json.loads(line)
            events.append(ev)
            if ev["type"] == "approval_request":
                assert "+x = 2" in ev["preview"]
                assert server.get(f"/api/agent/sessions/{s['id']}").json()["awaiting_approval"] == [ev["id"]]
                ok = server.post(f"/api/agent/sessions/{s['id']}/approve", json={"call_id": ev["id"], "allow": True})
                assert ok.status_code == 200
    assert [e["type"] for e in events] == ["tool_call", "approval_request", "tool_result", "content", "done"]
    assert events[-1]["reason"] == "complete"
    assert (proj / "app.py").read_text() == "x = 2\n"

    info = server.get(f"/api/agent/sessions/{s['id']}").json()
    assert info["can_undo"] and not info["busy"]
    r = server.post(f"/api/agent/sessions/{s['id']}/undo")
    assert r.json()["restored"] == ["app.py"]
    assert (proj / "app.py").read_text() == "x = 1\n"


def test_deny_with_feedback(server, mock, proj):
    s = new_session(server, proj)
    mock.SCRIPT[:] = [tc("run_command", command="rm app.py"), [{"content": "OK."}]]
    with server.stream("POST", f"/api/agent/sessions/{s['id']}/run", json={"task": "t"}) as r:
        for line in r.iter_lines():
            ev = json.loads(line)
            if ev["type"] == "approval_request":
                server.post(f"/api/agent/sessions/{s['id']}/approve",
                            json={"call_id": ev["id"], "allow": False, "feedback": "keep it"})
            if ev["type"] == "tool_result":
                assert "declined" in ev["output"] and "keep it" in ev["output"]
    assert (proj / "app.py").exists()


def test_stop_while_waiting_for_approval(server, mock, proj):
    s = new_session(server, proj)
    mock.SCRIPT[:] = [tc("run_command", command="echo hi")]
    events = []
    with server.stream("POST", f"/api/agent/sessions/{s['id']}/run", json={"task": "t"}) as r:
        for line in r.iter_lines():
            ev = json.loads(line)
            events.append(ev)
            if ev["type"] == "approval_request":
                assert server.post(f"/api/agent/sessions/{s['id']}/stop").json()["stopped"] is True
    assert events[-1] == {"type": "done", "reason": "stopped", "steps": 0, "stats": {}}
    assert server.get(f"/api/agent/sessions/{s['id']}").json()["busy"] is False


def test_btw_streams_a_side_answer(server, mock, proj):
    s = new_session(server, proj)
    url = f"/api/agent/sessions/{s['id']}/btw"
    assert server.post(url, json={"question": " "}).status_code == 400
    mock.SCRIPT[:] = [[{"content": "Nothing "}, {"content": "yet."}]]
    with server.stream("POST", url, json={"question": "what have you done?"}) as r:
        events = [json.loads(line) for line in r.iter_lines()]
    assert events == [{"type": "content", "text": "Nothing "}, {"type": "content", "text": "yet."}]
    assert mock.REQUESTS[-1]["messages"][-1]["content"].endswith("what have you done?")
    info = server.get(f"/api/agent/sessions/{s['id']}").json()
    assert not info["busy"] and info["last_task"] == ""


def test_one_run_at_a_time_and_settings(server, mock, proj):
    s = new_session(server, proj, mode="read-only")
    assert s["mode"] == "read-only"
    r = server.patch(f"/api/agent/sessions/{s['id']}", json={"mode": "auto-edit", "model": "gemma4:12b-it-qat",
                                                              "think": True})
    assert r.json()["mode"] == "auto-edit" and r.json()["model"] == "gemma4:12b-it-qat" and r.json()["think"]
    r = server.patch(f"/api/agent/sessions/{s['id']}", json={"model": "auto"}).json()
    assert r["auto"] is True and r["model"] == "gemma4:12b-it-qat"     # last concrete pick is kept
    assert server.patch(f"/api/agent/sessions/{s['id']}", json={"mode": "yolo"}).status_code == 400
    assert server.post(f"/api/agent/sessions/{s['id']}/run", json={"task": " "}).status_code == 400
    assert server.post(f"/api/agent/sessions/{s['id']}/approve",
                       json={"call_id": "nope", "allow": True}).status_code == 404
    assert server.delete(f"/api/agent/sessions/{s['id']}").json() == {"ok": True}
    assert server.get(f"/api/agent/sessions/{s['id']}").status_code == 404


@pytest.mark.parametrize("bad", ["relative/path", "/definitely/not/here"])
def test_workspace_validation(server, bad):
    assert server.post("/api/agent/sessions", json={"workspace": bad}).status_code == 400


def test_home_directory_refused(server, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))          # Path.home() on Windows
    r = server.post("/api/agent/sessions", json={"workspace": str(tmp_path)})
    assert r.status_code == 400 and "too broad" in r.text


def test_context_size_from_the_web(server, mock, proj):
    s = new_session(server, proj)
    r = server.post(f"/api/agent/sessions/{s['id']}/context", json={"size": "64k"})
    assert r.status_code == 200 and r.json()["num_ctx"] == 65536 and "64K tokens" in r.json()["message"]
    r = server.post(f"/api/agent/sessions/{s['id']}/context", json={"size": "huge"})
    assert r.status_code == 400 and "isn't a size" in r.json()["detail"]
    assert server.get(f"/api/agent/sessions/{s['id']}").json()["num_ctx"] == 65536
