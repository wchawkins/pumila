"""The optional `browser` tool: open a page of the user's app in headless Chrome and use it.

Off unless the user's own config sets `browser = true` and Playwright is installed (the `browser` extra).
The model reads the page as text (Playwright's accessibility snapshot, where every element has a ref such
as e5) and names elements by ref.

Only this computer is reachable. `local_url` checks the address the model gives; redirects, links and the
page's own requests are stopped by the browser itself: everything but loopback goes to a proxy that doesn't
exist. (Playwright's request interception isn't enough: it doesn't see redirects.)

The page stays open between calls. The session lives on the Workspace and ends with its background jobs
(`Workspace.stop_all_jobs`). If pumila dies instead, Playwright's driver sees its pipe close and ends Chrome.
"""
from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import re
import sys
import time
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from .base import Tool, ToolContext, ToolOutput
from .builtin import ToolFailure
from .sandbox import Workspace

SNAPSHOT_MAX_CHARS = 6000     # like run_command's output
LINE_MAX_CHARS = 400
MAX_PROBLEMS = 5              # console errors, failed requests… listed per call
OPEN_SECONDS = 15.0
ACT_SECONDS = 5.0             # for an element to become clickable
SETTLE_SECONDS = 2.5          # the most to wait for a page to react; pages that poll never go quiet
CALL_SECONDS = 45.0           # the most a whole call takes: a page stuck in a loop answers nothing

_LOCAL_ONLY = (
    "--proxy-server=http://127.0.0.1:1",
    # <-loopback> drops Chrome's built-in exceptions, which include link-local addresses (169.254.x.x).
    "--proxy-bypass-list=<-loopback>;localhost;*.localhost;127.0.0.1;[::1]",
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
)
_BLOCKED = "ERR_PROXY_CONNECTION_FAILED"
_REF = re.compile(r"\[?(?:ref=)?((?:f\d+)?e\d+)\]?")


def available() -> bool:
    return importlib.util.find_spec("playwright") is not None


def is_local(host: str | None) -> bool:
    host = (host or "").lower().rstrip(".")
    return host in ("localhost", "127.0.0.1", "::1") or host.endswith(".localhost")


def local_url(url: str) -> str:
    """The address to open, or ToolFailure if it isn't a web address on this computer."""
    url = url.strip()
    if "://" not in url:
        url = f"http://{url}"                      # localhost:5000
    refused = ToolFailure(f"Not opened: {url[:200]} isn't an http address on this computer. The browser only "
                          "opens local servers, such as http://localhost:8000. To see a file, serve its folder "
                          "with run_command and background: true (python3 -m http.server 8765 --bind 127.0.0.1). "
                          "For a public website, use read_web if you have it.")
    # Chrome reads a backslash as a slash, so what follows it isn't the host Python sees.
    if "\\" in url or any(c.isspace() or ord(c) < 32 for c in url):
        raise refused
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
    except ValueError:
        raise refused from None
    if host == "0.0.0.0":  # noqa: S104 - what servers print when they listen everywhere
        host = "127.0.0.1"
        parts = parts._replace(netloc=host + (f":{port}" if port else ""))
    if parts.scheme not in ("http", "https") or "@" in parts.netloc or not is_local(host):
        raise refused
    return urlunsplit(parts)


def _clip(text: str, n: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1] + "…"


def cut_snapshot(text: str, max_chars: int = SNAPSHOT_MAX_CHARS) -> str:
    """The snapshot's first whole lines that fit."""
    lines = [ln if len(ln) <= LINE_MAX_CHARS else ln[:LINE_MAX_CHARS] + "…" for ln in text.splitlines()]
    size = 0
    for n, line in enumerate(lines):
        size += len(line) + 1
        if size > max_chars:
            return "\n".join(lines[:n]) + (f"\n[{len(lines) - n} more lines; to see one part of the page, use "
                                           "action read with that part's ref]")
    return "\n".join(lines)


