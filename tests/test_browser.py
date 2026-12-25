"""The optional browser tool. The page tests drive the installed Chrome against a small local site, and are
skipped where Playwright can't start a browser."""
from __future__ import annotations

import asyncio
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler

import pytest

from pumila.cli.render import activity_line, approval_options, approval_question, working_label
from pumila.core import config as config_module
from pumila.core.agent.context import superseded_results
from pumila.core.agent.events import ApprovalRequest, Decision
from pumila.core.config import Config, load_config
from pumila.core.tools import Workspace, default_registry, run_tool
from pumila.core.tools import browser as browser_module
from pumila.core.tools.base import ToolContext
from pumila.core.tools.browser import BROWSER, SNAPSHOT_MAX_CHARS, BrowserSession, cut_snapshot, local_url
from pumila.core.tools.builtin import ToolFailure
from tests.helpers import LocalServer
from tests.test_agent import collect, make_agent, say, tc

# ---------------------------------------------------------------- without a browser


@pytest.mark.parametrize("url, opens", [
    ("http://localhost:8000/a?b=1", "http://localhost:8000/a?b=1"),
    ("localhost:5173", "http://localhost:5173"),
    ("https://127.0.0.1/", "https://127.0.0.1/"),
    ("http://[::1]:80/", "http://[::1]:80/"),
    ("http://app.localhost:3000", "http://app.localhost:3000"),
    ("http://0.0.0.0:8000/x", "http://127.0.0.1:8000/x"),
])
def test_local_addresses_open(url, opens):
    assert local_url(url) == opens


@pytest.mark.parametrize("url", [
    "https://example.com", "http://localhost@evil.com/", "http://evil.com\\@localhost/", "http://127.0.0.1.evil.com",
    "http://localhost.evil.com", "http://169.254.169.254/latest", "http://192.168.1.1", "file:///etc/passwd",
    "file://localhost/etc/passwd", "data:text/html,hi", "javascript:alert(1)", "chrome://settings",
    "http://localhost:99999", "http://local host", "http://", "",
])
def test_other_addresses_are_refused(url):
    with pytest.raises(ToolFailure, match="isn't an http address on this computer"):
        local_url(url)


def test_off_by_default_and_only_the_user_can_switch_it_on(tmp_path, monkeypatch):
    assert "browser" not in default_registry().names()
    monkeypatch.setattr(config_module.importlib.util, "find_spec", lambda name: object())
    (tmp_path / ".pumila").mkdir()
    (tmp_path / ".pumila" / "config.toml").write_text("browser = true\n")
    cfg = load_config(tmp_path)
    assert not cfg.browser and any("'browser' can't be set by a project config" in n for n in cfg.notes)
    user = tmp_path / "user.toml"
    user.write_text("browser = true\n")
    monkeypatch.setenv("PUMILA_CONFIG", str(user))
    assert load_config(tmp_path).browser


def test_without_playwright_it_stays_off_and_says_why(tmp_path, monkeypatch):
    monkeypatch.setattr(config_module.importlib.util, "find_spec", lambda name: None)
    cfg = load_config(tmp_path, {"browser": True})
    assert not cfg.browser and any("pumila-ai[browser]" in n for n in cfg.notes)


def test_offered_when_on_but_not_in_read_only_mode(mock_ollama_host, tmp_path):
    def names(**cfg):
        return [t["function"]["name"] for t in make_agent(mock_ollama_host, tmp_path, **cfg)._tool_schemas()]
    assert "browser" not in names()
    assert names(browser=True) == [*names(), "browser"]
    assert "browser" not in names(browser=True, mode="read-only")
    assert not Config().browser


async def test_calls_that_cant_work_are_refused_before_asking(tmp_path):
    ctx = ToolContext(Workspace(tmp_path))
    for args, why in (({"action": "open"}, "needs a url"), ({"action": "open", "url": "http://a.com"}, "Not opened"),
                      ({"action": "click", "ref": "e1"}, "No page is open"), ({"action": "read"}, "No page is open")):
        with pytest.raises(ToolFailure, match=why):
            await BROWSER.preview(args, ctx)
    assert ctx.workspace.browser is None


