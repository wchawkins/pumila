"""The agent loop: model -> tool calls -> results -> model, until the task is done.

`Agent.run(task)` is an async generator of events (see events.py). Every
interface consumes the same stream. Approvals are requested through the
`approver` callback, which each interface implements (a terminal prompt, a
browser button, an IDE dialog). To stop a run, stop iterating: call
`aclose()` on the generator, or cancel the task that is consuming it.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field, replace
from typing import Any

import httpx

from .. import context_size, system
from ..config import DEFAULT_MODEL, Config, project_config_path, user_config_path
from ..llm.ollama import OllamaBackend, OllamaError
from ..models.manager import ModelManager
from ..prompts import load as load_prompt
from ..prompts import project_instructions, render_system_prompt
from ..router import Router
from ..text import estimate_tokens
from ..tools.base import Tool, ToolContext, ToolRegistry
from ..tools.builtin import ToolFailure, default_registry, run_tool
from ..tools.checkpoint import Checkpointer, CheckpointError, is_cache
from ..tools.permissions import Permissions
from ..tools.sandbox import SandboxError, Workspace
from .context import (
    EDIT_ARGS,
    TRIM_MARKERS,
    TRIM_TARGET,
    budget_for,
    message_tokens,
    render_for_summary,
    split_for_summary,
    trim_tool_outputs,
)
from .events import (
    ApprovalRequest,
    Content,
    Decision,
    Done,
    Error,
    Event,
    Notice,
    Route,
    Thinking,
    ToolCall,
    ToolResult,
)

Approver = Callable[[ApprovalRequest], Awaitable[Decision]]

MAX_INVALID_STREAK = 3   # consecutive steps with only invalid calls before giving up
REPEAT_NUDGE = 3         # the same call with the same result this many times in a row: tell the model
REPEAT_STOP = 5          # ... and this many: stop the run

# Ollama's message when a model's tool call isn't valid JSON (e.g. 'invalid arguments in call to tool
# "list_dir": invalid character ...; repair failed to produce valid JSON arguments'), or, for models
# that write calls as XML (qwen3.5), isn't valid XML ('XML syntax error on line 6: element <function>
# closed by </parameter>', H25). That's a model mistake to retry, like any other invalid call, not a
# reason to end the run.
_TOOL_PARSE_ERROR = re.compile(r"invalid arguments in call to tool|failed to parse (json|tool)|"
                               r"repair failed to produce valid json|XML syntax error", re.IGNORECASE)


SUMMARY_PREFIX = "[Summary of earlier work]"


class CompactError(Exception):
    """The model couldn't summarise the conversation."""


@dataclass
class ContextReport:
    """Where the context window goes, in estimated tokens."""
    num_ctx: int
    reserve: int                 # kept free for the model's reply
    tools: int                   # tool definitions, sent with every request
    budget: int = 0              # past this, old tool output is trimmed, then the middle is summarised
    instructions: int = 0        # pumila's system prompt (without the project file)
    project: int = 0             # AGENTS.md or SMOLCODER.md
    project_file: str = ""
    user: int = 0
    replies: int = 0             # the model's text (and message overhead)
    tool_calls: int = 0          # arguments of the model's tool calls (write_file content can be large)
    tool_results: int = 0
    summary: int = 0
    items: list[tuple[str, int]] = field(default_factory=list)   # largest single items

    @property
    def used(self) -> int:
        return (self.instructions + self.project + self.tools + self.user + self.replies + self.tool_calls
                + self.tool_results + self.summary)


