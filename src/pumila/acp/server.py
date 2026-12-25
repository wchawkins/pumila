"""The ACP agent: editor sessions on top of `core.agent.Agent`.

Like the CLI and the web UI, this is an interface. It renders the agent's event stream (as
`session/update` notifications) and supplies the approver (`session/request_permission`).
"""
from __future__ import annotations

import asyncio
import contextlib
import secrets
import sys
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx

from .. import __version__
from ..core import context_size
from ..core.agent import Agent, ApprovalRequest, Decision, Event
from ..core.agent.loop import CompactError
from ..core.config import Config, load_config
from ..core.llm import OllamaBackend, OllamaError
from ..core.models import ModelManager
from ..core.status import status_rows
from ..core.tools import MODES, SandboxError, ToolContext, Workspace
from ..core.tools.builtin import ToolFailure, proposed_change
from ..core.tools.checkpoint import CheckpointError
from ..core.tools.edit import to_lf
from ..core.tools.sandbox import too_broad
from . import convert
from .jsonrpc import INVALID_PARAMS, Peer, Reply, RpcError, Transport

PROTOCOL_VERSION = 1
NOT_FOUND = -32002

# name -> (input hint or "", description). Typed as "/name args" in the prompt.
COMMANDS = {
    "status": ("", "Show the version, model, settings and where each setting came from"),
    "btw": ("question", "Ask about the conversation so far; the answer isn't kept in it"),
    "undo": ("", "Restore files to before the agent's last turn"),
    "clear": ("", "Start a new conversation (keeps undo history)"),
    "compact": ("optional focus", "Summarise the conversation so far to free space"),
    "context": ("optional size, e.g. 32k", "Show what fills the context window, or set its size"),
    "jobs": ("stop [n]", "List background jobs (dev servers), or stop them"),
}

FILE_TOOLS = ("edit_file", "write_file")


def _check_cwd(cwd: Any) -> Path:
    if not isinstance(cwd, str) or not cwd:
        raise RpcError(INVALID_PARAMS, "cwd is required.")
    root = Path(cwd).expanduser()
    if not root.is_absolute():
        raise RpcError(INVALID_PARAMS, f"cwd must be an absolute path: {cwd}")
    root = root.resolve()
    if not root.is_dir():
        raise RpcError(INVALID_PARAMS, f"Not a folder: {root}")
    if too_broad(root):
        raise RpcError(INVALID_PARAMS, f"{root} is too broad to hand to an agent. Open a project folder.")
    return root


def _read_file(path: Path) -> str | None:
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if b"\0" in data[:8192]:
        return None
    return to_lf(data.decode("utf-8", errors="replace"))[0]


