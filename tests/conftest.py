from __future__ import annotations

import socket
import threading
import time

import pytest
import uvicorn

from tests.fixtures import mock_ollama


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def mock_ollama_host() -> str:
    """Run the fake Ollama server in a background thread for the whole test session."""
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(mock_ollama.app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    """Every test gets its own data directory and a fresh fake Ollama state."""
    monkeypatch.setenv("PUMILA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("PUMILA_CONFIG", str(tmp_path / "no-user-config.toml"))
    for old in ("SMOLCODER_DATA_DIR", "SMOLCODER_CONFIG"):    # read as fallbacks; never the developer's own
        monkeypatch.delenv(old, raising=False)
    # No machine tier unless a test sets one: CI's Macs have less memory than the 16 GB measured here.
    # Nor `footprint` calls on a real Ollama runner during tests.
    from pumila import evals
    from pumila.core import system
    monkeypatch.setattr(system, "unified_memory_gb", lambda: None)
    monkeypatch.setattr(evals, "memory_probe", lambda: None)
    mock_ollama.reset()


@pytest.fixture
def mock():
    return mock_ollama
