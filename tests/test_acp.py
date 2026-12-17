"""The ACP adapter: JSON-RPC sessions an editor drives, against the fake Ollama."""
from __future__ import annotations

import asyncio
import json
import os
import queue
import signal
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from pumila.acp import convert
from pumila.acp.server import AcpServer
from pumila.core.config import Config
from tests.helpers import posix_only, requires_bash, stopped, ticker, ticking


def tc(name, **args):
    return [{"tool_calls": [{"function": {"name": name, "arguments": args}}]}]


ALLOW = {"outcome": {"outcome": "selected", "optionId": "allow"}}
DENY = {"outcome": {"outcome": "selected", "optionId": "deny"}}


class Pipe:
    """The server's transport, in memory."""

    def __init__(self):
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.outbox: asyncio.Queue = asyncio.Queue()

    async def read_line(self):
        return await self.inbox.get()

    async def write_line(self, data: bytes):
        assert b"\n" not in data
        self.outbox.put_nowait(json.loads(data))


class Client:
    """Plays the editor: sends requests, records updates, answers permission requests."""

    def __init__(self, host: str):
        self.pipe = Pipe()
        self.server = AcpServer(self.pipe, Config(ollama_host=host))
        self.updates: list[dict] = []
        self.permissions: list[dict] = []
        self.answer = lambda params: ALLOW       # may return a Future, to answer later
        self._waiting: dict = {}
        self._next = 0
        self._tasks = [asyncio.create_task(self.server.run()), asyncio.create_task(self._pump())]

    async def _pump(self):
        while True:
            msg = await self.pipe.outbox.get()
            if "method" not in msg:
                fut = self._waiting.pop(msg["id"], None)
                if fut is not None:
                    fut.set_result(msg)
                else:
                    self.updates.append({"stray": msg})
            elif "id" not in msg:
                self.updates.append(msg["params"]["update"] if msg["method"] == "session/update" else msg)
            else:
                assert msg["method"] == "session/request_permission"
                self.permissions.append(msg["params"])
                asyncio.create_task(self._reply(msg["id"], self.answer(msg["params"])))

    async def _reply(self, rid, answer):
        if isinstance(answer, asyncio.Future):
            answer = await answer
        self.send({"jsonrpc": "2.0", "id": rid, "result": answer})

    def send(self, msg):
        self.pipe.inbox.put_nowait(msg if isinstance(msg, bytes) else json.dumps(msg).encode())

    async def call(self, method, params=None, timeout=10):
        self._next += 1
        fut = asyncio.get_running_loop().create_future()
        self._waiting[self._next] = fut
        self.send({"jsonrpc": "2.0", "id": self._next, "method": method, "params": params or {}})
        return await asyncio.wait_for(fut, timeout)

    async def result(self, method, params=None):
        msg = await self.call(method, params)
        assert "error" not in msg, msg
        return msg["result"]

    async def new_session(self, root: Path, **caps) -> str:
        await self.result("initialize", {"protocolVersion": 1, "clientCapabilities": caps})
        return (await self.result("session/new", {"cwd": str(root), "mcpServers": []}))["sessionId"]

    async def prompt(self, sid, text):
        return await self.result("session/prompt", {"sessionId": sid, "prompt": [{"type": "text", "text": text}]})

    def of(self, kind):
        return [u for u in self.updates if u.get("sessionUpdate") == kind]

    def said(self):
        return "".join(u["content"]["text"] for u in self.of("agent_message_chunk"))

    async def close(self):
        self.pipe.inbox.put_nowait(None)
        await asyncio.wait_for(self._tasks[0], 10)
        self._tasks[1].cancel()


@pytest.fixture
async def client(mock_ollama_host):
    c = Client(mock_ollama_host)
    yield c
    await c.close()


@pytest.fixture
def proj(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "app.py").write_text("x = 1\n")
    return root


async def settle():
    for _ in range(20):
        await asyncio.sleep(0.01)


# ---------------------------------------------------------------- setup

