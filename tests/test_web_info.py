"""Routes that help the web UI explain itself: the folder browser, What's new, the context meter,
/compact, and the chat's default context."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from smolcoder.core.llm import OllamaBackend
from smolcoder.server.app import create_app
from smolcoder.server.info_api import latest_release

TOKEN = "t" * 43


@pytest.fixture
def client(mock_ollama_host):
    app = create_app(OllamaBackend(mock_ollama_host), token=TOKEN, extra_hosts=("testserver",))
    with TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}) as c:
        yield c


def test_folder_browser_lists_folder_names_only(client, tmp_path):
    tmp_path = tmp_path / "browse"          # the test's data dir lives in tmp_path itself
    tmp_path.mkdir()
    (tmp_path / "beta").mkdir()
    (tmp_path / "Alpha").mkdir()
    (tmp_path / "Alpha" / ".git").mkdir()
    (tmp_path / ".hidden").mkdir()
    (tmp_path / "notes.txt").write_text("secret", encoding="utf-8")
    r = client.get("/api/fs/dirs", params={"path": str(tmp_path)}).json()
    assert [d["name"] for d in r["dirs"]] == ["Alpha", "beta"]          # sorted, no files, no hidden folders
    assert [d["git"] for d in r["dirs"]] == [True, False]
    assert "secret" not in str(r) and "notes.txt" not in str(r)
    assert r["can_open"] and r["crumbs"][-1]["path"] == r["path"] and r["parent"]

    down = client.get("/api/fs/dirs", params={"path": r["dirs"][0]["path"]}).json()
    assert down["git"] and down["dirs"] == [] and down["parent"] == r["path"]


def test_folder_browser_refuses_what_it_cant_list(client, tmp_path):
    assert client.get("/api/fs/dirs", params={"path": "relative/path"}).status_code == 400
    assert client.get("/api/fs/dirs", params={"path": str(tmp_path / "missing")}).status_code == 400
    (tmp_path / "f.txt").write_text("", encoding="utf-8")
    assert client.get("/api/fs/dirs", params={"path": str(tmp_path / "f.txt")}).status_code == 400


def test_folder_browser_refuses_windows_network_paths(client, monkeypatch):
    monkeypatch.setattr("smolcoder.server.info_api.sys.platform", "win32")
    for path in (r"\\server\share", "//server/share"):
        r = client.get("/api/fs/dirs", params={"path": path})
        assert r.status_code == 400 and "Network folders" in r.text


def test_folder_browser_starts_at_home_and_says_it_is_too_broad(client, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))          # Path.home() on Windows
    (tmp_path / "Library").mkdir()
    (tmp_path / "code" / ".git").mkdir(parents=True)
    r = client.get("/api/fs/dirs").json()
    assert r["path"] == str(tmp_path.resolve()) and not r["can_open"] and "too much" in r["note"]
    # Home's own folders aren't looked into (macOS asks permission for Documents, Desktop…); no Library.
    assert [(d["name"], d["git"]) for d in r["dirs"]] == [("code", False), ("data", False)]


def test_folder_browser_warns_about_synced_folders(client, tmp_path):
    synced = tmp_path / "Dropbox" / "code"
    synced.mkdir(parents=True)
    r = client.get("/api/fs/dirs", params={"path": str(synced)}).json()
    assert r["can_open"] and "sync" in r["note"]


def test_whats_new_is_the_latest_release_not_unreleased(client):
    text = """# Changelog

## [Unreleased]

### Added

- Not out yet.

## [0.3.0] - 2027-01-02

### Added

- A folder browser,
  over two lines.
- A `context` meter.

### Fixed

- A bug.

## [0.2.0] - 2026-12-13

### Added

- Old news.
"""
    n = latest_release(text)
    assert n == {"version": "0.3.0", "date": "2027-01-02", "sections": [
        {"title": "Added", "items": ["A folder browser, over two lines.", "A `context` meter."]},
        {"title": "Fixed", "items": ["A bug."]}]}
    assert latest_release("# Changelog\n\n## [Unreleased]\n") is None
    live = client.get("/api/whats-new").json()            # this checkout's own CHANGELOG
    assert live["version"] and live["sections"]


def test_new_chats_use_the_tested_context(client):
    conv = client.post("/api/conversations", json={"model": "qwen3.5:9b"}).json()
    assert conv["num_ctx"] == 16384


def test_context_meter_measures_like_the_trimmer(client, mock, tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    s = client.post("/api/agent/sessions", json={"workspace": str(proj)}).json()
    before = client.get(f"/api/agent/sessions/{s['id']}/context").json()
    assert before["num_ctx"] == 16384 and before["parts"]["instructions"] > 0
    assert before["used"] == sum(before["parts"].values())        # before the first task: what it will send
    assert before["trim_to"] == round(before["budget"] * 0.5)
    assert before["tools"] + before["reserve"] + before["budget"] == before["num_ctx"]

    mock.PROMPT_TOKENS = 10**6               # Ollama counts far more than the estimate: the ratio tops out at 2
    mock.SCRIPT[:] = [[{"content": "Done."}]]
    assert client.post(f"/api/agent/sessions/{s['id']}/run", json={"task": "say done"}).status_code == 200
    after = client.get(f"/api/agent/sessions/{s['id']}/context").json()
    assert abs(after["parts"]["instructions"] - 2 * before["parts"]["instructions"]) <= 2
    assert after["budget"] < before["budget"]                    # tool definitions count double too
    assert abs(after["used"] - sum(after["parts"].values())) <= len(after["parts"])   # rounding only


def test_compact_with_too_little_to_summarise(client, tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    s = client.post("/api/agent/sessions", json={"workspace": str(proj)}).json()
    r = client.post(f"/api/agent/sessions/{s['id']}/compact", json={}).json()
    assert r == {"ok": True, "compacted": False}


def test_models_list_says_what_each_model_can_do(client):
    caps = {m["name"]: m["capabilities"] for m in client.get("/api/models").json()}
    assert "tools" in caps["qwen3.5:9b"] and "vision" in caps["gemma4:12b-it-qat"]
    assert caps["nothink:1b"] == ["completion"]


def test_unload_frees_the_memory(client, mock):
    assert client.post("/api/models/activate", json={"name": "qwen3.5:9b", "num_ctx": 16384}).json()["ok"]
    assert list(mock.LOADED) == ["qwen3.5:9b"]
    assert client.post("/api/models/unload").json() == {"ok": True, "unloaded": ["qwen3.5:9b"]}
    assert mock.LOADED == {} and client.get("/api/models/running").json() == []
    assert client.post("/api/models/unload").json() == {"ok": True, "unloaded": []}     # nothing loaded: fine
