"""Protection for the local web server.

The server can edit files and run commands, and it listens on localhost,
which every website you visit can also send requests to. Three checks:

1. Host header must be a loopback name. This blocks DNS
   rebinding (evil.example resolving to 127.0.0.1).
2. Every request needs the server token: either the HttpOnly, SameSite=Strict
   cookie the browser gets from the link `smolcoder serve` prints, or an
   `Authorization: Bearer <token>` header (for IDE and script clients).
3. State-changing requests with an Origin header must come from our own origin.
   Together with SameSite=Strict, this blocks cross-site request forgery.

The token is kept in the data directory (mode 0600), so bookmarks keep
working across restarts. Delete the file to rotate it.
"""
from __future__ import annotations

import hmac
import os
import secrets
from pathlib import Path

from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

COOKIE = "smolcoder_token"
LOOPBACK_NAMES = ("127.0.0.1", "localhost", "[::1]")
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
# On every response. No framing (another page on 127.0.0.1, any port, is the same site to the browser and
# could frame the approval buttons), scripts only from our own files, and no token in a Referer header.
# Inline styles stay allowed: the page sets widths with style attributes, and LOCKED_PAGE has a <style>.
SECURITY_HEADERS = [
    (b"content-security-policy", b"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
     b"img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; "
     b"frame-ancestors 'none'"),
    (b"x-frame-options", b"DENY"),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
]

LOCKED_PAGE = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>smolcoder</title>
<style>body{font:16px -apple-system,system-ui,sans-serif;max-width:560px;margin:15vh auto;padding:0 20px;color:#333}
code{background:#f3f3f3;padding:2px 6px;border-radius:4px}</style></head><body>
<h1>smolcoder</h1><p>This page needs the access link printed by <code>smolcoder serve</code>
(it ends in <code>?token=…</code>). Open that link once and this browser will be remembered.</p></body></html>"""


def load_or_create_token(data_dir: Path) -> str:
    path = data_dir / "server_token"
    data_dir.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        token = path.read_text(encoding="utf-8").strip()
        if len(token) >= 32:
            return token
    token = secrets.token_urlsafe(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(token)
    return token


class LocalOnlyAuth:
    """Pure ASGI middleware (doesn't buffer streaming responses or hide client disconnects)."""

    def __init__(self, app, token: str, extra_hosts: tuple[str, ...] = ()):
        self.app = app
        self.token = token
        self.extra_hosts = extra_hosts   # e.g. "testserver" in tests

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message) -> None:
            if message["type"] == "http.response.start":
                message = {**message, "headers": [*message.get("headers", []), *SECURITY_HEADERS]}
            await send(message)

        blocked = self.check(Request(scope))
        if blocked is not None:
            await blocked(scope, receive, send_with_headers)
            return
        await self.app(scope, receive, send_with_headers)

    def _host_ok(self, host: str) -> bool:
        name = host.rsplit(":", 1)[0] if not host.startswith("[") else host.split("]")[0] + "]"
        return name in LOOPBACK_NAMES or host in self.extra_hosts or name in self.extra_hosts

    def _token_ok(self, request: Request) -> bool:
        supplied = request.cookies.get(COOKIE) or ""
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            supplied = auth[7:].strip()
        return bool(supplied) and hmac.compare_digest(supplied, self.token)

    def check(self, request: Request) -> Response | None:
        host = request.headers.get("host", "")
        if not self._host_ok(host):
            return JSONResponse({"detail": "Forbidden host"}, status_code=403)

        if request.method not in SAFE_METHODS:
            origin = request.headers.get("origin")
            if origin and origin.split("://", 1)[-1] != host:
                return JSONResponse({"detail": "Cross-origin request refused"}, status_code=403)

        # First visit through the printed link: set the cookie and drop the token from the URL.
        query_token = request.query_params.get("token")
        if query_token is not None and request.url.path == "/":
            if not hmac.compare_digest(query_token, self.token):
                return HTMLResponse(LOCKED_PAGE, status_code=401)
            resp = RedirectResponse("/", status_code=303)
            resp.set_cookie(COOKIE, self.token, httponly=True, samesite="strict", max_age=60 * 60 * 24 * 365)
            return resp

        if not self._token_ok(request):
            if request.url.path == "/":
                return HTMLResponse(LOCKED_PAGE, status_code=401)
            return JSONResponse({"detail": "Missing or invalid token"}, status_code=401)
        return None