async def test_initialize_and_new_session(client, proj):
    init = await client.result("initialize", {"protocolVersion": 1, "clientCapabilities": {}})
    assert init["protocolVersion"] == 1 and init["authMethods"] == []
    assert init["agentInfo"]["name"] == "pumila"
    assert init["agentCapabilities"]["loadSession"] is False
    assert init["agentCapabilities"]["promptCapabilities"]["embeddedContext"] is True

    res = await client.result("session/new", {"cwd": str(proj), "mcpServers": []})
    assert res["modes"]["currentModeId"] == "ask"
    opts = {o["id"]: o for o in res["configOptions"]}
    assert opts["mode"]["currentValue"] == "ask"
    models = [o["value"] for o in opts["model"]["options"]]
    assert models[0] == "auto" and "qwen3.5:9b" in models and "gemma4:12b-it-qat" in models
    assert "nothink:1b" not in models                 # no tool calling, so it can't be an agent
    assert opts["think"]["type"] == "select"          # the client didn't say it supports booleans
    await settle()
    commands = client.of("available_commands_update")[0]["availableCommands"]
    assert {c["name"] for c in commands} == {"undo", "clear", "compact", "context", "jobs", "status", "btw"}


async def test_new_session_refuses_bad_folders(client, proj):
    await client.result("initialize", {"protocolVersion": 1})
    for cwd in ("relative/path", str(proj / "missing"), str(Path.home())):
        msg = await client.call("session/new", {"cwd": cwd, "mcpServers": []})
        assert msg["error"]["code"] == -32602, cwd


async def test_protocol_errors(client):
    assert (await client.call("no/such_method"))["error"]["code"] == -32601
    msg = await client.call("session/prompt", {"sessionId": "nope", "prompt": []})
    assert msg["error"]["code"] == -32002
    client.send(b"{not json")
    await settle()
    assert any(u.get("stray", {}).get("error", {}).get("code") == -32700 for u in client.updates)


async def test_jetbrains_style_messages(client, proj):
    """PyCharm 2026.3 sends a "type" field instead of "jsonrpc": "2.0", and an IDE MCP server we ignore."""
    client.send({"type": "com.agentclientprotocol.rpc.JsonRpcRequest", "id": 7, "method": "initialize",
                 "params": {"protocolVersion": 1, "clientCapabilities": {"terminal": False}}})
    client.send({"type": "com.agentclientprotocol.rpc.JsonRpcRequest", "id": 8, "method": "session/new",
                 "params": {"cwd": str(proj), "mcpServers": [{"type": "stdio", "name": "ide", "command": "x",
                                                              "args": [], "env": []}], "_meta": {}}})
    await settle()
    replies = {u["stray"]["id"]: u["stray"] for u in client.updates if "stray" in u}
    assert replies[7]["result"]["protocolVersion"] == 1
    assert replies[8]["result"]["sessionId"].startswith("sess_")


# ---------------------------------------------------------------- prompts

async def test_prompt_streams_the_reply(client, proj):
    sid = await client.new_session(proj)
    assert await client.prompt(sid, "hi") == {"stopReason": "end_turn"}
    assert client.said() == "Hello **world**"
    usage = client.of("usage_update")[-1]
    assert usage["size"] == 16384 and usage["used"] > 0


async def test_edit_asks_with_a_diff_then_undo(client, mock, proj):
    sid = await client.new_session(proj)
    mock.SCRIPT[:] = [tc("edit_file", path="app.py", old_text="x = 1", new_text="x = 2"), [{"content": "Done."}]]
    assert await client.prompt(sid, "change x") == {"stopReason": "end_turn"}
    assert (proj / "app.py").read_text() == "x = 2\n"

    [perm] = client.permissions
    assert perm["toolCall"]["kind"] == "edit"
    [diff] = perm["toolCall"]["content"]
    assert diff == {"type": "diff", "path": str(proj / "app.py"), "oldText": "x = 1\n", "newText": "x = 2\n"}
    assert {o["kind"] for o in perm["options"]} == {"allow_once", "allow_always", "reject_once"}

    [call] = client.of("tool_call")
    assert call["title"] == "Edit app.py" and call["status"] == "pending"
    assert call["locations"] == [{"path": str(proj / "app.py")}]
    done = client.of("tool_call_update")[-1]
    assert done["status"] == "completed" and done["content"][0]["type"] == "diff"
    assert done["content"][0]["newText"] == "x = 2\n"

    await client.prompt(sid, "/undo")
    assert (proj / "app.py").read_text() == "x = 1\n"
    assert "Restored 1 file(s)" in client.said()


