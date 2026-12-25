"""Agent sessions over HTTP for the web UI (and any other local client).

Each session wraps one `Agent` working in one folder. A run is an asyncio
task that pushes events into a queue; `POST .../run` streams that queue as
NDJSON (the same event dicts the CLI renders). Approvals wait on a future
that `POST .../approve` resolves. `POST .../stop`, or closing the stream,
cancels the run.

`GET .../context` shows what fills the context window, measured as the trimmer
measures it, so the web meter reaches the budget exactly when a trim happens.

Sessions live in memory and are lost when the server restarts.
"""
from __future__ import annotations

import asyncio
import json
import secrets
import sys
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ..core.agent import Agent, ApprovalRequest, Decision, Done, Error, Event
from ..core.agent.context import TRIM_TARGET
from ..core.agent.loop import CompactError
from ..core.config import load_config
from ..core.llm import OllamaBackend
from ..core.models import ModelManager
from ..core.tools import MODES, Workspace
from ..core.tools.checkpoint import CheckpointError
from ..core.tools.sandbox import too_broad


class WebSession:
    def __init__(self, agent: Agent):
        self.id = secrets.token_hex(6)
        self.agent = agent
        self.task: asyncio.Task | None = None
        self.queue: asyncio.Queue | None = None
        self.pending: dict[str, asyncio.Future] = {}
        self.last_task = ""
        self.compacting = False

    @property
    def busy(self) -> bool:
        return self.compacting or (self.task is not None and not self.task.done())

    async def approver(self, req: ApprovalRequest) -> Decision:
        fut = asyncio.get_running_loop().create_future()
        self.pending[req.id] = fut
        try:
            return await fut
        finally:
            self.pending.pop(req.id, None)

    def start(self, text: str) -> asyncio.Queue:
        self.last_task = text
        return self._start(self.agent.run(text))

    def ask(self, question: str) -> asyncio.Queue:
        """/btw: a side question, streamed like a task but left out of the conversation."""
        return self._start(self.agent.side_question(question))

    def _start(self, events: AsyncIterator[Event]) -> asyncio.Queue:
        self.queue = asyncio.Queue()
        self.task = asyncio.create_task(self._pump(events, self.queue))
        return self.queue

    async def _pump(self, events: AsyncIterator[Event], queue: asyncio.Queue) -> None:
        try:
            async for ev in events:
                await queue.put(ev.to_dict())
        except asyncio.CancelledError:
            await queue.put(Done("stopped").to_dict())
        except Exception as e:  # noqa: BLE001 - report anything unexpected to the UI instead of hanging
            await queue.put(Error(f"Internal error: {type(e).__name__}: {e}").to_dict())
            await queue.put(Done("error").to_dict())
        finally:
            await events.aclose()           # type: ignore[attr-defined]
            await queue.put(None)

    def stop(self) -> bool:
        if self.busy:
            assert self.task is not None
            self.task.cancel()
            return True
        return False

    def info(self) -> dict:
        a = self.agent
        return {"id": self.id, "workspace": str(a.workspace.root), "name": a.workspace.root.name,
                "model": a.model, "auto": a.auto, "mode": a.mode, "think": a.config.think, "num_ctx": a.config.num_ctx,
                "busy": self.busy,
                "can_undo": a.checkpoints.can_undo(), "last_task": self.last_task,
                "awaiting_approval": list(self.pending)}


class NewSession(BaseModel):
    workspace: str
    model: str | None = None
    mode: str | None = None


class SessionPatch(BaseModel):
    model: str | None = None
    mode: str | None = None
    think: bool | None = None


class ContextReq(BaseModel):
    size: str


class RunReq(BaseModel):
    task: str


class BtwReq(BaseModel):
    question: str


class CompactReq(BaseModel):
    focus: str = ""


class ApproveReq(BaseModel):
    call_id: str
    allow: bool
    always: bool = False
    feedback: str = ""


def _check_workspace(path: str) -> Path:
    root = Path(path).expanduser()
    if not root.is_absolute():
        example = r"C:\Users\you\code\project" if sys.platform == "win32" else "/Users/you/code/project"
        raise HTTPException(400, f"Use an absolute path, e.g. {example}")
    root = root.resolve()
    if not root.is_dir():
        raise HTTPException(400, f"Not a folder: {root}")
    if too_broad(root):
        raise HTTPException(400, "That folder is too broad. Choose a project folder.")
    return root