def _reason(e: Exception) -> str:
    """Playwright's error in a line: its first, plus what its log says kept the element from being used."""
    lines = [ln.strip(" -") for ln in str(e).splitlines() if ln.strip()]
    first = re.sub(r"^\w+\.\w+: ", "", lines[0]) if lines else type(e).__name__
    why = next((ln for ln in reversed(lines[1:]) if re.search(r"intercepts pointer events|element is not", ln)), "")
    return _clip(f"{first} {why}", 400)


class BrowserSession:
    """One headless browser with one current page, for one workspace."""

    def __init__(self, ws: Workspace):
        self.ws = ws
        self.page: Any = None
        self.snapshot = ""                         # the last one, to name elements in approvals
        self._pw: Any = None
        self._browser: Any = None
        self._context: Any = None
        self._launching: asyncio.Task | None = None
        self._inflight: set[Any] = set()
        self._active = 0.0                         # when a request last started or ended
        self._forget()

    def _forget(self) -> None:
        """Start new lists of what happened: once the model has been told, or for another page. Not at the start
        of each call, which would lose what went wrong since the last one (a slow request, a hot reload)."""
        self.errors: list[str] = []
        self.failed: list[str] = []
        self.blocked: list[str] = []
        self.happened: list[str] = []

    # ---- lifecycle ----

    async def ensure(self) -> None:
        """Start the browser unless it's running. Its own task, so stopping the agent in the middle can't
        lose track of a browser that is about to appear."""
        if self._browser is not None and not self._browser.is_connected():
            await self.close()                     # it crashed, or something ended it
        if self._launching is None:
            self._launching = asyncio.create_task(self._launch())
        try:
            await asyncio.shield(self._launching)
        except Exception:
            await self.close()
            raise

    async def _launch(self) -> None:
        from playwright.async_api import Error, async_playwright

        self._pw = await async_playwright().start()
        for channel in (None, "chrome", "msedge"):     # Playwright's own Chromium if it was installed
            try:
                self._browser = await self._pw.chromium.launch(
                    channel=channel, args=list(_LOCAL_ONLY), env=self.ws.command_env(),
                    chromium_sandbox=sys.platform != "linux",      # needs setup in many Linux containers
                    # Ctrl+C stops the task, not the browser.
                    handle_sigint=False, handle_sigterm=False, handle_sighup=False)
                break
            except Error:
                continue
        else:
            raise ToolFailure("No browser could be started. Don't try to install one: tell the user that the "
                              "browser tool needs Google Chrome, or Playwright's Chromium "
                              "(playwright install chromium).")
        ctx = self._context = await self._browser.new_context(accept_downloads=False, service_workers="block")
        ctx.on("request", self._on_request)
        ctx.on("requestfinished", self._on_done)
        ctx.on("requestfailed", self._on_failed)
        ctx.on("response", self._on_response)
        ctx.on("console", self._on_console)
        ctx.on("weberror", lambda e: self._note(self.errors, f"Uncaught {e.error}"))
        ctx.on("dialog", self._on_dialog)
        ctx.on("page", self._on_page)

    async def close(self) -> None:
        launching, self._launching = self._launching, None
        if launching is not None:
            await asyncio.wait({launching}, timeout=10)
            if not launching.done():
                launching.cancel()
            elif not launching.cancelled():
                launching.exception()              # seen; its caller was told, or was stopped
        browser, pw = self._browser, self._pw
        self._browser = self._pw = self._context = self.page = None
        self.snapshot = ""
        self._inflight.clear()
        # Exception: whatever a browser that has already gone answers, there's nothing left to do about it.
        for end in ([browser.close] if browser else []) + ([pw.stop] if pw else []):
            with contextlib.suppress(Exception):
                await asyncio.wait_for(end(), 5)

    # ---- what the page does ----

    @staticmethod
    def _note(notes: list[str], text: str) -> None:
        text = _clip(text, 300)
        if text not in notes:
            notes.append(text)

    def _on_request(self, req: Any) -> None:
        if req.resource_type not in ("eventsource", "websocket"):      # open for as long as the page is
            self._inflight.add(req)
        self._active = time.monotonic()

    def _on_done(self, req: Any) -> None:
        self._inflight.discard(req)
        self._active = time.monotonic()

    def _on_failed(self, req: Any) -> None:
        self._on_done(req)
        why = req.failure or ""
        if not is_local(urlsplit(req.url).hostname) and _BLOCKED in why:
            self._note(self.blocked, req.url)
        elif "ERR_ABORTED" not in why:             # the page itself moved on
            self._note(self.failed, f"{req.method} {req.url}: {why}")

    def _on_response(self, resp: Any) -> None:
        if resp.status >= 400 and not resp.url.endswith("/favicon.ico"):
            self._note(self.failed, f"{resp.request.method} {resp.url}: HTTP {resp.status}")

    def _on_console(self, msg: Any) -> None:
        # "Failed to load resource" repeats what the request lists say.
        if msg.type == "error" and _BLOCKED not in msg.text and not msg.text.startswith("Failed to load resource"):
            self._note(self.errors, msg.text)

    async def _on_dialog(self, dialog: Any) -> None:
        with contextlib.suppress(Exception):       # the page may be gone by now
            if dialog.type == "beforeunload":
                await dialog.accept()
                return
            answer = "closed" if dialog.type == "alert" else "answered with Cancel"
            self._note(self.happened, f'The page showed a dialog ({dialog.type}: "{dialog.message}"); it was {answer}.')
            await dialog.dismiss()

    async def _on_page(self, page: Any) -> None:
        if self.page is None or page is self.page:     # ours, from _new_page
            return
        self._note(self.happened, "It opened a new tab, which is now the page shown here.")
        self.page = page
        with contextlib.suppress(Exception):       # it may have closed again
            await self._no_cache(page)

    # ---- actions ----

    async def _new_page(self) -> None:
        old, self.page = self.page, None
        page = self.page = await self._context.new_page()
        await self._no_cache(page)
        if old is not None and not old.is_closed():
            await old.close()

    async def _no_cache(self, page: Any) -> None:
        """Without this, Chrome can show the old version of a script the agent has just changed."""
        cdp = await self._context.new_cdp_session(page)
        await cdp.send("Network.enable")           # the next setting does nothing without it
        await cdp.send("Network.setCacheDisabled", {"cacheDisabled": True})

    async def _settle(self) -> None:
        """Wait until the page has reacted: no request running or just ended."""
        start = time.monotonic()
        await asyncio.sleep(0.2)
        while time.monotonic() - start < SETTLE_SECONDS:
            if not self._inflight and time.monotonic() - self._active > 0.15:
                return
            await asyncio.sleep(0.05)

    async def _snap(self) -> str:
        self.snapshot = await self.page.aria_snapshot(mode="ai", timeout=ACT_SECONDS * 1000)
        return self.snapshot

    async def _element(self, ref: str) -> Any:
        m = _REF.fullmatch(ref.strip())
        if not m:
            raise ToolFailure(f"'{_clip(ref, 60)}' isn't a ref. Use the one shown next to the element, such as e5.")
        found = self.page.locator(f"aria-ref={m.group(1)}")
        if await found.count() == 0:
            now = cut_snapshot(await self._snap())
            raise ToolFailure(f"{m.group(1)} isn't on the page any more.\nThe page now:\n{now}")
        return found

    async def go_to(self, url: str) -> ToolOutput:
        from playwright.async_api import Error
        from playwright.async_api import TimeoutError as Late

        if self.page is None or self.page.is_closed():
            await self._new_page()
        self._inflight.clear()
        self._forget()
        status = None
        try:
            resp = await self.page.goto(url, wait_until="domcontentloaded", timeout=OPEN_SECONDS * 1000)
            status = resp.status if resp else None
        except Late:
            self._note(self.happened, f"The page was still loading after {OPEN_SECONDS:.0f} s.")
        except Error as e:
            # Chrome shows its own error page a moment later, which would interrupt the next address.
            await self._new_page()
            why = _reason(e)
            if "ERR_CONNECTION_REFUSED" in why:
                raise ToolFailure(f"Nothing is answering at {url}. Start the server first with run_command and "
                                  "background: true, then open the address it prints.") from None
            if _BLOCKED in why:
                to = f" ({self.blocked[-1]})" if self.blocked else ""
                raise ToolFailure(f"{url} redirects to an address that isn't on this computer{to}, "
                                  "which the browser can't open.") from None
            raise ToolFailure(f"Couldn't open {url}: {why}") from None
        await self._settle()
        return await self._report(status)

    async def click(self, ref: str) -> ToolOutput:
        await (await self._element(ref)).click(timeout=ACT_SECONDS * 1000)
        await self._settle()
        return await self._report()

    async def type(self, ref: str, text: str) -> ToolOutput:
        found = await self._element(ref)
        tag = await found.evaluate("e => e.tagName", timeout=ACT_SECONDS * 1000)
        if tag == "SELECT":
            options = await found.evaluate("e => [...e.options].map(o => o.label)")
            wanted = next((o for o in options if o.strip().lower() == text.strip().lower()), None)
            if wanted is None:
                raise ToolFailure(f"That list has no option '{_clip(text, 60)}'. It has: "
                                  f"{_clip(', '.join(options), 600)}")
            await found.select_option(label=wanted, timeout=ACT_SECONDS * 1000)
        else:
            enter = tag == "INPUT" and text.endswith("\n")
            await found.fill(text.rstrip("\n") if enter else text, timeout=ACT_SECONDS * 1000)
            if enter:
                await found.press("Enter", timeout=ACT_SECONDS * 1000)
        await self._settle()
        return await self._report()

    async def read(self, ref: str | None) -> ToolOutput:
        if not ref:
            return await self._report()
        part = await (await self._element(ref)).aria_snapshot(mode="ai", timeout=ACT_SECONDS * 1000)
        await self._snap()                         # refs are looked up in the latest snapshot: keep them all
        return await self._report(part=part)

    async def _report(self, status: int | None = None, part: str | None = None) -> ToolOutput:
        """The page for the model. Problems go first, so a long page can't push them out."""
        if self.page.is_closed():
            left = [p for p in self._context.pages if not p.is_closed()]
            if not left:
                return ToolOutput(True, "The page closed itself; no page is open now.")
            self.page = left[-1]
            self.happened = ["That tab closed; this is the one before it."]
        if self.page.url.startswith("chrome-error:"):
            where = (self.blocked or self.failed or ["an address that didn't answer"])[-1]
            why = "isn't on this computer, so the browser can't open it" if self.blocked else "couldn't be loaded"
            await self._new_page()
            self.snapshot = ""
            self._forget()
            return ToolOutput(False, f"That led to a page that {why}: {where}\nOpen a local address to go on.")
        body = part if part is not None else await self._snap()
        out = [f"{_clip(await self.page.title(), 100) or '(no title)'} · {_clip(self.page.url, 300)}"
               + (f" · HTTP {status}" if status else "")]
        out += self.happened[:MAX_PROBLEMS]
        for title, notes in (
                ("Console errors:", self.errors), ("Failed requests:", self.failed),
                ("Not loaded, since pumila's browser reaches only this computer (not a fault in the page):",
                 self.blocked)):
            if notes:
                out += [title, *(f"- {n}" for n in notes[:MAX_PROBLEMS])]
                if len(notes) > MAX_PROBLEMS:
                    out.append(f"- and {len(notes) - MAX_PROBLEMS} more")
        self._forget()
        out += ["", cut_snapshot(body) or "(the page is empty)"]
        return ToolOutput(status is None or status < 400, "\n".join(out))