def test_long_pages_are_cut_at_a_line():
    text = "\n".join(f"- paragraph [ref=e{i}]: some words" for i in range(1000))
    cut = cut_snapshot(text)
    assert len(cut) < SNAPSHOT_MAX_CHARS + 150
    assert cut.splitlines()[-2].endswith("some words") and "more lines" in cut.splitlines()[-1]
    assert cut_snapshot("- heading") == "- heading"


def test_older_pages_are_trimmed_first():
    messages = []
    for args in ({"action": "open", "url": "http://localhost"}, {"action": "click", "ref": "e2"}):
        messages += [{"role": "assistant", "tool_calls": [{"function": {"name": "browser", "arguments": args}}]},
                     {"role": "tool", "tool_name": "browser", "content": "page"}]
    assert superseded_results(messages) == {1}


def test_wording_in_the_terminal():
    req = ApprovalRequest("c", "browser", {"action": "click", "ref": "e5"}, "Click e5", 'Click button "Go"')
    assert approval_question(req) == "Do this in the browser?"
    assert "the browser (local pages only)" in approval_options(req)[1][1]
    assert working_label("browser", {"action": "open", "url": "http://localhost:1"}) == "Opening http://localhost:1"
    assert activity_line("browser", {"action": "open"}, False, "No one is available to approve this action")[0] == \
        "Didn't use the browser: it needed approval, and there was no one to ask"


# ---------------------------------------------------------------- with a browser

def _lan_address() -> str | None:
    """This computer's own address on its network: the same server, but not a loopback address."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))            # sends nothing
            return s.getsockname()[0]
        except OSError:
            return None


PAGE = """<!doctype html><title>Shop</title><h1>Shop</h1>
<form onsubmit="event.preventDefault(); out.textContent = 'Hello ' + n.value + ' ' + size.value">
<label>Name <input id=n></label>
<select id=size aria-label=Size><option value=s>Small<option value=l>Large</select>
<button>Greet</button></form>
<button onclick="this.remove()">Vanish</button>
<button onclick="console.error('boom'); fetch('/api/broken')">Break</button>
<button onclick="undefinedFunction()">Throw</button>
<button onclick="out.textContent = confirm('Sure?')">Ask</button>
<button onclick="while (true) {}">Hang</button>
<a href="/second" target="_blank">New tab</a> <a href="OUTSIDE/leak-link">Outside</a>
<p id=out>nothing yet</p>"""


@pytest.fixture
def site():
    """A page server listening on every address, so a request that isn't blocked would be seen in `hits`."""
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append((self.headers.get("Host", ""), self.path))
            path = self.path.split("?")[0]
            headers = {"Content-Type": "text/javascript" if path == "/app.js" else "text/html"}
            status, body = 200, pages.get(path)
            if path == "/redirect":
                status, body, headers["Location"] = 302, "", f"{outside}/leak-redirect"
            elif body is None:
                status, body = (500, "") if path == "/api/broken" else (404, "<title>Lost</title>Not here")
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("Last-Modified", "Mon, 01 Jan 2001 00:00:00 GMT")   # Chrome would cache it for years
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *args):
            pass

    hits: list[tuple[str, str]] = []
    server = LocalServer(("0.0.0.0", 0), Handler)  # noqa: S104 - see the docstring
    port = server.server_port
    outside = f"http://{_lan_address() or '192.0.2.1'}:{port}"
    pages = {"/": PAGE.replace("OUTSIDE", outside), "/second": "<title>Second</title><p>The second page",
             "/leaky": f"<title>Leaky</title><img src='{outside}/leak-img'><script>fetch('{outside}/leak-fetch')"
                       ".catch(() => 0)</script><p>Still here",
             "/late": "<title>Late</title><script>setTimeout(() => console.error('too late'), 1500)</script>",
             "/scripted": "<title>Scripted</title><p id=v></p><script src=/app.js></script>",
             "/app.js": "v.textContent = 'old version'"}
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield type("Site", (), {"url": f"http://localhost:{port}", "hits": hits, "pages": pages, "outside": outside})
    server.shutdown()
    server.server_close()


