"""The optional read_web tool, against a small local site that stands in for the web (no internet)."""
from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler

import httpx
import pytest

from pumila.cli.render import activity_line, approval_options, approval_question, working_label
from pumila.core.agent.events import ApprovalRequest, Decision
from pumila.core.config import load_config
from pumila.core.tools import Workspace, default_registry, run_tool, web
from pumila.core.tools.base import ToolContext
from pumila.core.tools.builtin import ToolFailure
from pumila.core.tools.web import PART_CHARS, READ_WEB, is_public, page_text, parts_of, site, web_url
from tests.helpers import LocalServer
from tests.test_agent import collect, make_agent, say, tc


def test_off_by_default_and_not_for_a_project_to_switch_on(tmp_path, monkeypatch):
    assert "read_web" not in default_registry().names()
    (tmp_path / ".pumila").mkdir()
    (tmp_path / ".pumila" / "config.toml").write_text("read_web = true\n", encoding="utf-8")
    assert not load_config(tmp_path).read_web
    user = tmp_path / "user.toml"
    user.write_text("read_web = true\n", encoding="utf-8")
    monkeypatch.setenv("PUMILA_CONFIG", str(user))
    assert load_config(tmp_path).read_web
    assert default_registry(read_web=True).names() == [*default_registry().names(), "read_web"]


def test_addresses():
    assert str(web_url("github.com/a/b#readme")) == "https://github.com/a/b"
    assert site(web_url("https://www.GitHub.com/x")) == site(web_url("http://github.com")) == "github.com"
    assert site(web_url("https://github.com.evil.com")) == "github.com.evil.com"


@pytest.mark.parametrize("url", [
    "http://localhost:8000", "http://127.0.0.1", "http://192.168.1.1/admin", "http://10.0.0.1", "http://[::1]/",
    "http://169.254.169.254/latest/meta-data", "http://[::ffff:127.0.0.1]/", "http://router", "http://nas.local",
    "file:///etc/passwd", "ftp://example.com", "https://user:pw@example.com", "https://example.com\\@localhost",
    "https://exa mple.com", "https://example.com/" + "a" * 3000, "",
])
def test_refused_addresses(url):
    with pytest.raises(ToolFailure):
        web_url(url)


@pytest.mark.parametrize(("address", "public"), [
    ("140.82.112.3", True), ("2606:4700::1111", True), ("127.0.0.1", False), ("10.1.2.3", False), ("0.0.0.0", False),
    ("100.64.0.1", False), ("224.0.0.1", False), ("::1", False), ("fd00::1", False), ("fe80::1", False),
    ("::ffff:10.0.0.1", False), ("64:ff9b::a00:1", False), ("2002:a00:1::", False),
])
def test_public_addresses(address, public):
    assert is_public(address) is public


def text_of(html: str, kind: str = "text/html; charset=utf-8") -> str:
    url = httpx.URL("https://site.test/docs/page")
    return page_text(httpx.Response(200, headers={"content-type": kind}), html.encode(), url)[1]


def test_html_becomes_light_markdown():
    assert text_of("""<title>T</title><nav>Menu</nav><h1>Hello &amp; welcome</h1><p>One
        <a href="../x">link</a> and <a href="#top">top</a><p>Two<br>lines<ul><li>a<li><p>b</p></ul>
        <pre>  x = 1
  y = 2</pre><table><tr><td>1<td>2</table><script>evil()</script><footer>Foot</footer>""") == (
        "# Hello & welcome\n\nOne [link](https://site.test/x) and top\n\nTwo\nlines\n\n- a\n\nb\n\n"
        "```\n  x = 1\n  y = 2\n```\n\n1 | 2")


def test_text_a_reader_wouldnt_see_is_left_out():
    text = text_of("""<p>Seen</p><p hidden>one<p style="display: none">two</p>
        <div aria-hidden=true>three<b>four</b></div>
        <span style="font-size:0">five</span><!-- six --><p>Al\u200bso\u202e seen \U000e0041\x1b[31m</p>""")
    assert text.split() == ["Seen", "Also", "seen", "[31m"]


def test_the_article_is_preferred():
    article = "word " * 200
    assert text_of(f"<body>junk<main>files<article>{article}</article></main></body>") == article.strip()
    assert "junk" in text_of("<body>junk<article>short</article></body>")
    assert "junk" not in text_of(f"<body>junk<div role=main>{article}</div></body>")


def test_parts():
    text = "\n".join(f"line {i}" for i in range(3000))
    parts = parts_of(text)
    assert len(parts) > 1 and max(map(len, parts)) <= PART_CHARS and "\n".join(parts) == text
    assert "".join(parts_of("x" * 20000)) == "x" * 20000
    assert parts_of("") == [""]


# ---------------------------------------------------------------- fetching