async def test_each_steps_text_is_its_own_paragraph(client, mock, proj):
    sid = await client.new_session(proj)
    mock.SCRIPT[:] = [[{"content": "Let me look:"}, *tc("read_file", path="app.py")], [{"content": "Found it."}]]
    await client.prompt(sid, "look")
    assert client.said() == "Let me look:\n\nFound it."


async def test_denied_edit_leaves_the_file(client, mock, proj):
    sid = await client.new_session(proj)
    client.answer = lambda params: DENY
    mock.SCRIPT[:] = [tc("edit_file", path="app.py", old_text="x = 1", new_text="x = 2"), [{"content": "OK."}]]
    await client.prompt(sid, "change x")
    assert (proj / "app.py").read_text() == "x = 1\n"
    assert client.of("tool_call_update")[-1]["status"] == "failed"


async def test_always_allow_asks_once(client, mock, proj):
    sid = await client.new_session(proj)
    client.answer = lambda params: {"outcome": {"outcome": "selected", "optionId": "always"}}
    mock.SCRIPT[:] = [tc("edit_file", path="app.py", old_text="x = 1", new_text="x = 2"),
                      tc("edit_file", path="app.py", old_text="x = 2", new_text="x = 3"), [{"content": "Done."}]]
    await client.prompt(sid, "change x twice")
    assert (proj / "app.py").read_text() == "x = 3\n"
    assert len(client.permissions) == 1


async def test_cancel_while_waiting_for_approval(client, mock, proj):
    sid = await client.new_session(proj)
    never = asyncio.get_running_loop().create_future()
    client.answer = lambda params: never
    mock.SCRIPT[:] = [tc("edit_file", path="app.py", old_text="x = 1", new_text="x = 2")]
    turn = asyncio.create_task(client.prompt(sid, "change x"))
    for _ in range(200):
        if client.permissions:
            break
        await asyncio.sleep(0.01)
    assert client.permissions
    client.send({"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": sid}})
    assert await asyncio.wait_for(turn, 10) == {"stopReason": "cancelled"}
    never.set_result({"outcome": {"outcome": "cancelled"}})      # the editor's late answer is ignored
    assert (proj / "app.py").read_text() == "x = 1\n"
    agent = client.server.sessions[sid].agent
    assert agent.messages[-1] == {"role": "tool", "tool_name": "edit_file", "content": "Stopped by the user."}
    assert await client.prompt(sid, "hi again") == {"stopReason": "end_turn"}


async def test_full_auto_runs_without_asking(client, mock, proj):
    sid = await client.new_session(proj)
    res = await client.result("session/set_config_option", {"sessionId": sid, "configId": "mode",
                                                           "value": "full-auto"})
    assert {o["id"]: o for o in res["configOptions"]}["mode"]["currentValue"] == "full-auto"
    assert client.of("current_mode_update")[-1]["currentModeId"] == "full-auto"
    mock.SCRIPT[:] = [tc("write_file", path="new.txt", content="hello\n"), [{"content": "Done."}]]
    await client.prompt(sid, "make a file")
    assert client.permissions == []
    assert (proj / "new.txt").read_text() == "hello\n"
    assert client.of("tool_call")[0]["status"] == "in_progress"
    diff = client.of("tool_call_update")[-1]["content"][0]
    assert diff == {"type": "diff", "path": str(proj / "new.txt"), "oldText": None, "newText": "hello\n"}