def create_agent_router(backend: OllamaBackend, models: ModelManager) -> APIRouter:
    router = APIRouter(prefix="/api/agent")
    sessions: dict[str, WebSession] = {}

    def get(sid: str) -> WebSession:
        s = sessions.get(sid)
        if s is None:
            raise HTTPException(404, "Agent session not found")
        return s

    @router.get("/sessions")
    def list_sessions():
        return [s.info() for s in sessions.values()]

    @router.post("/sessions")
    def create_session(req: NewSession):
        root = _check_workspace(req.workspace)
        if req.mode is not None and req.mode not in MODES:
            raise HTTPException(400, f"mode must be one of {', '.join(MODES)}")
        cfg = load_config(root, {"model": req.model, "mode": req.mode})
        if cfg.mode not in MODES:
            raise HTTPException(400, f"Invalid mode in your config: {cfg.mode!r}")
        holder: dict[str, WebSession] = {}

        async def approver(r: ApprovalRequest) -> Decision:
            return await holder["s"].approver(r)

        agent = Agent(backend, models, Workspace(root, allow_secrets=cfg.allow_secrets), cfg, approver)
        session = WebSession(agent)
        holder["s"] = session
        sessions[session.id] = session
        return {**session.info(), "notes": cfg.notes}

    @router.get("/sessions/{sid}")
    def session_info(sid: str):
        return get(sid).info()

    @router.patch("/sessions/{sid}")
    def patch_session(sid: str, req: SessionPatch):
        s = get(sid)
        if s.busy:
            raise HTTPException(409, "Wait for the current task to finish (or stop it) first.")
        if req.mode is not None:
            if req.mode not in MODES:
                raise HTTPException(400, f"mode must be one of {', '.join(MODES)}")
            s.agent.set_mode(req.mode)
        if req.model:
            s.agent.set_model(req.model)
        if req.think is not None:
            s.agent.config = replace(s.agent.config, think=req.think)
        return s.info()

    @router.post("/sessions/{sid}/context")
    async def set_context(sid: str, req: ContextReq):
        s = get(sid)
        if s.busy:
            raise HTTPException(409, "Wait for the current task to finish (or stop it) first.")
        ok, message = await s.agent.set_context(req.size)
        if not ok:
            raise HTTPException(400, message)
        return {**s.info(), "message": message}

    @router.delete("/sessions/{sid}")
    async def delete_session(sid: str):
        s = get(sid)
        sessions.pop(sid, None)
        if s.stop():
            await asyncio.wait({s.task}, timeout=5)
        s.agent.workspace.kill_jobs_now()        # dev servers it started end with the session
        await s.agent.workspace.stop_all_jobs()  # and its browser
        await asyncio.to_thread(s.agent.checkpoints.discard)     # and its undo snapshots
        return {"ok": True}

    @router.post("/sessions/{sid}/run")
    async def run(sid: str, req: RunReq):
        s = get(sid)
        text = req.task.strip()
        if not text:
            raise HTTPException(400, "Empty task")
        if s.busy:
            raise HTTPException(409, "This session is already working on a task.")
        return stream(s, s.start(text))

    @router.post("/sessions/{sid}/btw")
    async def btw(sid: str, req: BtwReq):
        s = get(sid)
        question = req.question.strip()
        if not question:
            raise HTTPException(400, "Empty question")
        if s.busy:
            raise HTTPException(409, "This session is working on a task; ask when it's done.")
        return stream(s, s.ask(question))

    def stream(s: WebSession, queue: asyncio.Queue) -> StreamingResponse:
        async def lines():
            try:
                while (item := await queue.get()) is not None:
                    yield json.dumps(item) + "\n"
            finally:
                s.stop()     # client went away (closed tab or pressed Stop): stop the run too

        return StreamingResponse(lines(), media_type="application/x-ndjson")

    @router.post("/sessions/{sid}/approve")
    def approve(sid: str, req: ApproveReq):
        s = get(sid)
        fut = s.pending.get(req.call_id)
        if fut is None or fut.done():
            raise HTTPException(404, "No pending approval with that id")
        fut.set_result(Decision(allow=req.allow, always=req.always, feedback=req.feedback.strip()))
        return {"ok": True}

    @router.post("/sessions/{sid}/stop")
    def stop(sid: str):
        return {"ok": True, "stopped": get(sid).stop()}

    @router.post("/sessions/{sid}/undo")
    async def undo(sid: str):
        s = get(sid)
        if s.busy:
            raise HTTPException(409, "Stop the current task before undoing.")
        try:
            changed = await asyncio.to_thread(s.agent.undo)
        except CheckpointError as e:
            raise HTTPException(400, str(e)) from e
        return {"ok": True, "restored": changed, "note": s.agent.checkpoints.head_note}

    @router.get("/sessions/{sid}/context")
    async def context(sid: str):
        a = get(sid).agent
        rep = await a.context_report()
        ratio = a.token_ratio
        parts = {"instructions": rep.instructions, "project": rep.project, "user": rep.user,
                 "replies": rep.replies + rep.tool_calls, "tool_results": rep.tool_results, "summary": rep.summary}
        parts = {k: round(v * ratio) for k, v in parts.items()}
        used, budget = a.context_fill()
        if not a.messages:              # before the first task: what the first request will carry
            used = sum(parts.values())
        return {"num_ctx": rep.num_ctx, "budget": budget, "used": used, "trim_to": round(budget * TRIM_TARGET),
                "tools": round(rep.tools * ratio), "reserve": rep.reserve, "parts": parts,
                "project_file": rep.project_file,
                "items": [{"label": label, "tokens": round(n * ratio)} for label, n in rep.items]}

    @router.post("/sessions/{sid}/compact")
    async def compact(sid: str, req: CompactReq):
        s = get(sid)
        if s.busy:
            raise HTTPException(409, "Stop the current task first.")
        s.compacting = True
        try:
            res = await s.agent.compact(req.focus.strip())
        except CompactError as e:
            raise HTTPException(400, str(e)) from e
        finally:
            s.compacting = False
        if res is None:
            return {"ok": True, "compacted": False}
        ratio = s.agent.token_ratio          # in the meter's terms
        return {"ok": True, "compacted": True, "before": round(res[0] * ratio), "after": round(res[1] * ratio)}

    @router.post("/sessions/{sid}/clear")
    def clear(sid: str):
        s = get(sid)
        if s.busy:
            raise HTTPException(409, "Stop the current task first.")
        s.agent.reset()
        return {"ok": True}

    return router
