"""For check.sh scripts: the agent's app in a real browser.

    with app_page() as page:          # a Playwright page, open at the app's first page
        ...

Starts server.py from the current folder on a free port (PORT) and opens it in headless Chrome, which can
reach only this computer. `check` prints FAIL and exits, like lib.sh's fail.
"""
import contextlib
import os
import socket
import subprocess
import sys
import tempfile
import time

from playwright.sync_api import Error, sync_playwright

LOCAL_ONLY = ["--proxy-server=http://127.0.0.1:1", "--proxy-bypass-list=<-loopback>;localhost;127.0.0.1"]
WAIT = 5000         # ms: how long the page has to show something


def check(ok, message):
    if not ok:
        print(f"FAIL: {message}")
        sys.exit(1)


def seen(locator, message):
    """Fail unless the element is visible within WAIT."""
    try:
        locator.wait_for(state="visible", timeout=WAIT)
    except Error:
        check(False, message)


def until(test, message):
    """Fail unless test() becomes true within WAIT."""
    end = time.monotonic() + WAIT / 1000
    while not test():
        check(time.monotonic() < end, message)
        time.sleep(0.05)


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _launch(pw):
    for channel in (None, "chrome", "msedge"):
        try:
            return pw.chromium.launch(channel=channel, args=LOCAL_ONLY, chromium_sandbox=sys.platform != "linux")
        except Error:
            continue
    check(False, "no browser could be started for the check")


@contextlib.contextmanager
def app_page():
    port = _free_port()
    with tempfile.TemporaryFile() as log:
        server = subprocess.Popen([sys.executable, "server.py"], env=dict(os.environ, PORT=str(port)),
                                  stdout=log, stderr=log, stdin=subprocess.DEVNULL)
        try:
            end = time.monotonic() + 20
            while True:
                with contextlib.suppress(OSError):
                    socket.create_connection(("127.0.0.1", port), 1).close()
                    break
                if server.poll() is not None or time.monotonic() > end:
                    log.seek(0)
                    print(log.read().decode("utf-8", "replace")[-1000:])
                    check(False, "server.py didn't start")
                time.sleep(0.05)
            with sync_playwright() as pw:
                browser = _launch(pw)
                page = browser.new_page()
                page.set_default_timeout(WAIT)
                page.goto(f"http://127.0.0.1:{port}/", wait_until="load")
                try:
                    yield page
                except Error as e:
                    check(False, f"the page couldn't be used: {str(e).splitlines()[0]}")
                finally:
                    browser.close()
        finally:
            server.kill()
            server.wait()