async def test_config_options(client, proj):
    sid = await client.new_session(proj, session={"configOptions": {"boolean": {}}})
    agent = client.server.sessions[sid].agent

    async def set_option(config_id, value):
        return await client.call("session/set_config_option", {"sessionId": sid, "configId": config_id,
                                                                "value": value})

    res = (await set_option("think", True))["result"]
    think = {o["id"]: o for o in res["configOptions"]}["think"]
    assert think["type"] == "boolean" and think["currentValue"] is True and agent.config.think is True
    await set_option("model", "auto")
    assert agent.auto
    await set_option("model", "gemma4:12b-it-qat")
    assert agent.model == "gemma4:12b-it-qat" and not agent.auto
    assert (await set_option("mode", "yolo"))["error"]["code"] == -32602
    assert (await set_option("colour", "blue"))["error"]["code"] == -32602
    await client.result("session/set_mode", {"sessionId": sid, "modeId": "read-only"})
    assert agent.mode == "read-only"


async def test_slash_commands_and_unknown_slashes(client, mock, proj):
    sid = await client.new_session(proj)
    await client.prompt(sid, "/context")
    assert "Context" in client.said() and not mock.REQUESTS          # answered without the model
    await client.prompt(sid, "/jobs")
    assert "Nothing is running" in client.said()
    await client.prompt(sid, "/status")
    assert "**Version:** pumila" in client.said() and "**Mode:**" in client.said() and not mock.REQUESTS
    await client.prompt(sid, f"{proj}/app.py looks wrong")           # a path, not a command
    assert mock.REQUESTS


async def test_btw_is_a_side_answer(client, mock, proj):
    sid = await client.new_session(proj)
    mock.SCRIPT[:] = [[{"content": "Nothing has happened yet."}]]
    assert (await client.prompt(sid, "/btw what have you done?"))["stopReason"] == "end_turn"
    assert "Nothing has happened yet." in client.said() and "isn't kept in the conversation" in client.said()
    assert client.server.sessions[sid].agent.messages == []


# ---------------------------------------------------------------- prompt blocks

def test_prompt_blocks_become_the_task(proj):
    blocks = [{"type": "text", "text": "fix"},
              {"type": "resource_link", "uri": (proj / "app.py").as_uri(), "name": "app.py"},
              {"type": "text", "text": "using"},
              {"type": "resource", "resource": {"uri": (proj / "lib.py").as_uri(), "text": "def f(): ...\n"}},
              {"type": "image", "data": "", "mimeType": "image/png"}]
    task = convert.prompt_to_task(blocks, proj.resolve())
    assert task.startswith("fix `app.py` using `lib.py`\n\nContents of `lib.py` (attached by the user):\n```\n")
    assert "def f(): ..." in task


# ---------------------------------------------------------------- the real process

def test_private_stdio_keeps_children_and_prints_out_of_the_stream(tmp_path):
    """After _private_stdio, only the private fd reaches the editor: prints and child processes that
    inherit stdout go to stderr, and a child reading stdin gets end-of-file, not the editor's messages."""
    script = tmp_path / "child.py"
    script.write_text(
        "import os, subprocess, sys\n"
        "from pumila.acp import _private_stdio\n"
        "in_fd, out_fd = _private_stdio()\n"
        "print('stray print')\n"
        "got = subprocess.run([sys.executable, '-c', 'import sys; print(\"child out\"); print(sys.stdin.read())'],"
        " timeout=20).returncode\n"
        "os.write(out_fd, b'protocol line\\n')\n"
        "os.write(out_fd, os.read(in_fd, 100))\n", encoding="utf-8")
    res = subprocess.run([sys.executable, str(script)], input=b"editor message\n", capture_output=True,  # noqa: S603
                         timeout=30, env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)})
    assert res.returncode == 0, res.stderr
    assert res.stdout.replace(b"\r\n", b"\n") == b"protocol line\neditor message\n"
    assert b"stray print" in res.stderr and b"child out" in res.stderr


