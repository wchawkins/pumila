"""Web server for the pumila browser UI: Agent (a project folder) and Chat (no files)."""
from __future__ import annotations

import asyncio
import json
import logging
import mimetypes
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .. import __version__
from ..core import store, system
from ..core.config import load_config
from ..core.llm import OllamaBackend, OllamaError
from ..core.models import ModelManager
from ..core.models.catalog import suggested_for
from .agent_api import create_agent_router
from .auth import LocalOnlyAuth, load_or_create_token
from .info_api import create_info_router

STATIC_DIR = Path(__file__).resolve().parent / "static"
NO_THINKING_NOTICE = "This model doesn't support thinking. Answering without it."
STAT_KEYS = ("eval_count", "eval_duration", "total_duration")


def ndjson(obj: dict) -> str:
    return json.dumps(obj) + "\n"


# What the browser is told when Ollama doesn't answer. The exception's own text stays out of responses
# (it can carry internals such as paths); the server's log has it.
UNREACHABLE = "Ollama isn't reachable. Is it running?"
log = logging.getLogger("pumila.server")


def unreachable(e: Exception) -> str:
    log.warning("Ollama request failed: %r", e)
    return UNREACHABLE


def _unreachable(e: Exception) -> HTTPException:
    return HTTPException(503, unreachable(e))


class PullReq(BaseModel):
    name: str


class ActivateReq(BaseModel):
    name: str
    num_ctx: int | None = None


class NewConv(BaseModel):
    model: str | None = None
    think: bool = False


class ConvPatch(BaseModel):
    title: str | None = None
    model: str | None = None
    system_prompt: str | None = None
    temperature: float | None = None
    num_ctx: int | None = None
    think: bool | None = None


class ChatReq(BaseModel):
    content: str


def _auto_title(text: str) -> str:
    title = " ".join(text.split())
    return title[:60] + ("…" if len(title) > 60 else "")


