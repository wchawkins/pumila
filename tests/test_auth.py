"""The web server must not be usable by other websites (CSRF, DNS rebinding) or without the token."""
from __future__ import annotations

import os
import stat
import sys

import pytest
from fastapi.testclient import TestClient

from smolcoder.core import store
from smolcoder.core.llm import OllamaBackend
from smolcoder.server.app import create_app
from smolcoder.server.auth import COOKIE, load_or_create_token

TOKEN = "s" * 43


@pytest.fixture
def anon(mock_ollama_host):
    app = create_app(OllamaBackend(mock_ollama_host), token=TOKEN, extra_hosts=("testserver",))
    with TestClient(app, follow_redirects=False) as c:
        yield c


def test_no_token_is_refused(anon):
    assert anon.get("/api/conversations").status_code == 401
    r = anon.get("/")
    assert r.status_code == 401 and "access link" in r.text
    assert anon.get("/static/app.js").status_code == 401
    assert anon.post("/api/agent/sessions", json={"workspace": "/tmp"}).status_code == 401


def test_wrong_token_is_refused(anon):
    assert anon.get("/api/conversations", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert anon.get("/?token=nope").status_code == 401


def test_link_sets_strict_httponly_cookie_and_redirects(anon):
    r = anon.get(f"/?token={TOKEN}")
    assert r.status_code == 303 and r.headers["location"] == "/"
    cookie = r.headers["set-cookie"]
    assert f"{COOKIE}={TOKEN}" in cookie and "HttpOnly" in cookie and "samesite=strict" in cookie.lower()
    anon.cookies.set(COOKIE, TOKEN)
    assert anon.get("/").status_code == 200
    assert anon.get("/api/conversations").status_code == 200


def test_foreign_host_refused_even_with_token(anon):
    r = anon.get("/api/conversations", headers={"Authorization": f"Bearer {TOKEN}", "Host": "evil.example:8000"})
    assert r.status_code == 403


def test_cross_origin_writes_refused(anon):
    h = {"Authorization": f"Bearer {TOKEN}", "Origin": "https://evil.example"}
    assert anon.post("/api/conversations", json={}, headers=h).status_code == 403
    h["Origin"] = "http://testserver"
    assert anon.post("/api/conversations", json={}, headers=h).status_code == 200


def test_loopback_hosts_allowed(mock_ollama_host):
    app = create_app(OllamaBackend(mock_ollama_host), token=TOKEN)
    with TestClient(app, base_url="http://127.0.0.1:8000", headers={"Authorization": f"Bearer {TOKEN}"}) as c:
        assert c.get("/api/health").status_code == 200
        assert c.get("/api/health", headers={"Host": "localhost:8000"}).status_code == 200
        assert c.get("/api/health", headers={"Host": "[::1]:8000"}).status_code == 200
        assert c.get("/api/health", headers={"Host": "127.0.0.1.evil.example"}).status_code == 403


def test_token_file_is_private_and_stable(tmp_path):
    t1 = load_or_create_token(tmp_path)
    t2 = load_or_create_token(tmp_path)
    assert t1 == t2 and len(t1) >= 32
    if sys.platform != "win32":      # Windows has no such mode bits; the per-user data folder protects it
        mode = stat.S_IMODE(os.stat(tmp_path / "server_token").st_mode)
        assert mode == 0o600


def test_default_token_comes_from_data_dir(mock_ollama_host):
    app = create_app(OllamaBackend(mock_ollama_host))
    assert app.state.token == (store.data_dir() / "server_token").read_text()


def test_security_headers_on_every_response(anon):
    """No framing (another page on 127.0.0.1 is the same site), no inline scripts, no Referer."""
    bearer = {"Authorization": f"Bearer {TOKEN}"}
    for r in (anon.get("/"), anon.get("/?token=" + TOKEN), anon.get("/api/conversations", headers=bearer)):
        assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
        assert "script-src 'self';" in r.headers["content-security-policy"]
        assert r.headers["x-frame-options"] == "DENY"
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["referrer-policy"] == "no-referrer"
