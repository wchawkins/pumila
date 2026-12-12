"""Automatic model choice, designed around the cost of swapping models.

On a small machine only one model fits in memory, and switching costs about
5 s plus the warm context. So the router:
  * runs once per task, never between agent steps;
  * uses cheap rules first (explicit @model, attached images, keywords);
  * asks a classifier only when the rules are unsure. The classifier is the
    model that's already loaded, constrained by a JSON schema, so it needs
    no extra memory and no swap;
  * keeps the loaded model unless another one's score is higher by more
    than `switch_margin`.
Every decision carries a human-readable reason, shown in the UI.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from .llm.ollama import OllamaBackend, OllamaError
from .prompts import load as load_prompt

CATEGORIES = ("code_edit", "debug", "explain", "plan", "quick")

KEYWORDS: dict[str, re.Pattern] = {
    "debug": re.compile(r"\b(error|traceback|exception|fail(s|ing|ed)?|bug|crash(es|ing)?|broken|"
                        r"doesn'?t work|not working|stack ?trace|segfault)\b", re.I),
    "code_edit": re.compile(r"\b(add|implement|refactor|rename|change|update|create|write|remove|delete|"
                            r"replace|move|extract|convert|migrate|support)\b", re.I),
    "explain": re.compile(r"\b(explain|what does|how does|why does|where is|where are|walk me through|"
                          r"understand|overview|summari[sz]e)\b", re.I),
    "plan": re.compile(r"\b(plan|design|architect(ure)?|approach|propose|strategy|trade-?offs?|roadmap)\b", re.I),
}
CODE_HINTS = re.compile(r"[`/\\_]|--|\w\.\w|\b(file|function|command|test|repo|code|class|method|module|"
                        r"flag|script|output|prints?|returns?)\b", re.I)
MENTION = re.compile(r"@([\w.\-]+:[\w.\-]+|[\w.\-]+)")
DEFAULT_ROLES: dict[str, list[str]] = {c: ["qwen3.5:9b", "gemma4:12b-it-qat"] for c in CATEGORIES}


@dataclass
class RouteDecision:
    model: str
    category: str
    reason: str


def rule_category(task: str) -> tuple[str | None, str]:
    """Return (category or None if unsure, explanation)."""
    words = len(task.split())
    hits = {cat: len(rx.findall(task)) for cat, rx in KEYWORDS.items()}
    hits = {k: v for k, v in hits.items() if v}
    if not hits:
        if words <= 12 and task.rstrip().endswith("?") and not CODE_HINTS.search(task):
            return "quick", "short general question"
        return None, "no clear keywords"
    ranked = sorted(hits.items(), key=lambda kv: -kv[1])
    if len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
        return None, f"mixed signals ({', '.join(k for k, _ in ranked)})"
    return ranked[0][0], f"keywords suggest {ranked[0][0].replace('_', ' ')}"


class Router:
    def __init__(self, backend: OllamaBackend, roles: dict[str, list[str]] | None = None,
                 switch_margin: float = 0.2, classifier_model: str | None = None):
        self.backend = backend
        self.roles = {**DEFAULT_ROLES, **(roles or {})}
        self.switch_margin = switch_margin
        self.classifier_model = classifier_model

    async def _candidates(self) -> dict[str, list[str]]:
        """Installed models that can call tools, with their capabilities."""
        out = {}
        for m in await self.backend.list_models():
            try:
                caps = (await self.backend.show(m["name"])).get("capabilities") or []
            except OllamaError:
                continue
            if "tools" in caps:
                out[m["name"]] = caps
        return out

    async def _classify(self, task: str, model: str, num_ctx: int) -> str | None:
        schema = {"type": "object", "properties": {"category": {"type": "string", "enum": list(CATEGORIES)}},
                  "required": ["category"]}
        messages = [{"role": "system", "content": load_prompt("router.md")}, {"role": "user", "content": task[:2000]}]
        # Same num_ctx as the agent's requests, or Ollama reloads the model (twice).
        options = {"temperature": 0, "num_predict": 30, "num_ctx": num_ctx}
        parts = []
        async for chunk in self.backend.chat_stream(model, messages, options, False, format=schema):
            if "error" in chunk:
                return None
            parts.append((chunk.get("message") or {}).get("content") or "")
        try:
            cat = json.loads("".join(parts)).get("category")
        except (ValueError, AttributeError):
            return None
        return cat if cat in CATEGORIES else None

    def _score(self, category: str, model: str) -> float:
        ranked = self.roles.get(category, [])
        return 1.0 - 0.15 * ranked.index(model) if model in ranked else 0.3

    def _pick(self, category: str, candidates: dict, loaded: str | None, fallback: str) -> str:
        return max(candidates, key=lambda n: (self._score(category, n), n == loaded, n == fallback))

    async def route(self, task: str, loaded: str | None, fallback: str, num_ctx: int,
                    has_images: bool = False, loaded_ctx: int | None = None) -> RouteDecision:
        """`loaded`/`loaded_ctx`: the model in memory and the context size it was loaded with (from /api/ps)."""
        candidates = await self._candidates()
        if not candidates:
            return RouteDecision(fallback, "unknown", "no installed model supports tools; using the configured model")

        for m in MENTION.finditer(task):
            name = m.group(1)
            matches = [n for n in candidates if n == name or (":" not in name and n.split(":")[0] == name)]
            if len(matches) == 1:
                return RouteDecision(matches[0], "explicit", f"you asked for @{name}")

        if has_images:
            vision = [n for n, caps in candidates.items() if "vision" in caps]
            if loaded in vision:
                return RouteDecision(loaded, "vision", "task has images; the loaded model handles images")
            if vision:
                return RouteDecision(vision[0], "vision", "task has images; switching to a model that handles them")

        category, why = rule_category(task)
        if category is None:
            winners = {self._pick(c, candidates, loaded, fallback) for c in CATEGORIES}
            # Classify only with a model that's already loaded at the agent's num_ctx (anything else reloads it),
            # or with the optional tiny router.model at a small context, so it squeezes in beside the main model.
            usable = loaded in candidates and loaded_ctx in (None, num_ctx)
            clf = self.classifier_model or (loaded if usable else None)
            if len(winners) == 1:
                category, why = "code_edit", "the same model ranks best for every kind of task"
            elif clf is None:
                blocker = "classifying would mean reloading a model" if loaded else "no model is loaded to classify it"
                category, why = "code_edit", f"unsure, and {blocker}; assuming a code edit"
            else:
                category = await self._classify(task, clf, num_ctx if clf == loaded else 2048)
                why = (f"{clf} classified it as {category.replace('_', ' ')}" if category
                       else "unsure; assuming a code edit")
                category = category or "code_edit"

        best = self._pick(category, candidates, loaded, fallback)
        if loaded in candidates and self._score(category, best) - self._score(category, loaded) <= self.switch_margin:
            extra = "" if best == loaded else f" ({best} ranks slightly higher, not worth a ~5 s swap)"
            return RouteDecision(loaded, category, f"{why}; keeping the loaded model{extra}")
        return RouteDecision(best, category, f"{why}; {best} ranks best for this")