@pytest.fixture
async def use(tmp_path):
    """use(action, ...) runs the tool on one workspace; the browser is closed at the end."""
    ws = Workspace(tmp_path)
    ws.browser = BrowserSession(ws)
    try:
        await ws.browser.ensure()
    except (ToolFailure, ImportError) as e:
        pytest.skip(f"no browser here: {e}")

    async def call(action, **args):
        args = {"action": action, **args}
        out = await run_tool(BROWSER, args, ToolContext(ws))
        call.line = activity_line("browser", args, out.ok, out.text)[0]
        return out
    call.ws = ws
    yield call
    await ws.stop_all_jobs()
    assert ws.browser is None


def ref(page: str, what: str) -> str:
    line = next(ln for ln in page.splitlines() if what in ln and "[ref=" in ln)
    return line.split("[ref=")[1].split("]")[0]


async def test_open_type_choose_and_click(use, site):
    out = await use("open", url=site.url)
    assert out.ok and out.text.startswith(f"Shop · {site.url}/ · HTTP 200\n\n") and "nothing yet" in out.text
    assert use.line == f"Opened {site.url}"
    page = out.text
    assert (await use("type", ref=ref(page, 'textbox "Name"'), text="Ada")).ok
    out = await use("type", ref=ref(page, 'combobox "Size"'), text="huge")
    assert not out.ok and "It has: Small, Large" in out.text
    assert (await use("type", ref=ref(page, 'combobox "Size"'), text="large")).ok
    button = ref(page, 'button "Greet"')
    assert await BROWSER.preview({"action": "click", "ref": button}, ToolContext(use.ws)) == 'Click button "Greet"'
    out = await use("click", ref=f"[ref={button}]")            # copied with its brackets
    assert out.ok and "Hello Ada l" in out.text and use.line == f"Clicked [ref={button}] in the browser"
    out = await use("type", ref=ref(page, 'textbox "Name"'), text="Bo\n")      # Enter submits the form
    assert "Hello Bo l" in out.text


async def test_reading_a_part_keeps_the_other_refs(use, site):
    page = (await use("open", url=site.url)).text
    part = (await use("read", ref=ref(page, 'combobox "Size"'))).text
    assert "Small" in part and "Greet" not in part
    assert (await use("click", ref=ref(page, 'button "Greet"'))).ok


async def test_problems_are_reported_first(use, site):
    page = (await use("open", url=site.url)).text
    out = await use("click", ref=ref(page, 'button "Break"'))
    head = out.text.split("\n\n")[0]
    assert "Console errors:\n- boom" in head and "/api/broken: HTTP 500" in head
    assert use.line.endswith("in the browser: console errors, failed requests")
    out = await use("click", ref=ref(page, 'button "Throw"'))
    assert "undefinedFunction is not defined" in out.text and "boom" not in out.text
    out = await use("click", ref=ref(page, 'button "Ask"'))
    assert 'dialog (confirm: "Sure?"); it was answered with Cancel' in out.text and "false" in out.text
    out = await use("open", url=f"{site.url}/nope")
    assert not out.ok and "HTTP 404" in out.text and use.line == f"Opened {site.url}/nope: HTTP 404, failed requests"


async def test_errors_between_calls_are_told_once(use, site):
    assert "too late" not in (await use("open", url=f"{site.url}/late")).text
    await asyncio.sleep(2)
    assert "too late" in (await use("read")).text
    assert "too late" not in (await use("read")).text
    await use("open", url=f"{site.url}/late")
    await asyncio.sleep(2)
    assert "too late" not in (await use("open", url=site.url)).text       # another page's problem