def create_app(backend: OllamaBackend | None = None, token: str | None = None,
               extra_hosts: tuple[str, ...] = ()) -> FastAPI:
    """Build the web app. `token` defaults to the one saved in the data dir;
    `extra_hosts` adds allowed Host names (tests use "testserver")."""
    backend = backend or OllamaBackend()
    models = ModelManager(backend)
    store.init()
    token = token or load_or_create_token(store.data_dir())

    app = FastAPI(title="pumila", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.token = token
    app.add_middleware(LocalOnlyAuth, token=token, extra_hosts=extra_hosts)
    app.include_router(create_agent_router(backend, models))
    app.include_router(create_info_router())

    def require_conv(conv_id: int) -> dict:
        conv = store.get_conversation(conv_id)
        if conv is None:
            raise HTTPException(404, "Conversation not found")
        return conv

    # ---------- health & models ----------

    @app.get("/api/health")
    async def health():
        try:
            return {"ok": True, "version": await backend.version(), "host": backend.host}
        except Exception:  # noqa: BLE001 - any failure means "not reachable"; polled, so not logged
            return {"ok": False, "error": UNREACHABLE, "host": backend.host}

    @app.get("/api/models")
    async def list_models():
        try:
            found = await backend.list_models()
        except httpx.HTTPError as e:
            raise _unreachable(e) from e

        async def capabilities(name: str) -> list[str] | None:
            try:
                return (await backend.show(name)).get("capabilities")
            except (OllamaError, httpx.HTTPError):
                return None          # unknown: the UI just shows no tags

        # What each model can do (tools, thinking, vision): a model without tools can't run the agent.
        caps = await asyncio.gather(*(capabilities(m["name"]) for m in found))
        return [{**m, "capabilities": c} for m, c in zip(found, caps, strict=True)]

    @app.get("/api/models/suggested")
    def suggested():
        return [m.to_dict() for m in suggested_for(system.unified_memory_gb())]

    @app.post("/api/models/pull")
    async def pull(req: PullReq):
        name = req.name.strip()
        if not name:
            raise HTTPException(400, "Model name required")

        async def gen():
            try:
                async for chunk in backend.pull_stream(name):
                    yield ndjson(chunk)
            except httpx.HTTPError as e:
                yield ndjson({"error": unreachable(e)})

        return StreamingResponse(gen(), media_type="application/x-ndjson")

    @app.get("/api/models/running")
    async def running():
        try:
            return [
                {"name": m["name"], "size": m.get("size"), "size_vram": m.get("size_vram"),
                 "context_length": m.get("context_length"), "expires_at": m.get("expires_at")}
                for m in await backend.running_models()
            ]
        except httpx.HTTPError as e:
            raise _unreachable(e) from e

    @app.post("/api/models/activate")
    async def activate(req: ActivateReq):
        # Without a size: the one the agent will ask for (this Mac's tier, the user's config), or Ollama
        # would load the model a second time when a project is opened.
        num_ctx = req.num_ctx if req.num_ctx is not None else load_config().num_ctx
        try:
            return await models.activate(req.name, num_ctx)
        except OllamaError as e:
            raise HTTPException(e.status, e.message) from e
        except httpx.HTTPError as e:
            raise _unreachable(e) from e

    @app.post("/api/models/unload")
    async def unload_all():
        try:
            return {"ok": True, "unloaded": await models.unload_all()}
        except OllamaError as e:
            raise HTTPException(e.status, e.message) from e
        except httpx.HTTPError as e:
            raise _unreachable(e) from e

    @app.delete("/api/models/{name:path}")
    async def delete_model(name: str):
        try:
            await backend.delete_model(name)
        except OllamaError as e:
            raise HTTPException(e.status, e.message) from e
        except httpx.HTTPError as e:
            raise _unreachable(e) from e
        return {"ok": True}

    # ---------- conversations ----------

    @app.get("/api/conversations")
    def list_conversations():
        return store.list_conversations()

    @app.post("/api/conversations")
    def create_conversation(req: NewConv):
        conv = store.create_conversation(req.model)
        return store.update_conversation(conv["id"], {"think": req.think})

    @app.get("/api/conversations/{conv_id}")
    def get_conversation(conv_id: int):
        conv = require_conv(conv_id)
        return {**conv, "messages": store.get_messages(conv_id)}

    @app.patch("/api/conversations/{conv_id}")
    def patch_conversation(conv_id: int, req: ConvPatch):
        require_conv(conv_id)
        return store.update_conversation(conv_id, req.model_dump(exclude_none=True))

    @app.delete("/api/conversations/{conv_id}")
    def delete_conversation(conv_id: int):
        store.delete_conversation(conv_id)
        return {"ok": True}

    # ---------- chat ----------

    @app.post("/api/conversations/{conv_id}/chat")
    async def chat(conv_id: int, req: ChatReq):
        conv = require_conv(conv_id)
        content = req.content.strip()
        if not content:
            raise HTTPException(400, "Empty message")
        if not conv["model"]:
            raise HTTPException(400, "No model selected for this conversation")

        is_first = not store.get_messages(conv_id)
        store.add_message(conv_id, "user", content)
        if is_first:
            store.update_conversation(conv_id, {"title": _auto_title(content)})

        history = []
        if conv["system_prompt"].strip():
            history.append({"role": "system", "content": conv["system_prompt"]})
        history += [{"role": m["role"], "content": m["content"]} for m in store.get_messages(conv_id)]
        options = {"temperature": conv["temperature"], "num_ctx": conv["num_ctx"]}

        async def gen():
            answer, thinking = [], []
            think = conv["think"]
            try:
                # Only this chat's model may be in memory (covers chats opened
                # without the model picker, and models loaded by other clients).
                await models.ensure_only(conv["model"], conv["num_ctx"])
                for attempt in range(2):
                    retry = False
                    async for chunk in backend.chat_stream(conv["model"], history, options, think):
                        if "error" in chunk:
                            # A model without thinking support: retry once with think off.
                            if think and attempt == 0 and "think" in str(chunk["error"]).lower():
                                think, retry = False, True
                                yield ndjson({"notice": NO_THINKING_NOTICE})
                                break
                            yield ndjson({"error": chunk["error"]})
                            return
                        msg = chunk.get("message", {})
                        if msg.get("thinking"):
                            thinking.append(msg["thinking"])
                            yield ndjson({"thinking": msg["thinking"]})
                        if msg.get("content"):
                            answer.append(msg["content"])
                            yield ndjson({"content": msg["content"]})
                        if chunk.get("done"):
                            stats = {k: chunk.get(k) for k in STAT_KEYS}
                            yield ndjson({"done": True, "stats": stats})
                    if not retry:
                        break
            except OllamaError as e:                  # Ollama's own answer, e.g. a model that won't load
                yield ndjson({"error": e.message})
            except httpx.HTTPError as e:
                yield ndjson({"error": unreachable(e)})
            finally:
                # Runs on completion and when the client presses Stop (disconnects),
                # so partial replies are kept.
                if answer or thinking:
                    store.add_message(conv_id, "assistant", "".join(answer), "".join(thinking))

        return StreamingResponse(gen(), media_type="application/x-ndjson")

    # ---------- static frontend ----------

    @app.get("/")
    def index():
        return FileResponse(STATIC_DIR / "index.html")

    # On Windows, mimetypes reads the registry, which can map .js or .css to text/plain; browsers then
    # refuse the stylesheet and, with nosniff, the scripts.
    mimetypes.add_type("text/javascript", ".js")
    mimetypes.add_type("text/css", ".css")
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app