class Agent:
    def __init__(self, backend: OllamaBackend, models: ModelManager, workspace: Workspace,
                 config: Config, approver: Approver | None = None, registry: ToolRegistry | None = None):
        self.backend = backend
        self.models = models
        self.workspace = workspace
        self.config = config
        self.start_config = config          # as loaded, for /status: what this session has changed since
        self.approver = approver
        self.registry = registry or default_registry(browser=config.browser, read_web=config.read_web)
        self.permissions = Permissions(config.mode)  # type: ignore[arg-type]
        self.checkpoints = Checkpointer(workspace.root)
        # "auto": the router picks a model at the start of each task; self.model is the last pick.
        self.auto = config.model == "auto"
        self.model = DEFAULT_MODEL if self.auto else config.model
        rcfg = config.router or {}
        self.router = Router(backend, roles=rcfg.get("roles"), switch_margin=float(rcfg.get("switch_margin", 0.2)),
                             classifier_model=rcfg.get("model"))
        self.messages: list[dict[str, Any]] = []
        # eval_* is generation, prompt_eval_* is prefill; text_calls counts tool calls recovered from text.
        # loops: replies cut off because they kept repeating a line; repeats: tool results that told the
        # model it had made the same call with the same result several times in a row.
        self.stats = {"steps": 0, "eval_count": 0, "eval_seconds": 0.0,
                      "prompt_eval_count": 0, "prompt_eval_seconds": 0.0, "text_calls": 0, "invalid_calls": 0,
                      "loops": 0, "repeats": 0, "memory_stepdowns": 0}
        self._model_info: dict[str, dict] = {}
        self._call_seq = 0
        self._pending: list[str] = []      # tool calls not yet answered (kept for clean stops)
        self._last_call_valid = True
        self._last_call: tuple | None = None   # (tool, arguments, result) of the last call
        self._same_calls = 0                    # how many times in a row it has come back identical
        self._no_change_edits: dict[str, int] = {}   # per path: edits that would have changed nothing
        self._notes: list[str] = []             # told to the model with the next task (an undo, a shared command)
        self._token_ratio = 1.0                 # real tokens (Ollama's count) per estimated token, from the last reply

    # ------------------------------------------------------------ settings

    def set_model(self, name: str) -> None:
        """Choose a model, or "auto" to let the router choose for each task."""
        self.auto = name == "auto"
        if not self.auto:
            self.model = name

    async def set_context(self, text: str) -> tuple[bool, str]:
        """/context <size>: (whether it was set, what to tell the user). For this session; the model is
        reloaded at the new size with the next request. Not while a task runs: the interfaces check."""
        n = context_size.parse_size(text)
        if n is None:
            return False, f"'{text}' isn't a size. Try /context 32k (or 32768)."
        top = None
        with contextlib.suppress(OllamaError, httpx.HTTPError):
            top = (await self.model_info()).get("context_length")
        high = min(context_size.MAX_NUM_CTX, top or context_size.MAX_NUM_CTX)
        if not context_size.MIN_NUM_CTX <= n <= high:
            most = f", the most {self.model} takes" if high == top else ""
            return False, (f"Choose a size from {context_size.label(context_size.MIN_NUM_CTX)} "
                           f"to {context_size.label(high)}{most}.")
        start = self.start_config
        if start.sources.get("num_ctx") == "project config" and n > start.num_ctx:
            return False, (f"This project's config ({project_config_path(self.workspace.root).name} in .pumila) "
                           f"caps the context at {context_size.label(start.num_ctx)}.")
        old = self.config.num_ctx
        self.config = replace(self.config, num_ctx=n)
        lines = [f"Context: {context_size.label(n)} tokens for this session (was {context_size.label(old)}). "
                 f"The model reloads at that size with the next request. To keep it, set num_ctx = {n} "
                 f"in {user_config_path()}."]
        used, budget = self.context_fill()
        if used > budget:
            lines.append("The conversation is bigger than that: the next task trims or summarises it first.")
        if warning := context_size.memory_warning(n, system.unified_memory_gb()):
            lines.append(warning)
        return True, " ".join(lines)

    def set_mode(self, mode: str) -> None:
        self.permissions = Permissions(mode)  # type: ignore[arg-type]

    @property
    def mode(self) -> str:
        return self.permissions.mode

    def reset(self) -> None:
        """Forget the conversation (checkpoints are kept, so /undo still works)."""
        self.messages.clear()
        self._notes.clear()

    def undo(self) -> list[str]:
        """Restore the files to before the last turn (blocking: run it in a thread). Returns the files
        restored, leaving out caches such as __pycache__ unless nothing else changed. The model is told
        with the next task: its history still shows the undone changes, and without the note it
        "notices" they're gone and makes them again. Raises CheckpointError."""
        changed = self.checkpoints.undo()
        changed = [p for p in changed if not is_cache(p)] or changed
        if changed and self.messages:
            names = ", ".join(changed[:10]) + (f" and {len(changed) - 10} more" if len(changed) > 10 else "")
            verb = "is" if len(changed) == 1 else "are"
            kept = (" Git commits and the checked-out branch were left as they are."
                    if self.checkpoints.head_note else "")
            self.tell(f"[The user undid your last changes: {names} {verb} back to how they were before.{kept} "
                      "Don't make those changes again unless asked.]")
        return changed

    def tell(self, note: str) -> None:
        """Queue a note for the model: it goes in front of the next task, so history stays a plain
        extension of the last request (no reprocessing of the prompt)."""
        self._notes.append(note)

    def context_usage(self) -> tuple[int, int]:
        """(estimated tokens used, budget) for the current conversation."""
        tools_tokens = estimate_tokens(json.dumps(self._tool_schemas()))
        return message_tokens(self.messages), budget_for(self.config.num_ctx, tools_tokens)

    async def context_report(self) -> ContextReport:
        """Where the context window goes, by category, with the largest single items. Estimates."""
        tools = estimate_tokens(json.dumps(self._tool_schemas()))
        rep = ContextReport(num_ctx=self.config.num_ctx, reserve=self.config.num_ctx - tools
                            - budget_for(self.config.num_ctx, tools), tools=tools)
        rep.budget = budget_for(self.config.num_ctx, tools)
        if self.messages and self.messages[0].get("role") == "system":
            system = self.messages[0].get("content") or ""
        else:                                  # before the first task: what the next request will carry
            try:
                family = (await self.model_info()).get("family")
            except (OllamaError, httpx.HTTPError):
                family = None
            system = render_system_prompt(root=self.workspace.root, model=self.model, mode=self.mode,
                                          test_command=self.config.test_command, details_family=family)
        project = project_instructions(self.workspace.root)
        if project:
            rep.project_file, rep.project = project[0], estimate_tokens(project[1])
        rep.instructions = 4 + estimate_tokens(system) - rep.project
        for m in self.messages[1:] if self.messages[:1] and self.messages[0].get("role") == "system" \
                else self.messages:
            text = m.get("content") or ""
            n = 4 + estimate_tokens(text)
            role = m.get("role")
            if role == "tool":
                rep.tool_results += n
                first = text.splitlines()[0][:70] if text else ""
                rep.items.append((f"{m.get('tool_name', 'tool')} result: {first}", n))
            elif role == "assistant":
                rep.replies += n
                for call in m.get("tool_calls") or []:
                    fn = call.get("function") or {}
                    k = estimate_tokens(str(fn.get("arguments", "")))
                    rep.tool_calls += k
                    rep.items.append((f"{fn.get('name')} call", k))
            elif text.startswith(SUMMARY_PREFIX):
                rep.summary += n
            else:
                rep.user += n
                rep.items.append((f"your message: {text.splitlines()[0][:60] if text else ''}", n))
        rep.items = sorted((i for i in rep.items if i[1] >= 50), key=lambda x: -x[1])[:5]
        return rep

    async def compact(self, focus: str = "") -> tuple[int, int] | None:
        """Summarise the conversation now, keeping the system prompt, the first request and the latest
        exchange. Returns (tokens before, tokens after), or None if there's too little to summarise.
        Raises CompactError if the model couldn't summarise; the conversation is then unchanged."""
        head, middle, tail = split_for_summary(self.messages, keep_last=2)
        if not middle:
            return None
        before = message_tokens(self.messages)
        await self.models.ensure_only(self.model, self.config.num_ctx)
        summary = await self._summarise(middle, focus)
        if summary is None:
            raise CompactError(f"{self.model} couldn't summarise the conversation; nothing was changed.")
        self.messages[:] = head + [{"role": "user", "content": f"{SUMMARY_PREFIX}\n{summary}"}] + tail
        return before, message_tokens(self.messages)

    async def model_info(self, name: str | None = None) -> dict:
        name = name or self.model
        if name not in self._model_info:
            info = await self.backend.show(name)
            top = next((v for k, v in (info.get("model_info") or {}).items()
                        if k.endswith(".context_length") and isinstance(v, int)), None)
            self._model_info[name] = {"capabilities": info.get("capabilities") or [],
                                      "family": (info.get("details") or {}).get("family"),
                                      "context_length": top}
        return self._model_info[name]

    # ------------------------------------------------------------ main loop

    def _tool_schemas(self) -> list[dict]:
        risks = {"read"} if self.permissions.mode == "read-only" else None
        return self.registry.schemas(risks)  # type: ignore[arg-type]

    def _options(self) -> dict[str, Any]:
        opts: dict[str, Any] = {"temperature": self.config.temperature, "num_ctx": self.config.num_ctx}
        if self.config.seed is not None:
            opts["seed"] = self.config.seed
        return opts

    def _system_prompt(self, info: dict) -> str:
        return render_system_prompt(root=self.workspace.root, model=self.model, mode=self.mode,
                                    test_command=self.config.test_command, details_family=info["family"])

    async def side_question(self, question: str, notes: list[str] | None = None) -> AsyncIterator[Event]:
        """/btw: answer a question about the conversation without adding to it. Yields Thinking, Content,
        Notice and Error events; history, queued notes and stats are left as they were.

        The request is the conversation as it stands plus one user message, with the same model, tools,
        options and thinking as the next task's request. Ollama then reuses the processed prompt for this
        one, and the next real request (the same history plus the task) still finds its own prefix cached.
        Tool calls in the answer are never run."""
        try:
            info = await self.model_info()
            await self.models.ensure_only(self.model, self.config.num_ctx)
        except OllamaError as e:
            yield Error(e.message)
            return
        except httpx.HTTPError as e:
            yield Error(f"Can't reach Ollama at {self.backend.host}: {e}")
            return
        history = self.messages if self.messages else [{"role": "system", "content": self._system_prompt(info)}]
        ask = "\n\n".join([*self._notes, *(notes or []), load_prompt("btw.md").strip(), question])
        used, budget = self.context_fill()
        if used + round(estimate_tokens(ask) * self.token_ratio) > budget:
            yield Error("The conversation is too full for a side question. /compact frees space.")
            return
        tools = self._tool_schemas() if "tools" in info["capabilities"] else None
        think = self.config.think and "thinking" in info["capabilities"]
        content: list[str] = []
        calls: list[dict] = []
        said = RepeatedLines()
        stream = self.backend.chat_stream(self.model, [*history, {"role": "user", "content": ask}],
                                          self._options(), think, tools)
        async with contextlib.aclosing(stream):
            async for chunk in stream:
                if "error" in chunk:
                    yield Error(str(chunk["error"]))
                    return
                msg = chunk.get("message") or {}
                if msg.get("thinking"):
                    yield Thinking(msg["thinking"])
                if msg.get("content"):
                    content.append(msg["content"])
                    yield Content(msg["content"])
                    if said.feed(msg["content"]):
                        break
                calls.extend(msg.get("tool_calls") or [])
        if calls:                       # only real calls: an answer may quote one from history as text
            names = sorted({str((c.get("function") or {}).get("name")) for c in calls})
            yield Notice(f"It wanted to use {', '.join(names)} to answer; a side question can't. "
                         "Ask it as a task to let it look.")
        elif not "".join(content).strip():
            yield Notice("The model gave no answer.")

    async def run(self, task: str) -> AsyncIterator[Event]:
        steps = 0
        start = dict(self.stats)        # Done carries this task's own numbers; self.stats keeps the totals
        self._pending = []
        self._last_call, self._same_calls = None, 0
        self._no_change_edits = {}
        try:
            try:
                if self.auto:
                    running = {m["name"]: m for m in await self.backend.running_models()}
                    loaded = self.model if self.model in running else next(iter(running), None)
                    loaded_ctx = running[loaded].get("context_length") if loaded else None
                    decision = await self.router.route(task, loaded, self.model, self.config.num_ctx,
                                                       loaded_ctx=loaded_ctx)
                    self.model = decision.model
                    yield Route(decision.model, decision.reason)
                info = await self.model_info()
                await self.models.ensure_only(self.model, self.config.num_ctx)
            except OllamaError as e:
                hint = f" Install it with: ollama pull {self.model}" if e.status == 404 else ""
                yield Error(f"{e.message}.{hint}")
                yield Done("error")
                return
            except httpx.HTTPError as e:
                yield Error(f"Can't reach Ollama at {self.backend.host}: {e}")
                yield Done("error")
                return
            if "tools" not in info["capabilities"]:
                yield Error(f"{self.model} doesn't support tool calling, so it can't act as an agent. "
                            "Choose a model with tool support (for example qwen3.5:9b).")
                yield Done("error")
                return

            system = self._system_prompt(info)
            if self.messages and self.messages[0].get("role") == "system":
                self.messages[0] = {"role": "system", "content": system}
            else:
                self.messages.insert(0, {"role": "system", "content": system})
            if self._notes:
                task = "\n\n".join([*self._notes, task])
                self._notes.clear()
            self.messages.append({"role": "user", "content": task})

            think = self.config.think and "thinking" in info["capabilities"]
            invalid_streak = 0
            nudged_empty = False
            stepdowns = 0

            while True:
                if steps >= self.config.max_steps:
                    yield Notice(f"Stopped after {steps} steps (the step limit). "
                                 "Say 'continue' to keep going, or raise max_steps.")
                    yield Done("step_limit", steps, self._task_stats(start))
                    return
                steps += 1
                self.stats["steps"] += 1

                async for ev in self._fit_context():
                    yield ev

                content: list[str] = []
                calls: list[dict] = []
                error = None
                said, thought = RepeatedLines(), RepeatedLines()
                sent = message_tokens(self.messages) + estimate_tokens(json.dumps(self._tool_schemas()))
                stream = self.backend.chat_stream(self.model, self.messages, self._options(),
                                                  think, self._tool_schemas())
                # aclosing: leaving the loop early must close the HTTP stream, or Ollama keeps generating.
                async with contextlib.aclosing(stream):
                    async for chunk in stream:
                        if "error" in chunk:
                            error = chunk["error"]
                            break
                        msg = chunk.get("message") or {}
                        if msg.get("thinking"):
                            yield Thinking(msg["thinking"])
                            if thought.feed(msg["thinking"]):
                                break
                        if msg.get("content"):
                            content.append(msg["content"])
                            yield Content(msg["content"])
                            if said.feed(msg["content"]):
                                break
                        if msg.get("tool_calls"):
                            calls.extend(msg["tool_calls"])
                        if chunk.get("done"):
                            self.stats["eval_count"] += chunk.get("eval_count") or 0
                            self.stats["eval_seconds"] += (chunk.get("eval_duration") or 0) / 1e9
                            self.stats["prompt_eval_count"] += chunk.get("prompt_eval_count") or 0
                            if chunk.get("prompt_eval_count") and sent:
                                self._token_ratio = min(2.0, max(1.0, chunk["prompt_eval_count"] / sent))
                            self.stats["prompt_eval_seconds"] += (chunk.get("prompt_eval_duration") or 0) / 1e9
                if said.looping or thought.looping:
                    # Seen in the evals: a model talking itself in circles for minutes without acting.
                    self.stats["loops"] += 1
                    invalid_streak += 1
                    if invalid_streak >= MAX_INVALID_STREAK:
                        yield Error(f"{self.model} kept repeating itself instead of acting. "
                                    "Try rephrasing the task, or use a larger model.")
                        yield Done("error", steps, self._task_stats(start))
                        return
                    yield Notice("The model started repeating itself, so that reply was stopped "
                                 "and it was asked to act.")
                    text = "".join(content)
                    self.messages.append({"role": "assistant",
                                          "content": text[:said.cut] if said.looping else text})
                    self.messages.append({"role": "user", "content": (
                        "You started repeating the same lines. Stop deliberating: call a tool now to make "
                        "progress, or give your final answer.")})
                    continue
                if error and _TOOL_PARSE_ERROR.search(str(error)):
                    self.stats["invalid_calls"] += 1
                    invalid_streak += 1
                    if invalid_streak >= MAX_INVALID_STREAK:
                        yield Error(f"{self.model} kept making tool calls that aren't valid JSON. "
                                    "Try rephrasing the task, or use a larger model.")
                        yield Done("error", steps, self._task_stats(start))
                        return
                    yield Notice("The model's tool call wasn't valid JSON; asking it to try again.")
                    self.messages.append({"role": "assistant", "content": "".join(content)})
                    self.messages.append({"role": "user", "content": (
                        f"Your last tool call could not be parsed ({error}). Call the tool again, "
                        "with the arguments as a valid JSON object.")})
                    continue
                if error and context_size.OUT_OF_MEMORY.search(str(error)):
                    old = self.config.num_ctx
                    new = context_size.step_down(old)
                    if new is None or stepdowns >= context_size.MAX_STEP_DOWNS:
                        yield Error(f"{self.model} ran out of GPU memory at {context_size.label(old)} tokens of "
                                    "context. Close other apps, choose a smaller context (/context 8k) or a "
                                    f"smaller model, then say 'continue'. ({str(error)[:200]})")
                        yield Done("error", steps, self._task_stats(start))
                        return
                    # Ollama unloads a model whose runner ran out of memory; reload it smaller and retry the
                    # step (the failed reply isn't kept). The next step's _fit_context trims to the new size.
                    stepdowns += 1
                    self.stats["memory_stepdowns"] += 1
                    self.config = replace(self.config, num_ctx=new)
                    yield Notice(f"{self.model} ran out of GPU memory at {context_size.label(old)} tokens of "
                                 f"context; carrying on at {context_size.label(new)}. /context changes it.")
                    try:
                        await self.models.ensure_only(self.model, new)
                    except (OllamaError, httpx.HTTPError) as e:
                        yield Error(f"Couldn't reload {self.model}: {e}")
                        yield Done("error", steps, self._task_stats(start))
                        return
                    continue
                if error:
                    yield Error(str(error))
                    yield Done("error", steps, self._task_stats(start))
                    return

                text = "".join(content)
                if not calls:
                    calls = parse_text_tool_calls(text, self.registry)
                    self.stats["text_calls"] += len(calls)
                assistant: dict[str, Any] = {"role": "assistant", "content": text}
                if calls:
                    assistant["tool_calls"] = [{"function": {"name": (c.get("function") or {}).get("name"),
                                                             "arguments": (c.get("function") or {}).get("arguments")}}
                                               for c in calls]
                self.messages.append(assistant)

                if not calls and not text.strip() and not nudged_empty:
                    # Seen with thinking on (E11): the plan was all in the thinking, then the reply was
                    # empty, which ended the task as done after 2 steps. Ask once; a second empty reply ends it.
                    nudged_empty = True
                    yield Notice("The model's reply was empty; asked it to carry on.")
                    self.messages.append({"role": "user", "content": (
                        "Your reply had no tool call and no answer. Carry on with the task: call a tool, "
                        "or give your final answer.")})
                    continue
                if not calls:
                    yield Done("complete", steps, self._task_stats(start))
                    return

                self._pending = [str((c.get("function") or {}).get("name")) for c in calls]
                all_invalid = True
                for call in calls:
                    async for ev in self._handle_call(call):
                        yield ev
                    all_invalid = all_invalid and not self._last_call_valid
                    if self._same_calls == REPEAT_NUDGE:
                        yield Notice(f"The model made the same call {REPEAT_NUDGE} times in a row and got the "
                                     "same result; asked it to try something else.")
                if self._same_calls >= REPEAT_STOP:
                    yield Error(f"{self.model} kept making the same call and getting the same result, so the "
                                "run was stopped. Changes it already made are kept.")
                    yield Done("error", steps, self._task_stats(start))
                    return
                invalid_streak = invalid_streak + 1 if all_invalid else 0
                if invalid_streak >= MAX_INVALID_STREAK:
                    yield Error(f"{self.model} kept making invalid tool calls. Try rephrasing the task, "
                                "or use a larger model.")
                    yield Done("error", steps, self._task_stats(start))
                    return
        finally:
            # A stop in the middle of tool calls: answer the calls that never ran,
            # so the conversation stays well-formed for the next turn.
            for name in self._pending:
                self.messages.append({"role": "tool", "tool_name": name, "content": "Stopped by the user."})
            self._pending = []
            self.checkpoints.end_turn()

    # ------------------------------------------------------------ one tool call

    async def _handle_call(self, call: dict) -> AsyncIterator[Event]:
        fn = call.get("function") or {}
        name = str(fn.get("name") or "")
        args = fn.get("arguments")
        if isinstance(args, str):
            try:
                args = json.loads(args) if args.strip() else {}
            except ValueError:
                args = None
        self._call_seq += 1
        call_id = f"call_{self._call_seq}"
        self._last_call_valid = True

        def result(ok: bool, text: str) -> ToolResult:
            # Seen in the evals: a model re-running the same command for minutes, unchanged output and all.
            this = (name, json.dumps(args, sort_keys=True, default=str), text)
            self._same_calls = self._same_calls + 1 if this == self._last_call else 1
            self._last_call = this
            if not ok and name == "edit_file" and text.startswith("old_text and new_text are identical"):
                # The same-call guard misses these when other calls come in between.
                path = str(args.get("path")) if isinstance(args, dict) else "?"
                n = self._no_change_edits[path] = self._no_change_edits.get(path, 0) + 1
                if n >= 2:
                    text += (f"\n\n[That is {n} edits to {path} that changed nothing. Stop editing it until "
                             "you have found the real problem: run the tests, or read the file again.]")
            if self._same_calls >= REPEAT_NUDGE:
                self.stats["repeats"] += 1
                # Often the task is already done and the model is only re-checking: offer the exit first,
                # so a finished model isn't pushed into changing working code.
                text += (f"\n\n[You have made this exact call {self._same_calls} times in a row and got the same "
                         "result each time. If the task is done, give your final answer now. Otherwise, try "
                         "something different: repeating this call won't change the result.]")
            self.messages.append({"role": "tool", "tool_name": name, "content": text})
            if self._pending:
                self._pending.pop(0)
            return ToolResult(call_id, name, ok, text)

        tool = self.registry.get(name)
        if tool is None:
            self._last_call_valid = False
            self.stats["invalid_calls"] += 1
            yield ToolCall(call_id, name, args if isinstance(args, dict) else {})
            yield result(False, f"Unknown tool '{name}'. Available tools: {', '.join(self.registry.names())}.")
            return
        problem = tool.validate(args)
        if problem:
            self._last_call_valid = False
            self.stats["invalid_calls"] += 1
            yield ToolCall(call_id, name, args if isinstance(args, dict) else {})
            yield result(False, problem)
            return
        assert isinstance(args, dict)
        yield ToolCall(call_id, name, args)
        if any(mark in str(args.get(k) or "") for k in EDIT_ARGS.get(name, ()) for mark in TRIM_MARKERS):
            # A note from the trimmed history, copied as if it were the file's text: never write it.
            yield result(False, "That text contains a placeholder from your trimmed history ('[… removed …]'), "
                                "not real file content. Read the file and use its actual text.")
            return

        ctx = ToolContext(self.workspace, self.config.command_timeout)
        verdict = self.permissions.check(name, tool.risk)
        if verdict == "deny":
            yield result(False, f"{name} isn't allowed in {self.mode} mode. Use the read tools, "
                                "then answer or describe the change you would make.")
            return

        if tool.risk != "read":
            try:
                preview = await tool.preview(args, ctx) if tool.preview else ""
            except (ToolFailure, SandboxError, OSError) as e:
                yield result(False, str(e))           # e.g. old_text not found: no need to ask the user
                return
            scope = tool.always_for(args) if tool.always_for else ""      # the preview has checked the args
            key = f"{name} {scope}" if scope else name
            if verdict == "ask" and self.permissions.check(key, tool.risk) == "ask":
                if self.approver is None:
                    yield result(False, "No one is available to approve this action, so it was not run.")
                    return
                # Announce the request first so the interface can show the diff, then wait.
                req = ApprovalRequest(call_id, tool.name, args, tool.summary(args), preview, scope)
                yield req
                decision = await self.approver(req)
                if not decision.allow:
                    note = f" Their feedback: {decision.feedback}" if decision.feedback else ""
                    yield result(False, f"The user declined this {name} call.{note} "
                                        "Adjust your approach or ask what they'd like.")
                    return
                if decision.always:
                    self.permissions.allow_always(key)
            async for ev in self._checkpoint(tool, args):
                yield ev

        out = await run_tool(tool, args, ctx)
        yield result(out.ok, out.text)

    async def _checkpoint(self, tool: Tool, args: dict) -> AsyncIterator[Event]:
        try:
            await asyncio.to_thread(self.checkpoints.begin)
            if tool.risk == "write" and "path" in args:
                rel = self.workspace.rel(self.workspace.resolve(args["path"], for_write=True))
                await asyncio.to_thread(self.checkpoints.record, rel)
        except (CheckpointError, SandboxError, OSError) as e:
            yield Notice(f"Couldn't save an undo checkpoint ({e}); /undo won't cover this change.")

    def _task_stats(self, start: dict[str, Any]) -> dict[str, Any]:
        """self.stats since `start`: one task's numbers. self.stats adds up over the session (the evals
        read it), and /stats and the web's done line showed those totals as the last task's."""
        return {k: (round(v - start.get(k, 0), 3) if isinstance(v, float) else v - start.get(k, 0))
                for k, v in self.stats.items()}

    # ------------------------------------------------------------ context window

    @property
    def token_ratio(self) -> float:
        """Real tokens (Ollama's count) per estimated token, learned from the last reply."""
        return self._token_ratio

    def context_fill(self) -> tuple[int, int]:
        """(tokens the conversation takes, budget) as the trimmer sees them: the estimate scaled by what
        Ollama really counted last time. Past the budget, the next step trims. The web meter shows this."""
        ratio = self._token_ratio
        tools_tokens = estimate_tokens(json.dumps(self._tool_schemas()))
        budget = budget_for(self.config.num_ctx, round(tools_tokens * ratio))
        return round(message_tokens(self.messages) * ratio), budget

    async def _fit_context(self) -> AsyncIterator[Event]:
        # The estimate runs low on code: scale it by what Ollama really counted last time.
        ratio = self._token_ratio
        used, budget = self.context_fill()
        if used <= budget:
            return
        n = trim_tool_outputs(self.messages, round(budget * TRIM_TARGET), ratio)
        if message_tokens(self.messages) * ratio <= budget:
            yield Notice(f"Trimmed {n} old tool outputs to stay within the {self.config.num_ctx}-token context.")
            return
        head, middle, tail = split_for_summary(self.messages)
        if not middle:
            yield Notice("The conversation is close to the context limit. Use /clear to start fresh.")
            return
        yield Notice("Summarising earlier steps to stay within the context window…")
        summary = await self._summarise(middle) or "(summary unavailable)"
        self.messages[:] = head + [{"role": "user", "content": f"{SUMMARY_PREFIX}\n{summary}"}] + tail

    async def _summarise(self, messages: list[dict], focus: str = "") -> str | None:
        """A summary of `messages` by the current model, or None if it failed."""
        request = render_for_summary(messages)
        if focus:
            request += f"\n\nThe user asked the summary to keep in particular: {focus}"
        prompt = [{"role": "system", "content": load_prompt("compact.md")},
                  {"role": "user", "content": request}]
        parts: list[str] = []
        async with contextlib.aclosing(self.backend.chat_stream(self.model, prompt, self._options(), False)) as s:
            async for chunk in s:
                if "error" in chunk:
                    return None
                parts.append((chunk.get("message") or {}).get("content") or "")
        return "".join(parts).strip() or None


