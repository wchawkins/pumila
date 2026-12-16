"""Background commands (dev servers, watchers): start, report, drain, stop, clean up."""
from __future__ import annotations

import asyncio
import time

import pytest

from smolcoder.core.tools import Workspace, default_registry, run_tool
from smolcoder.core.tools.base import ToolContext
from smolcoder.core.tools.sandbox import MAX_JOBS, SandboxError, kill_all_jobs_now
from tests.helpers import PY, requires_bash, stopped, ticker, ticking

pytestmark = requires_bash

SERVER = "echo ' * Running on http://127.0.0.1:8765'; sleep 30"


@pytest.fixture
def ws(tmp_path):
    w = Workspace(tmp_path)
    yield w
    w.kill_jobs_now()


async def test_a_server_keeps_running_and_reports_its_address(ws):
    start = time.monotonic()
    job, res = await ws.start_background(SERVER, wait=5)
    assert res is None and job.running
    assert time.monotonic() - start < 3            # returned once the address appeared, not after the full wait
    assert job.url() == "http://127.0.0.1:8765"
    await ws.stop_job(job)
    assert not job.running and job.id not in ws.jobs


async def test_the_local_address_is_preferred(ws):
    job, _ = await ws.start_background(
        "echo ' * Running on all addresses (0.0.0.0)'; echo ' * Running on http://192.168.1.5:8080';"
        " echo ' * Running on http://127.0.0.1:8080'; sleep 30", wait=5)
    assert job.url() == "http://127.0.0.1:8080"


async def test_stopping_a_job_stops_what_it_started(ws, tmp_path):
    # Like Flask's reloader: the command starts a child process, which would keep the port.
    marker = tmp_path / "child-alive"
    job, _ = await ws.start_background(f"{ticker(marker)} & echo http://127.0.0.1:1; wait", wait=5)
    assert job is not None and await ticking(marker)
    await ws.stop_job(job)
    assert await stopped(marker)


async def test_a_command_that_ends_at_once_is_an_ordinary_result(ws):
    job, res = await ws.start_background("echo 'OSError: Address already in use'; exit 1", wait=5)
    assert job is None and res.exit_code == 1 and "Address already in use" in res.output
    assert not ws.jobs


async def test_at_most_three_at_once(ws):
    for _ in range(MAX_JOBS):
        await ws.start_background("echo http://127.0.0.1:1; sleep 30", wait=2)
    with pytest.raises(SandboxError, match="already running"):
        await ws.start_background("sleep 30", wait=1)
    assert len(await ws.stop_all_jobs()) == MAX_JOBS


async def test_a_chatty_server_never_blocks(ws):
    # 300 KB of logs: more than a pipe holds. Without draining, the server would block on its next write.
    code = ("import sys, time; print('http://127.0.0.1:1', flush=True); "
            "sys.stdout.write('x' * 300000 + '\\nend of burst\\n'); sys.stdout.flush(); time.sleep(30)")
    job, _ = await ws.start_background(f'{PY} -c "{code}"', wait=5)
    for _ in range(100):
        if job.received > 300000:
            break
        await asyncio.sleep(0.05)
    assert job.received > 300000 and job.running
    out = job.output()
    assert out.startswith("http://127.0.0.1:1") and "end of burst" in out and len(out) < 25000


async def test_new_output_reaches_the_model_once(ws):
    await ws.start_background("echo http://127.0.0.1:1; sleep 1.5; echo 'Traceback: boom'; sleep 30", wait=5)
    assert ws.job_news() == ""                    # the startup output was already in the tool's result
    await asyncio.sleep(2)
    news = ws.job_news()
    assert "background job 1" in news and "Traceback: boom" in news
    assert ws.job_news() == ""


async def test_a_job_that_dies_later_is_reported(ws):
    await ws.start_background("echo http://127.0.0.1:1; sleep 1.5; echo crashed; exit 3", wait=5)
    await asyncio.sleep(2)
    news = ws.job_news()
    assert "crashed" in news and "has stopped: exit code 3" in news
    assert ws.job_news() == ""


async def test_jobs_are_killed_when_smolcoder_exits(ws, tmp_path):
    marker = tmp_path / "child-alive"
    job, _ = await ws.start_background(f"echo http://127.0.0.1:1; {ticker(marker)}", wait=5)
    assert await ticking(marker)
    kill_all_jobs_now()                           # what atexit and the SIGHUP handler run
    await asyncio.wait_for(job.proc.wait(), 3)
    assert not job.running and await stopped(marker)


async def test_run_command_in_the_background(tmp_path):
    ctx = ToolContext(Workspace(tmp_path), command_timeout=10)
    out = await run_tool(default_registry().get("run_command"), {"command": SERVER, "background": True}, ctx)
    assert out.ok and out.text.startswith("running in the background as job 1 at http://127.0.0.1:8765.")
    assert "Running on http://127.0.0.1:8765" in out.text
    await ctx.workspace.stop_all_jobs()


async def test_a_trailing_ampersand_doesnt_end_a_background_job(tmp_path):
    # With the `&`, the shell backgrounds the server and exits, and the job's group goes with it (E10).
    ctx = ToolContext(Workspace(tmp_path), command_timeout=10)
    out = await run_tool(default_registry().get("run_command"), {"command": f"{SERVER} &", "background": True}, ctx)
    assert out.ok and out.text.startswith("running in the background as job 1 at http://127.0.0.1:8765.")
    assert out.text.endswith("[The trailing & was left out: background: true already keeps it running.]")
    assert ctx.workspace.jobs[1].running
    await ctx.workspace.stop_all_jobs()


def test_only_a_final_lone_ampersand_is_dropped():
    from smolcoder.core.tools.builtin import drop_trailing_ampersand
    assert drop_trailing_ampersand("python3 -m ledger serve --port 8000 > /tmp/s.log 2>&1 &") == \
        ("python3 -m ledger serve --port 8000 > /tmp/s.log 2>&1", True)
    assert drop_trailing_ampersand("npm run dev &  ") == ("npm run dev", True)
    for kept in ("npm run dev", "a && b", "a & b", "echo hi >&", "&"):
        assert drop_trailing_ampersand(kept) == (kept, False)


async def test_a_timed_out_command_suggests_background(tmp_path):
    ctx = ToolContext(Workspace(tmp_path), command_timeout=10)
    out = await run_tool(default_registry().get("run_command"), {"command": "sleep 5", "timeout_seconds": 1}, ctx)
    assert not out.ok and "use background: true" in out.text