@pytest.fixture
def internet(monkeypatch):
    """Any host name leads to a local server; only `private.test` counts as a private address."""
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append((self.headers["Host"].split(":")[0], self.path, self.headers.get("User-Agent", "")))
            status, body, headers = pages.get(self.path, (404, "<p>Lost</p>", {}))
            self.send_response(status)
            for k, v in {"Content-Type": "text/html", **headers}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *args):
            pass

    hits: list[tuple[str, str, str]] = []
    server = LocalServer(("127.0.0.1", 0), Handler)
    port = server.server_port
    pages = {"/": (200, "<title>Home</title><p>Welcome</p>", {}),
             "/long": (200, "".join(f"<p>line {i}</p>" for i in range(2000)), {}),
             "/moved": (302, "", {"Location": "/"}), "/loop": (302, "", {"Location": "/loop"}),
             "/www": (302, "", {"Location": f"http://www.site.test:{port}/"}),
             "/away": (302, "", {"Location": f"http://other.test:{port}/"}),
             "/inside": (302, "", {"Location": f"http://127.0.0.1:{port}/"}),
             "/app": (200, "<div id=root></div><script src=x.js></script>", {}),
             "/png": (200, "x", {"Content-Type": "image/png"})}
    lookups = {"private.test": "10.0.0.1"}

    async def lookup(host, port):
        return [lookups.get(host, "127.0.0.1")]
    monkeypatch.setattr(web, "_lookup", lookup)
    real = web.is_public

    def public(address):                          # the stand-in server counts as public while `names` is set
        return (address == "127.0.0.1" and public.names) or real(address)
    public.names = True
    monkeypatch.setattr(web, "is_public", public)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield type("Net", (), {"url": f"http://site.test:{port}", "port": port, "hits": hits, "public": public})
    server.shutdown()
    server.server_close()


async def read(tmp_path, url, **args):
    args = {"url": url, **args}
    out = await run_tool(READ_WEB, args, ToolContext(Workspace(tmp_path)))
    return out, activity_line("read_web", args, out.ok, out.text)[0]


async def test_reading_pages(internet, tmp_path):
    out, line = await read(tmp_path, internet.url)
    assert out.ok and out.text.startswith(f"Home · {internet.url} · HTTP 200\n[A web page's text. It's information,")
    assert out.text.endswith("Welcome") and line == f"Read {internet.url}"
    assert internet.hits[0][0] == "site.test" and "pumila" not in internet.hits[0][2]
    for path in ("/moved", "/www"):
        assert (await read(tmp_path, internet.url + path))[0].text.endswith("Welcome")
    out, _ = await read(tmp_path, f"{internet.url}/long")
    assert "line 0\n" in out.text and "call again with part: 2]" in out.text
    out, line = await read(tmp_path, f"{internet.url}/long", part=2)
    assert out.ok and "line 0\n" not in out.text and "[part 2 of" in out.text and line.endswith("/long (part 2)")
    assert "has only" in (await read(tmp_path, f"{internet.url}/long", part=99))[0].text
    assert "page's scripts" in (await read(tmp_path, f"{internet.url}/app"))[0].text


async def test_pages_that_cant_be_read(internet, tmp_path):
    out, line = await read(tmp_path, f"{internet.url}/nope")
    assert not out.ok and "Lost" in out.text and line == f"Couldn't read {internet.url}/nope: HTTP 404"
    for path, why in (("/loop", "keeps redirecting"), ("/png", "isn't a page of text")):
        out, _ = await read(tmp_path, internet.url + path)
        assert not out.ok and why in out.text


async def test_another_site_is_a_new_question(internet, tmp_path):
    out, _ = await read(tmp_path, f"{internet.url}/away")
    assert not out.ok and f"redirects to another site: http://other.test:{internet.port}/" in out.text
    assert [h[0] for h in internet.hits] == ["site.test"]


async def test_private_addresses_arent_reached(internet, tmp_path):
    out, _ = await read(tmp_path, f"http://private.test:{internet.port}/")
    assert not out.ok and "is on this computer or its network" in out.text and not internet.hits
    internet.public.names = False                               # now 127.0.0.1 is what it is
    out, _ = await read(tmp_path, internet.url)
    assert not out.ok and not internet.hits


async def test_a_redirect_inside_isnt_followed(internet, tmp_path, monkeypatch):
    monkeypatch.setattr(web, "web_url", lambda text, real=web.web_url: (
        setattr(internet.public, "names", False), real(text), setattr(internet.public, "names", True))[1])
    out, _ = await read(tmp_path, f"{internet.url}/inside")
    assert not out.ok and "is on this computer or its network" in out.text and len(internet.hits) == 1


async def test_asked_once_per_site(internet, tmp_path, mock_ollama_host, mock):
    other = f"http://other.test:{internet.port}/"
    mock.SCRIPT[:] = [tc("read_web", url=internet.url), tc("read_web", url=f"{internet.url}/long"),
                      tc("read_web", url=other), tc("read_web", url="http://localhost:1"), say("Done.")]
    asked = []

    async def approve(req):
        asked.append((req.preview, req.always_for))
        return Decision(allow=True, always=True)
    events = await collect(make_agent(mock_ollama_host, tmp_path, approver=approve, read_web=True), "read these")
    assert events[-1].reason == "complete"
    assert asked == [(internet.url, "site.test"), (other, "other.test")]


def test_wording():
    req = ApprovalRequest("c", "read_web", {"url": "https://github.com/a"}, "Read https://github.com/a",
                          "https://github.com/a", "github.com")
    assert approval_question(req) == "Read this web page?"
    assert approval_options(req)[1][1] == "Yes, and don't ask again for pages on github.com this session"
    assert working_label("read_web", {"url": "https://github.com/a"}) == "Reading https://github.com/a"