# ---------------------------------------------------------------- the tool

def _describe(args: dict[str, Any], snapshot: str = "") -> str:
    """The action in a line; an element by what it is, when the last snapshot has it."""
    action, ref = args.get("action"), str(args.get("ref") or "")
    if action == "open":
        return f"Open {args.get('url') or ''}"
    m = _REF.fullmatch(ref.strip())
    line = next((ln for ln in snapshot.splitlines() if m and f"[ref={m.group(1)}]" in ln), "")
    what = _clip(re.sub(r"\s*\[[^\]]*\]|:$", "", line.strip().removeprefix("- ")), 80) or ref
    if action == "click":
        return f"Click {what}"
    if action == "type":
        return f"Type {_clip(repr(args.get('text') or ''), 200)} into {what}"
    return "Read the page" + (f": {what}" if ref else "")


def _check(args: dict[str, Any], ws: Workspace) -> dict[str, Any]:
    """The arguments, ready to use, or ToolFailure for a call that can't work: before the user is asked."""
    action = args["action"]
    if action == "open":
        if not args.get("url"):
            raise ToolFailure("open needs a url, such as http://localhost:8000.")
        return {**args, "url": local_url(args["url"])}
    if ws.browser is None or ws.browser.page is None:
        raise ToolFailure("No page is open. Use action open with a url first.")
    if action in ("click", "type") and not args.get("ref"):
        raise ToolFailure(f"{action} needs the element's ref, such as e5, from the page shown last.")
    if action == "type" and args.get("text") is None:
        raise ToolFailure("type needs text.")
    return args


