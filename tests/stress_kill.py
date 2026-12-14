"""Throwaway: how often a timed-out command's program escapes the kill (Windows job race)."""
import asyncio
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from smolcoder.core.tools import Workspace  # noqa: E402
from tests.helpers import ticker  # noqa: E402

N = 30


def size(p: Path) -> int:
    try:
        return p.stat().st_size
    except FileNotFoundError:
        return 0


async def main() -> None:
    tmp = Path(tempfile.mkdtemp())
    (tmp / "proj").mkdir()
    ws = Workspace(tmp / "proj")
    escaped = started = 0
    for i in range(N):
        marker = tmp / f"ticks{i}"
        t0 = time.monotonic()
        res = await ws.run(ticker(marker), timeout=1.0)
        took = time.monotonic() - t0
        if not marker.exists():
            print(f"{i}: the program never started ({took:.1f}s)")
            continue
        started += 1
        await asyncio.sleep(0.6)
        a = size(marker)
        await asyncio.sleep(0.8)
        grew = size(marker) > a
        escaped += grew
        print(f"{i}: timed_out={res.timed_out} {'ESCAPED' if grew else 'stopped'} ({took:.1f}s)")
    print(f"RESULT: {escaped} of {started} programs kept running after the timeout")


asyncio.run(main())