async def test_an_element_that_is_gone(use, site):
    page = (await use("open", url=site.url)).text
    vanish = ref(page, 'button "Vanish"')
    assert (await use("click", ref=vanish)).ok
    out = await use("click", ref=vanish)
    assert not out.ok and "isn't on the page any more.\nThe page now:" in out.text and "Greet" in out.text
    out = await use("click", ref="the button")
    assert not out.ok and "isn't a ref" in out.text


async def test_a_new_tab_is_followed(use, site):
    page = (await use("open", url=site.url)).text
    out = await use("click", ref=ref(page, 'link "New tab"'))
    assert "opened a new tab" in out.text and "The second page" in out.text
    assert "old version" in (await use("open", url=f"{site.url}/scripted")).text      # and isn't cached either
    site.pages["/app.js"] = "v.textContent = 'new version'"
    assert "new version" in (await use("open", url=f"{site.url}/scripted")).text


async def test_nothing_outside_this_computer_is_reached(use, site):
    out = await use("open", url=f"{site.url}/leaky")
    assert out.ok and "Still here" in out.text and "reaches only this computer" in out.text
    assert "leak-img" in out.text and "Failed requests" not in out.text and "Console errors" not in out.text
    out = await use("open", url=f"{site.url}/redirect")
    assert not out.ok and "redirects to an address that isn't on this computer" in out.text
    page = (await use("open", url=site.url)).text              # the failed page doesn't get in the way
    out = await use("click", ref=ref(page, 'link "Outside"'))
    assert not out.ok and "isn't on this computer" in out.text
    assert (await use("open", url=site.url)).ok
    assert not [h for h in site.hits if "/leak-" in h[1]]


async def test_a_changed_script_is_loaded_again(use, site):
    assert "old version" in (await use("open", url=f"{site.url}/scripted")).text
    site.pages["/app.js"] = "v.textContent = 'new version'"
    assert "new version" in (await use("open", url=f"{site.url}/scripted")).text


async def test_no_server_yet(use):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    out = await use("open", url=f"http://127.0.0.1:{port}")
    assert not out.ok and "Nothing is answering" in out.text and "background: true" in out.text


async def test_a_page_that_hangs_is_given_up(use, site, monkeypatch):
    page = (await use("open", url=site.url)).text
    monkeypatch.setattr(browser_module, "CALL_SECONDS", 3.0)
    out = await use("click", ref=ref(page, 'button "Hang"'))
    assert not out.ok and "stopped responding" in out.text
    monkeypatch.undo()
    assert (await use("open", url=site.url)).ok


async def test_a_browser_that_died_is_started_again(use, site):
    page = (await use("open", url=site.url)).text
    await use.ws.browser._browser.close()
    out = await use("click", ref=ref(page, 'button "Greet"'))
    assert not out.ok and "Open the page again" in out.text
    assert (await use("open", url=site.url)).ok


async def test_stopping_during_the_launch_loses_nothing(use, site):
    await use.ws.stop_all_jobs()
    task = asyncio.create_task(use("open", url=site.url))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert (await use("open", url=site.url)).ok


async def test_a_whole_agent_run(use, site, mock_ollama_host, mock):
    """The model opens a page, types and clicks; the user is asked each time, with the element's name."""
    page = (await use("open", url=site.url)).text
    mock.SCRIPT[:] = [tc("browser", action="open", url=site.url),
                      tc("browser", action="type", ref=ref(page, 'textbox "Name"'), text="Ada"),
                      tc("browser", action="click", ref=ref(page, 'button "Greet"')),
                      say("The greeting works.")]
    asked = []

    async def approve(req):
        asked.append(req.preview)
        return Decision(allow=True)
    agent = make_agent(mock_ollama_host, use.ws.root, approver=approve, browser=True)
    try:
        events = await collect(agent, "check the greeting")
    finally:
        await agent.workspace.stop_all_jobs()
    assert events[-1].reason == "complete", events
    assert asked == [f"Open {site.url}", "Type 'Ada' into textbox \"Name\"", 'Click button "Greet"']
    assert "Hello Ada" in json.dumps(mock.REQUESTS[-1]["messages"][-1])