class AcpSession:
    def __init__(self, server: AcpServer, agent: Agent, models: list[str]):
        self.id = "sess_" + secrets.token_hex(8)
        self.server = server
        self.agent = agent
        self.models = models                   # choices for the model picker
        self.task: asyncio.Task | None = None
        self.files: dict[str, tuple[Path, str | None]] = {}   # call id -> (path, text before) for edits
        self._said = False          # this turn's reply has text so far
        self._new_step = False      # a tool ran since that text: the next text starts a new paragraph

    @property
    def busy(self) -> bool:
        return self.task is not None and not self.task.done()

    async def update(self, update: dict[str, Any]) -> None:
        await self.server.peer.notify("session/update", {"sessionId": self.id, "update": update})

    async def say(self, text: str) -> None:
        await self.update({"sessionUpdate": "agent_message_chunk", "content": convert.text(text)})

    # ------------------------------------------------------------ settings

    def config_options(self) -> list[dict[str, Any]]:
        a = self.agent
        models = list(dict.fromkeys(["auto", *self.models, *([] if a.auto else [a.model])]))
        think: dict[str, Any] = {"id": "think", "name": "Thinking", "category": "thought_level",
                                 "description": "Let the model reason before answering (slower)"}
        if self.server.boolean_options:
            think.update(type="boolean", currentValue=a.config.think)
        else:
            think.update(type="select", currentValue="on" if a.config.think else "off",
                         options=[{"value": "off", "name": "Off"}, {"value": "on", "name": "On"}])
        return [
            {"id": "mode", "name": "Approvals", "category": "mode", "type": "select", "currentValue": a.mode,
             "options": [{"value": m, "name": convert.MODE_INFO[m][0], "description": convert.MODE_INFO[m][1]}
                         for m in MODES]},
            {"id": "model", "name": "Model", "category": "model", "type": "select",
             "currentValue": "auto" if a.auto else a.model,
             "options": [{"value": m, "name": m,
                          **({"description": "The router picks a model for each task"} if m == "auto" else {})}
                         for m in models]},
            think,
            {"id": "context", "name": "Context", "type": "select",
             "description": "Tokens the model keeps in view; more needs more GPU memory",
             "currentValue": str(a.config.num_ctx),
             "options": [{"value": str(n), "name": context_size.label(n)} for n in sorted(
                 {context_size.parse_size(x) or 0 for x in context_size.SIZES} | {a.config.num_ctx})]},
        ]

    def modes(self) -> dict[str, Any]:
        return {"currentModeId": self.agent.mode,
                "availableModes": [{"id": m, "name": convert.MODE_INFO[m][0],
                                    "description": convert.MODE_INFO[m][1]} for m in MODES]}

    def set_option(self, config_id: str, value: Any) -> None:
        if self.busy:
            raise RpcError(INVALID_PARAMS, "Wait for the current task to finish (or stop it) first.")
        if config_id == "mode":
            if value not in MODES:
                raise RpcError(INVALID_PARAMS, f"mode must be one of {', '.join(MODES)}")
            self.agent.set_mode(value)
        elif config_id == "model":
            if not isinstance(value, str) or not value:
                raise RpcError(INVALID_PARAMS, "model must be a model name or auto.")
            self.agent.set_model(value)
        elif config_id == "think":
            if value in ("on", "off"):
                value = value == "on"
            if not isinstance(value, bool):
                raise RpcError(INVALID_PARAMS, "think must be on or off.")
            self.agent.config = replace(self.agent.config, think=value)
        else:
            raise RpcError(INVALID_PARAMS, f"Unknown config option: {config_id}")

    # ------------------------------------------------------------ a prompt turn

    async def prompt(self, blocks: list[dict[str, Any]]) -> str:
        if self.busy:
            raise RpcError(INVALID_PARAMS, "This session is already working on a task.")
        task = convert.prompt_to_task(blocks, self.agent.workspace.root)
        if not task:
            raise RpcError(INVALID_PARAMS, "Empty prompt.")
        name, _, arg = task.partition(" ")
        if name == "/btw":                       # asks the model: cancellable, like a task
            work = self.side_question(arg.strip())
        elif name.startswith("/") and name[1:] in COMMANDS:
            await self.command(name[1:], arg.strip())
            return "end_turn"
        else:
            work = self.run(task)
        self.task = asyncio.create_task(work)
        try:
            await asyncio.wait({self.task})
        except asyncio.CancelledError:          # the connection is closing
            self.task.cancel()
            raise
        if self.task.cancelled():
            return "cancelled"
        return self.task.result()

    def cancel(self) -> None:
        if self.busy:
            assert self.task is not None
            self.task.cancel()

    async def run(self, task: str) -> str:
        reason = "error"
        self._said = self._new_step = False
        gen = self.agent.run(task)
        try:
            async for ev in gen:
                await self.render(ev)
                if ev.type == "done":
                    reason = convert.stop_reason(ev.reason)      # type: ignore[attr-defined]
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 - tell the user instead of failing the whole turn
            await self.say(f"\n\n**Error:** internal error: {type(e).__name__}: {e}\n")
        finally:
            await gen.aclose()
            self.files.clear()
        used, _ = self.agent.context_usage()
        with contextlib.suppress(OSError, RpcError):
            await self.update({"sessionUpdate": "usage_update", "used": used, "size": self.agent.config.num_ctx})
        return reason

    async def side_question(self, question: str) -> str:
        """/btw: answered from the conversation so far, without tools, and left out of it."""
        if not question:
            await self.say("Usage: /btw your question. It's answered from the conversation so far, without "
                           "tools, and the answer isn't kept in it.")
            return "end_turn"
        self._said = self._new_step = False
        failed = False
        gen = self.agent.side_question(question)
        try:
            async for ev in gen:
                failed = failed or ev.type == "error"
                await self.render(ev)
        finally:
            await gen.aclose()
        if not failed:
            await self.say("\n\n> A side answer: it isn't kept in the conversation.\n")
        return "end_turn"

    async def render(self, ev: Event) -> None:
        d = ev.to_dict()
        t = d["type"]
        if t == "thinking":
            await self.update({"sessionUpdate": "agent_thought_chunk", "content": convert.text(d["text"])})
        elif t == "content":
            text = d["text"]
            if self._said and self._new_step:       # each step's text would otherwise run into the last
                text = "\n\n" + text.lstrip("\n")
            self._said, self._new_step = True, False
            await self.say(text)
        elif t == "tool_call":
            self._new_step = True
            await self.tool_call(d["id"], d["name"], d["args"])
        elif t == "tool_result":
            await self.tool_result(d["id"], d["name"], d["ok"], d["output"])
        elif t == "notice":
            await self.say(f"\n\n> {d['text']}\n\n")
        elif t == "route":
            await self.say(f"> Using {d['model']}: {d['reason']}\n\n")
            await self.update({"sessionUpdate": "config_option_update", "configOptions": self.config_options()})
        elif t == "error":
            await self.say(f"\n\n**Error:** {d['message']}\n")
        # approval_request: the approver sends session/request_permission itself; done: run() answers.

    def _path(self, args: dict[str, Any], for_write: bool = False) -> Path | None:
        if not isinstance(args.get("path"), str):
            return None
        try:
            return self.agent.workspace.resolve(args["path"], for_write=for_write)
        except SandboxError:
            return None

    async def tool_call(self, call_id: str, name: str, args: dict[str, Any]) -> None:
        tool = self.agent.registry.get(name)
        title = tool.summary(args) if tool is not None else name
        path = self._path(args, for_write=name in FILE_TOOLS)
        if name in FILE_TOOLS and path is not None:
            self.files[call_id] = (path, await asyncio.to_thread(_read_file, path) if path.is_file() else None)
        runs_now = tool is not None and self.agent.permissions.check(name, tool.risk) == "allow"
        update: dict[str, Any] = {"sessionUpdate": "tool_call", "toolCallId": call_id, "title": title,
                                  "kind": convert.tool_kind(name), "status": "in_progress" if runs_now else "pending",
                                  "rawInput": args}
        if path is not None:
            update["locations"] = [{"path": str(path)}]
        await self.update(update)

    async def tool_result(self, call_id: str, name: str, ok: bool, output: str) -> None:
        content = []
        before = self.files.pop(call_id, None)
        if ok and before is not None:
            path, old = before
            new = await asyncio.to_thread(_read_file, path)
            if new is not None and new != old:
                content.append({"type": "diff", "path": str(path), "oldText": old, "newText": new})
        content.append(convert.text_content(convert.fenced(output)))
        await self.update({"sessionUpdate": "tool_call_update", "toolCallId": call_id,
                           "status": "completed" if ok else "failed", "content": content,
                           "rawOutput": {"ok": ok, "output": output}})

    # ------------------------------------------------------------ approvals

    async def approve(self, req: ApprovalRequest) -> Decision:
        content: list[dict[str, Any]] = []
        if req.name in FILE_TOOLS:
            ctx = ToolContext(self.agent.workspace, self.agent.config.command_timeout)
            try:
                change = await proposed_change(req.name, req.args, ctx)
            except (ToolFailure, SandboxError, OSError):
                change = None
            if change is not None:
                path, old, new = change
                content.append({"type": "diff", "path": str(path), "oldText": old, "newText": new})
        if not content and req.preview:
            content.append(convert.text_content(convert.fenced(req.preview, "diff" if req.name in FILE_TOOLS
                                                                else "sh")))
        what = f"{req.name} on {req.always_for}" if req.always_for else req.name
        params = {
            "sessionId": self.id,
            "toolCall": {"toolCallId": req.id, "title": req.summary, "kind": convert.tool_kind(req.name),
                         "status": "pending", "content": content, "rawInput": req.args},
            "options": [
                {"optionId": "allow", "name": "Allow", "kind": "allow_once"},
                {"optionId": "always", "name": f"Always allow {what} in this session", "kind": "allow_always"},
                {"optionId": "deny", "name": "Deny", "kind": "reject_once"},
            ],
        }
        try:
            res = await self.server.peer.request("session/request_permission", params)
        except RpcError:
            return Decision(allow=False)
        outcome = (res or {}).get("outcome") if isinstance(res, dict) else None
        chosen = outcome.get("optionId") if isinstance(outcome, dict) and outcome.get("outcome") == "selected" \
            else None
        if chosen not in ("allow", "always"):           # denied, cancelled, or something we don't know
            return Decision(allow=False)
        await self.update({"sessionUpdate": "tool_call_update", "toolCallId": req.id, "status": "in_progress"})
        return Decision(allow=True, always=chosen == "always")

    # ------------------------------------------------------------ slash commands

    async def command(self, name: str, arg: str) -> None:
        a = self.agent
        if name == "undo":
            try:
                changed = await asyncio.to_thread(a.undo)
                await self.say(f"Restored {len(changed)} file(s): " + ", ".join(f"`{p}`" for p in changed)
                               if changed else "Nothing had changed since that checkpoint.")
                if note := a.checkpoints.head_note:
                    await self.say(note)
            except CheckpointError as e:
                await self.say(str(e))
        elif name == "clear":
            a.reset()
            await self.say("Started a new conversation. Undo history is kept.")
        elif name == "compact":
            try:
                res = await a.compact(arg)
            except CompactError as e:
                await self.say(str(e))
                return
            except (OllamaError, httpx.HTTPError) as e:
                await self.say(f"**Error:** couldn't reach the model: {e}")
                return
            if res is None:
                await self.say("Nothing to compact yet: the conversation is still short.")
            else:
                await self.say(f"Compacted: ~{res[0]:,} → ~{res[1]:,} tokens. Your first request and the last "
                               "reply are kept word for word; everything between is now a summary.")
        elif name == "context" and arg:
            if self.busy:
                await self.say("Wait for the current task to finish (or stop it) first.")
                return
            _, message = await a.set_context(arg)
            await self.say(message)
            await self.update({"sessionUpdate": "config_option_update", "configOptions": self.config_options()})
        elif name == "context":
            await self.say(context_text(await a.context_report()))
        elif name == "jobs":
            await self.say(await self.jobs(arg))
        elif name == "status":
            await self.say("\n".join(f"- **{label}:** {text}" for label, text in await status_rows(a)))

    async def jobs(self, arg: str) -> str:
        ws = self.agent.workspace
        jobs = list(ws.jobs.values())
        sub, _, which = arg.partition(" ")
        which = which.strip()
        if sub == "stop":
            targets = jobs if which in ("", "all") else [j for j in jobs if str(j.id) == which]
            if not targets:
                return "Nothing to stop." if not jobs else f"There's no background job {which}; see /jobs."
            for job in targets:
                await ws.stop_job(job)
            return "\n".join(f"Stopped `{j.command[:60]}` (job {j.id})." for j in targets)
        if sub:
            return "Use /jobs to list what's running, or /jobs stop [number]."
        if not jobs:
            return "Nothing is running in the background."
        lines = []
        for job in jobs:
            url = job.url()
            state = f"running for {int(time.monotonic() - job.started)} s" if job.running \
                else f"stopped (exit code {job.proc.returncode})"
            lines.append(f"{job.id}. `{job.command[:70]}`" + (f" · {url}" if url else "") + f" · {state}")
        lines.append("\n/jobs stop 1 stops one; /jobs stop stops them all. They also stop when the session ends.")
        return "\n".join(lines)

    async def close(self) -> None:
        self.cancel()
        if self.task is not None:
            await asyncio.wait({self.task}, timeout=5)
        await self.agent.workspace.stop_all_jobs()
        await asyncio.to_thread(self.agent.checkpoints.discard)