class AcpProcess:
    """A real `pumila acp` process, driven from the editor's side."""

    def __init__(self, host: str, tmp_path: Path, mode: str = "full-auto"):
        config = tmp_path / "config.toml"
        config.write_text(f'mode = "{mode}"\n')
        env = {**os.environ, "OLLAMA_HOST": host, "PUMILA_CONFIG": str(config),
               "PUMILA_DATA_DIR": str(tmp_path / "data")}
        self.proc = subprocess.Popen([sys.executable, "-m", "pumila.cli.main", "acp"], env=env,  # noqa: S603
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.lines: queue.Queue = queue.Queue()
        threading.Thread(target=lambda: [self.lines.put(line) for line in self.proc.stdout], daemon=True).start()
        self._id = 0

    def call(self, method, params):
        """Send a request; return (its answer, every message up to it). Every line must be JSON-RPC."""
        self._id += 1
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self._id, "method": method,
                                          "params": params}).encode() + b"\n")
        self.proc.stdin.flush()
        seen = []
        while True:
            msg = json.loads(self.lines.get(timeout=30))
            assert msg["jsonrpc"] == "2.0"
            seen.append(msg)
            if msg.get("id") == self._id and "method" not in msg:
                return msg, seen

    def start(self, root: Path, task: str):
        assert self.call("initialize", {"protocolVersion": 1})[0]["result"]["protocolVersion"] == 1
        sid = self.call("session/new", {"cwd": str(root), "mcpServers": []})[0]["result"]["sessionId"]
        return self.call("session/prompt", {"sessionId": sid, "prompt": [{"type": "text", "text": task}]})

    def close(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait(10)
        for f in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            f.close()


@requires_bash
def test_stdio_process_keeps_the_stream_clean(mock_ollama_host, mock, proj, tmp_path):
    """End to end: a command that reads stdin and prints to stdout, then the editor closes stdin."""
    mock.SCRIPT[:] = [tc("run_command", command="cat; echo hi-from-the-tool"), [{"content": "Done."}]]
    acp = AcpProcess(mock_ollama_host, tmp_path)
    try:
        reply, seen = acp.start(proj, "say hi")
        assert reply["result"] == {"stopReason": "end_turn"}
        outputs = [m["params"]["update"]["rawOutput"]["output"] for m in seen
                   if m.get("method") == "session/update"
                   and m["params"]["update"].get("sessionUpdate") == "tool_call_update"]
        assert outputs and "hi-from-the-tool" in outputs[0] and outputs[0].startswith("exit code 0")
        acp.proc.stdin.close()
        assert acp.proc.wait(timeout=15) == 0
    finally:
        acp.close()


@posix_only
async def test_sigterm_stops_background_jobs(mock_ollama_host, mock, proj, tmp_path):
    """Editors end their agents with SIGTERM, which skips atexit: a dev server the agent started must not
    outlive it."""
    marker = tmp_path / "ticks"
    mock.SCRIPT[:] = [tc("run_command", command=f"echo http://127.0.0.1:1; {ticker(marker)}", background=True),
                      [{"content": "Started."}]]
    acp = AcpProcess(mock_ollama_host, tmp_path)
    try:
        reply, _ = acp.start(proj, "start the server")
        assert reply["result"] == {"stopReason": "end_turn"}
        assert await ticking(marker)
        acp.proc.send_signal(signal.SIGTERM)
        acp.proc.wait(15)
        assert await stopped(marker)
    finally:
        acp.close()


async def test_context_size_option_and_command(client, mock, proj):
    sid = await client.new_session(proj)
    agent = client.server.sessions[sid].agent
    res = await client.result("session/set_config_option", {"sessionId": sid, "configId": "context",
                                                            "value": "65536"})
    ctx = {o["id"]: o for o in res["configOptions"]}["context"]
    assert agent.config.num_ctx == 65536 and ctx["currentValue"] == "65536"
    assert {"value": "131072", "name": "128K"} in ctx["options"]
    bad = await client.call("session/set_config_option", {"sessionId": sid, "configId": "context", "value": "x"})
    assert bad["error"]["code"] == -32602 and "isn't a size" in bad["error"]["message"]
    await client.prompt(sid, "/context 20000")
    assert agent.config.num_ctx == 20000 and "20,000 tokens for this session" in client.said()
    assert not mock.REQUESTS