async def _preview(args: dict[str, Any], ctx: ToolContext) -> str:
    args = _check(args, ctx.workspace)
    return _describe(args, ctx.workspace.browser.snapshot if ctx.workspace.browser else "")


async def _browser(args: dict[str, Any], ctx: ToolContext) -> ToolOutput:
    if not available():
        raise ToolFailure("The browser tool isn't installed. Go on without it, and tell the user.")
    from playwright.async_api import Error

    ws = ctx.workspace
    args = _check(args, ws)
    session = ws.browser = ws.browser or BrowserSession(ws)

    async def act() -> ToolOutput:
        await session.ensure()
        action = args["action"]
        if action == "open":
            return await session.go_to(args["url"])
        if session.page is None:                   # it had crashed and was started again
            raise ToolFailure("The browser had stopped and was started again. Open the page again.")
        if action == "click":
            return await session.click(args["ref"])
        if action == "type":
            return await session.type(args["ref"], args["text"])
        return await session.read(args.get("ref"))

    try:
        return await asyncio.wait_for(act(), CALL_SECONDS)
    except TimeoutError:
        await session.close()
        raise ToolFailure("The page stopped responding (perhaps a script that never ends), so the browser was "
                          "closed. Open the page again once that's fixed.") from None
    except Error as e:
        if session._browser is None or not session._browser.is_connected():
            await session.close()
            raise ToolFailure("The browser stopped. Open the page again.") from None
        raise ToolFailure(f"Couldn't {args['action']}: {_reason(e)}") from None


BROWSER = Tool(
    name="browser",
    description=("Look at and use a page of the local app you're working on, in a real browser. Returns the page as "
                 "text, with console errors and failed requests; elements have refs such as e5. The page stays "
                 "open between calls. Only http addresses on this computer; start the server first."),
    parameters={"type": "object", "properties": {
        "action": {"type": "string", "enum": ["open", "click", "type", "read"]},
        "url": {"type": "string", "description": "For open, e.g. http://localhost:8000"},
        "ref": {"type": "string", "description": "For click and type: the element. For read: only that part."},
        "text": {"type": "string", "description": "For type: replaces the field's text, or names a list's option. "
                 "End it with a newline to press Enter."},
    }, "required": ["action"]},
    risk="exec", run=_browser, summary=_describe, preview=_preview,
)
