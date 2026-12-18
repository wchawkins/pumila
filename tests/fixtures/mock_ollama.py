"""A small fake Ollama server for tests (CI has no GPU and no real models).

Implements the endpoints pumila uses. Chat replies are scripted: tests
put response "turns" in `SCRIPT`; each turn is a list of message dicts that
are streamed as chunks. With an empty script it replies "Hello **world**".
"""
from __future__ import annotations

import asyncio
import json

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

app = FastAPI()

MODELS: list[dict] = []
LOADED: dict[str, dict] = {}      # name -> {"context_length": int}
REQUESTS: list[dict] = []         # every /api/chat body, for assertions
SCRIPT: list[list[dict]] = []     # queued chat turns
LOADS: list[tuple[str, int]] = []  # every (re)load: a new model, or the same one at a different num_ctx
STICKY_CONTEXT = False  # like Ollama's MLX runner: a loaded model keeps its context whatever num_ctx asks
PROMPT_TOKENS: int | None = None  # if set, chat replies report this prompt_eval_count (Ollama's real token count)
CLASSIFY: dict = {"category": "debug"}  # reply to structured-output (format=...) requests, e.g. the router
CAPABILITIES = {"qwen3.5:9b": ["completion", "tools", "thinking", "vision"],
                "gemma4:12b-it-qat": ["completion", "tools", "thinking", "vision", "audio"],
                "qwen3.5:4b": ["completion", "tools", "thinking", "vision"],
                "nothink:1b": ["completion"]}


def reset() -> None:
    MODELS[:] = [{"name": n, "size": 1_000_000_000, "details": {"parameter_size": "9B"}}
                 for n in ("qwen3.5:9b", "gemma4:12b-it-qat", "nothink:1b")]
    LOADED.clear()
    REQUESTS.clear()
    SCRIPT.clear()
    LOADS.clear()
    CLASSIFY.clear()
    CLASSIFY["category"] = "debug"
    global STICKY_CONTEXT, PROMPT_TOKENS
    STICKY_CONTEXT = False
    PROMPT_TOKENS = None



def _load(name: str, num_ctx: int) -> None:
    if STICKY_CONTEXT and name in LOADED:
        return
    if LOADED.get(name, {}).get("context_length") != num_ctx:
        LOADS.append((name, num_ctx))
    LOADED[name] = {"context_length": num_ctx}


reset()


def _known(name: str) -> bool:
    return any(m["name"] == name for m in MODELS)


def _missing(name: str) -> JSONResponse:
    return JSONResponse({"error": f"model '{name}' not found"}, status_code=404)


@app.get("/api/version")
def version():
    return {"version": "mock"}


@app.get("/api/tags")
def tags():
    return {"models": MODELS}


@app.get("/api/ps")
def ps():
    return {"models": [{"name": n, "model": n, "size": 1, "size_vram": 1, **v} for n, v in LOADED.items()]}


@app.post("/api/show")
async def show(req: Request):
    name = (await req.json())["model"]
    if not _known(name):
        return _missing(name)
    family = name.split(":")[0]
    return {"capabilities": CAPABILITIES.get(name, ["completion"]), "details": {"family": family},
            "model_info": {f"{family}.context_length": 262144}}


@app.post("/api/generate")
async def generate(req: Request):
    body = await req.json()
    name = body["model"]
    if not _known(name):
        return _missing(name)
    if body.get("keep_alive") == 0:
        LOADED.pop(name, None)
        return {"model": name, "done": True, "done_reason": "unload"}
    _load(name, (body.get("options") or {}).get("num_ctx", 4096))
    return {"model": name, "done": True, "done_reason": "load"}


@app.delete("/api/delete")
async def delete(req: Request):
    name = (await req.json())["model"]
    if not _known(name):
        return _missing(name)
    MODELS[:] = [m for m in MODELS if m["name"] != name]
    return {}


@app.post("/api/pull")
async def pull(req: Request):
    name = (await req.json())["model"]

    async def gen():
        yield json.dumps({"status": "pulling manifest"}) + "\n"
        for done in (0, 500, 1000):
            yield json.dumps({"status": "downloading", "total": 1000, "completed": done}) + "\n"
        MODELS.append({"name": name, "size": 1000, "details": {}})
        yield json.dumps({"status": "success"}) + "\n"

    return StreamingResponse(gen())


@app.post("/api/chat")
async def chat(req: Request):
    body = await req.json()
    REQUESTS.append(body)
    name = body["model"]
    if not _known(name):
        return _missing(name)
    if body.get("think") and "thinking" not in CAPABILITIES.get(name, []):
        return JSONResponse({"error": f'"{name}" does not support thinking'}, status_code=400)
    _load(name, (body.get("options") or {}).get("num_ctx", 4096))

    if body.get("format"):     # structured output: answer without consuming a scripted turn
        scripted, turn = True, [{"content": json.dumps(CLASSIFY)}]
    else:
        scripted = bool(SCRIPT)
        turn = SCRIPT.pop(0) if scripted else [{"content": "Hello "}, {"content": "**world**"}]

    async def gen():
        if body.get("think") and not scripted:
            yield json.dumps({"message": {"role": "assistant", "content": "", "thinking": "Let me think."},
                              "done": False}) + "\n"
        for part in turn:
            await asyncio.sleep(0)
            if "error" in part:            # Ollama reports some failures mid-stream, e.g. unparseable tool calls
                yield json.dumps({"error": part["error"]}) + "\n"
                return
            yield json.dumps({"message": {"role": "assistant", "content": "", **part}, "done": False}) + "\n"
        yield json.dumps({"message": {"role": "assistant", "content": ""}, "done": True,
                          "eval_count": 3, "eval_duration": 100_000_000, "total_duration": 1,
                          **({"prompt_eval_count": PROMPT_TOKENS} if PROMPT_TOKENS else {})}) + "\n"

    return StreamingResponse(gen())
