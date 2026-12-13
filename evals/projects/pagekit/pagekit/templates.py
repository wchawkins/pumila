"""A small template language for the site's HTML templates.

    {{ page.title }}                 a value, HTML-escaped
    {{ page.content | safe }}        a value that is already HTML
    {{ page.date | date }}           filters, which may take arguments: {{ x | default("none") }}
    {% if page.tags %} … {% elif x %} … {% else %} … {% endif %}
    {% for post in posts %} … {{ loop.index }} … {% endfor %}
    {% include "header.html" %}

Names are looked up in the context, then as dict keys or attributes along a dotted path.
A missing name is an error (TemplateError, with the template and line), except in an `if`
condition, where it counts as false, and before a `default` filter.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .errors import TemplateError
from .html import escape

_TOKEN = re.compile(r"({{.*?}}|{%.*?%})", re.S)
_STRING = re.compile(r'^"([^"]*)"$|^\'([^\']*)\'$')
_FILTER = re.compile(r"^(\w+)(?:\((.*)\))?$", re.S)


class _Undefined:
    def __init__(self, name: str):
        self.name = name

    def __bool__(self) -> bool:
        return False


class Markup(str):
    """Text that is already HTML and mustn't be escaped again."""


@dataclass
class _Node:
    kind: str                       # text, var, if, for, include
    line: int
    text: str = ""
    expr: str = ""
    filters: list[tuple[str, list[str]]] = field(default_factory=list)
    branches: list[tuple[str, list[_Node]]] = field(default_factory=list)   # if: (condition, body), else: ("", body)
    var: str = ""
    body: list[_Node] = field(default_factory=list)