# ---------------------------------------------------------------- looping replies

class RepeatedLines:
    """Spots a streamed reply that has started looping: the same line, over and over.

    A line of at least MIN_LEN characters (ignoring spacing) that appears LIMIT
    times means the reply is going round in circles. Lines inside code fences
    don't count, so an answer that quotes code can't trip it. Across the eval
    transcripts this fired on both looping replies and on none of the 400 others.
    """
    MIN_LEN = 20
    LIMIT = 3

    def __init__(self) -> None:
        self.looping = False
        self.cut = 0                  # where the loop starts: the second copy of the repeated line
        self._tail = ""               # an unfinished line
        self._offset = 0              # characters of finished lines so far
        self._fenced = False
        self._seen: dict[str, list[int]] = {}

    def feed(self, text: str) -> bool:
        """Add streamed text. Returns True once the reply is looping."""
        *lines, self._tail = (self._tail + text).split("\n")
        for line in lines:
            start, self._offset = self._offset, self._offset + len(line) + 1
            key = " ".join(line.split())
            if key.startswith("```"):
                self._fenced = not self._fenced
                continue
            if self._fenced or len(key) < self.MIN_LEN:
                continue
            starts = self._seen.setdefault(key, [])
            starts.append(start)
            if len(starts) >= self.LIMIT:
                self.looping, self.cut = True, starts[1]
                return True
        return False


# ---------------------------------------------------------------- text fallback

_TOOL_TAG = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.DOTALL)
_JSON_BLOCK = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)


def parse_text_tool_calls(text: str, registry: ToolRegistry) -> list[dict]:
    """Recover tool calls a model wrote as text instead of using native tool calling.

    Only accepts calls to known tools, written as <tool_call>{...}</tool_call>
    or as a fenced JSON block with "name" and "arguments" (or "parameters").
    """
    if not text or ("{" not in text):
        return []
    candidates = _TOOL_TAG.findall(text) or _JSON_BLOCK.findall(text)
    if not candidates and text.strip().startswith("{") and text.strip().endswith("}"):
        candidates = [text.strip()]
    calls = []
    for raw in candidates:
        try:
            obj = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        name = obj.get("name")
        args = obj.get("arguments", obj.get("parameters", {}))
        if isinstance(name, str) and registry.get(name) is not None:
            calls.append({"function": {"name": name, "arguments": args}})
    return calls