def context_text(rep: Any) -> str:
    rows = [("pumila instructions", rep.instructions), (rep.project_file or "Project file", rep.project),
            ("Tool definitions", rep.tools), ("Your messages", rep.user), ("Replies", rep.replies),
            ("Tool calls", rep.tool_calls), ("Tool results", rep.tool_results), ("Summary", rep.summary)]
    free = max(0, rep.num_ctx - rep.reserve - rep.used)
    lines = [f"**Context** ≈ {rep.used:,} of {rep.num_ctx:,} tokens used · {free:,} free", ""]
    lines += [f"- {label}: {n:,}" for label, n in rows if n]
    lines.append(f"- Kept for the reply: {rep.reserve:,}")
    if rep.items:
        lines += ["", "Largest items:"] + [f"- {n:,} · {label}" for label, n in rep.items]
    lines += ["", "When space runs out, old tool output is trimmed, then older steps are summarised. "
              "/compact does that now; /clear starts over. Counts are estimates."]
    return "\n".join(lines)


class AcpServer:
    def __init__(self, transport: Transport, config: Config | None = None):
        cfg = config or load_config()
        self.backend = OllamaBackend(cfg.ollama_host)
        self.models = ModelManager(self.backend)     # shared: one model in memory across sessions
        self.sessions: dict[str, AcpSession] = {}
        self.boolean_options = False
        self._preload: asyncio.Task | None = None
        self.peer = Peer(transport, {
            "initialize": self.initialize,
            "authenticate": self.authenticate,
            "session/new": self.new_session,
            "session/prompt": self.prompt,
            "session/set_mode": self.set_mode,
            "session/set_config_option": self.set_config_option,
            "session/close": self.close_session,
        }, {"session/cancel": self.cancel})

    async def run(self) -> None:
        try:
            await self.peer.serve()
        finally:
            for s in list(self.sessions.values()):
                with contextlib.suppress(Exception):
                    await s.close()
            if self._preload is not None:
                self._preload.cancel()
            await self.peer.drain()

    def _session(self, params: dict[str, Any]) -> AcpSession:
        s = self.sessions.get(params.get("sessionId"))  # type: ignore[arg-type]
        if s is None:
            raise RpcError(NOT_FOUND, "Session not found.")
        return s

    # ------------------------------------------------------------ methods

    async def initialize(self, params: dict[str, Any]) -> dict[str, Any]:
        caps = params.get("clientCapabilities") or {}
        options = ((caps.get("session") or {}).get("configOptions") or {}) if isinstance(caps, dict) else {}
        self.boolean_options = isinstance(options, dict) and "boolean" in options
        return {
            "protocolVersion": PROTOCOL_VERSION,
            "agentCapabilities": {
                "loadSession": False,
                "promptCapabilities": {"image": False, "audio": False, "embeddedContext": True},
                "mcpCapabilities": {"http": False, "sse": False},
                "sessionCapabilities": {"close": {}},
            },
            "agentInfo": {"name": "pumila", "title": "pumila", "version": __version__},
            "authMethods": [],
        }

    async def authenticate(self, params: dict[str, Any]) -> dict[str, Any]:
        return {}                                   # local models: nothing to sign in to

    async def _installed_tool_models(self) -> list[str]:
        try:
            names = sorted(m["name"] for m in await self.backend.list_models())
        except (httpx.HTTPError, OllamaError):
            return []
        out = []
        for name in names:
            try:
                if "tools" in ((await self.backend.show(name)).get("capabilities") or []):
                    out.append(name)
            except (httpx.HTTPError, OllamaError):
                continue
        return out

    async def new_session(self, params: dict[str, Any]) -> Reply:
        root = _check_cwd(params.get("cwd"))
        cfg = load_config(root)
        if cfg.mode not in MODES:
            raise RpcError(INVALID_PARAMS, f"Invalid mode in your config: {cfg.mode!r}")
        holder: dict[str, AcpSession] = {}

        async def approver(req: ApprovalRequest) -> Decision:
            return await holder["s"].approve(req)

        agent = Agent(self.backend, self.models, Workspace(root, allow_secrets=cfg.allow_secrets), cfg, approver)
        session = AcpSession(self, agent, await self._installed_tool_models())
        holder["s"] = session
        self.sessions[session.id] = session
        if not agent.auto and agent.model in session.models and self._preload is None:
            # Load the model while the user types, as the CLI does. activate() keeps one model in memory.
            self._preload = asyncio.create_task(self._activate(agent.model, cfg.num_ctx))
        return Reply({"sessionId": session.id, "modes": session.modes(), "configOptions": session.config_options()},
                     then=lambda: self._announce(session))

    async def _activate(self, model: str, num_ctx: int) -> None:
        try:
            await self.models.activate(model, num_ctx)
        except (httpx.HTTPError, OllamaError) as e:
            print(f"pumila acp: couldn't preload {model}: {e}", file=sys.stderr)
        finally:
            self._preload = None

    async def _announce(self, session: AcpSession) -> None:
        """After session/new has been answered: the slash commands."""
        with contextlib.suppress(OSError, RpcError):
            await session.update({"sessionUpdate": "available_commands_update", "availableCommands": [
                {"name": n, "description": desc, **({"input": {"hint": hint}} if hint else {})}
                for n, (hint, desc) in COMMANDS.items()]})

    async def prompt(self, params: dict[str, Any]) -> dict[str, Any]:
        s = self._session(params)
        blocks = params.get("prompt")
        if not isinstance(blocks, list):
            raise RpcError(INVALID_PARAMS, "prompt must be a list of content blocks.")
        return {"stopReason": await s.prompt(blocks)}

    async def cancel(self, params: dict[str, Any]) -> None:
        s = self.sessions.get(params.get("sessionId"))  # type: ignore[arg-type]
        if s is not None:
            s.cancel()

    async def set_mode(self, params: dict[str, Any]) -> dict[str, Any]:
        s = self._session(params)
        s.set_option("mode", params.get("modeId"))
        await s.update({"sessionUpdate": "config_option_update", "configOptions": s.config_options()})
        return {}

    async def set_config_option(self, params: dict[str, Any]) -> dict[str, Any]:
        s = self._session(params)
        config_id = params.get("configId")
        if config_id == "context":
            if s.busy:
                raise RpcError(INVALID_PARAMS, "Wait for the current task to finish (or stop it) first.")
            ok, message = await s.agent.set_context(str(params.get("value")))
            if not ok:
                raise RpcError(INVALID_PARAMS, message)
            if "Note:" in message:                   # above what was measured on this Mac: say so
                await s.say(message[message.index("Note:"):])
            return {"configOptions": s.config_options()}
        s.set_option(str(config_id), params.get("value"))
        if config_id == "mode":
            await s.update({"sessionUpdate": "current_mode_update", "currentModeId": s.agent.mode})
        return {"configOptions": s.config_options()}

    async def close_session(self, params: dict[str, Any]) -> dict[str, Any]:
        s = self.sessions.pop(params.get("sessionId"), None)  # type: ignore[arg-type]
        if s is not None:
            await s.close()
        return {}