class Template:
    def __init__(self, source: str, name: str, env: Environment):
        self.name, self.env = name, env
        self.nodes = self._parse(source)

    def _error(self, line: int, message: str) -> TemplateError:
        return TemplateError(f"{self.name}, line {line}: {message}")

    def _parse(self, source: str) -> list[_Node]:
        root: list[_Node] = []
        stack: list[tuple[_Node | None, list[_Node]]] = [(None, root)]
        line = 1
        for token in _TOKEN.split(source):
            start = line
            line += token.count("\n")
            body = stack[-1][1]
            if token.startswith("{{"):
                expr, *filters = [part.strip() for part in token[2:-2].split("|")]
                body.append(_Node("var", start, expr=expr, filters=[self._filter(f, start) for f in filters]))
            elif token.startswith("{%"):
                words = token[2:-2].strip().split(None, 1)
                tag, rest = (words[0], words[1] if len(words) > 1 else "") if words else ("", "")
                if tag == "if":
                    node = _Node("if", start, branches=[(rest, [])])
                    body.append(node)
                    stack.append((node, node.branches[0][1]))
                elif tag in ("elif", "else"):
                    node = stack[-1][0]
                    if node is None or node.kind != "if":
                        raise self._error(start, f"{{% {tag} %}} outside an if")
                    node.branches.append((rest if tag == "elif" else "", []))
                    stack[-1] = (node, node.branches[-1][1])
                elif tag == "for":
                    m = re.match(r"^(\w+)\s+in\s+(.+)$", rest)
                    if not m:
                        raise self._error(start, "for loops look like {% for x in items %}")
                    node = _Node("for", start, var=m.group(1), expr=m.group(2).strip())
                    body.append(node)
                    stack.append((node, node.body))
                elif tag in ("endif", "endfor"):
                    node = stack[-1][0]
                    if node is None or tag != f"end{node.kind}":
                        raise self._error(start, f"unexpected {{% {tag} %}}")
                    stack.pop()
                elif tag == "include":
                    body.append(_Node("include", start, expr=rest.strip()))
                else:
                    raise self._error(start, f"unknown tag {tag!r}")
            elif token:
                body.append(_Node("text", start, text=token))
        if len(stack) > 1:
            node = stack[-1][0]
            raise self._error(node.line, f"{{% {node.kind} %}} is never closed")
        return root

    def _filter(self, text: str, line: int) -> tuple[str, list[str]]:
        m = _FILTER.match(text)
        if not m:
            raise self._error(line, f"bad filter {text!r}")
        args = [a.strip() for a in (m.group(2) or "").split(",") if a.strip()]
        return m.group(1), args

    def render(self, context: dict) -> str:
        return "".join(self._render(self.nodes, context))

    def _render(self, nodes: list[_Node], ctx: dict) -> list[str]:
        out: list[str] = []
        for node in nodes:
            if node.kind == "text":
                out.append(node.text)
            elif node.kind == "var":
                out.append(self._output(node, ctx))
            elif node.kind == "if":
                for condition, body in node.branches:
                    if not condition or self._value(condition, ctx, node.line, strict=False):
                        out.extend(self._render(body, ctx))
                        break
            elif node.kind == "for":
                items = list(self._value(node.expr, ctx, node.line) or [])
                for n, item in enumerate(items):
                    loop = {"index": n + 1, "first": n == 0, "last": n == len(items) - 1, "length": len(items)}
                    out.extend(self._render(node.body, {**ctx, node.var: item, "loop": loop}))
            elif node.kind == "include":
                name = self._value(node.expr, ctx, node.line)
                out.append(self.env.get(str(name)).render(ctx))
        return out

    def _output(self, node: _Node, ctx: dict) -> str:
        names = [name for name, _ in node.filters]
        value = self._value(node.expr, ctx, node.line, strict="default" not in names)
        for name, args in node.filters:
            fn = self.env.filters.get(name)
            if fn is None:
                raise self._error(node.line, f"unknown filter {name!r}")
            try:
                value = fn(value, *[self._value(a, ctx, node.line) for a in args])
            except TemplateError:
                raise
            except Exception as e:  # noqa: BLE001 - a filter's error is reported against the template line
                raise self._error(node.line, f"filter {name!r} failed: {e}") from None
        if isinstance(value, _Undefined) or value is None:
            return ""
        return value if isinstance(value, Markup) else escape(str(value))

    def _value(self, expr: str, ctx: dict, line: int, strict: bool = True):
        expr = expr.strip()
        if expr.startswith("not "):
            return not self._value(expr[4:], ctx, line, strict=False)
        if m := _STRING.match(expr):
            return m.group(1) if m.group(1) is not None else m.group(2)
        if re.fullmatch(r"-?\d+", expr):
            return int(expr)
        if expr in ("true", "false", "none"):
            return {"true": True, "false": False, "none": None}[expr]
        for op in (" == ", " != "):
            if op in expr:
                left, right = expr.split(op, 1)
                same = self._value(left, ctx, line, strict) == self._value(right, ctx, line, strict)
                return same if op == " == " else not same
        parts = expr.split(".")
        if parts[0] not in ctx:
            if strict:
                raise self._error(line, f"{parts[0]!r} is undefined")
            return _Undefined(expr)
        value = ctx[parts[0]]
        for part in parts[1:]:
            if isinstance(value, dict) and part in value:
                value = value[part]
            elif not isinstance(value, dict) and hasattr(value, part):
                value = getattr(value, part)
            else:
                if strict:
                    raise self._error(line, f"{expr!r} is undefined ({part!r} is missing)")
                return _Undefined(expr)
        return value


class Environment:
    """Loads templates from a folder, parses each once, and holds the filters."""

    def __init__(self, folder: Path, filters: dict[str, Callable] | None = None):
        self.folder = Path(folder)
        self.filters: dict[str, Callable] = {**BASE_FILTERS, **(filters or {})}
        self._cache: dict[str, Template] = {}

    def get(self, name: str) -> Template:
        if name not in self._cache:
            path = self.folder / name
            if not path.is_file():
                raise TemplateError(f"no template {name!r} in {self.folder}")
            self._cache[name] = Template(path.read_text(encoding="utf-8"), name, self)
        return self._cache[name]

    def render(self, name: str, **context) -> str:
        return self.get(name).render(context)

    def from_string(self, source: str, name: str = "<string>") -> Template:
        return Template(source, name, self)


def _default(value, fallback=""):
    return fallback if isinstance(value, _Undefined) or value in (None, "") else value


BASE_FILTERS: dict[str, Callable] = {
    "safe": lambda v: Markup(v),
    "escape": lambda v: escape(str(v)),
    "upper": lambda v: str(v).upper(),
    "lower": lambda v: str(v).lower(),
    "default": _default,
    "join": lambda v, sep=", ": sep.join(str(x) for x in v),
    "length": lambda v: len(v),
    "first": lambda v: v[0] if v else None,
}
