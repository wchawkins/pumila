"""What this machine has, for `pumila setup`: memory, disk space, Ollama, git. Read-only."""
from __future__ import annotations

import ctypes
import functools
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

GB = 1024 ** 3
PLATFORM = sys.platform      # tests patch this, not sys.platform itself


def total_ram_gb() -> float | None:
    """Total physical memory in GB, or None if it can't be read."""
    try:
        if PLATFORM == "darwin":
            out = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True,  # noqa: S603, S607
                                 encoding="utf-8", timeout=5, check=True).stdout
            return int(out.strip()) / GB
        if PLATFORM == "win32":
            class _MemoryStatus(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            status = _MemoryStatus()
            status.dwLength = ctypes.sizeof(status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined]
                return status.ullTotalPhys / GB
            return None
        text = Path("/proc/meminfo").read_text(encoding="utf-8")
        m = re.search(r"^MemTotal:\s+(\d+) kB", text, re.MULTILINE)
        return int(m.group(1)) * 1024 / GB if m else None
    except (OSError, ValueError, subprocess.SubprocessError, AttributeError):
        return None


def apple_silicon() -> bool:
    """A Mac with Apple's own chip: its GPU shares the system memory, so memory decides what fits."""
    return PLATFORM == "darwin" and platform.machine() == "arm64"


@functools.cache
def unified_memory_gb() -> float | None:
    """Total memory on Apple Silicon, read once per process (load_config uses it for every session).
    None elsewhere: on other machines system memory isn't what the GPU has."""
    return total_ram_gb() if apple_silicon() else None


def chip_name() -> str | None:
    """The processor's name ("Apple M4"), for recording what an eval ran on; None if unknown."""
    try:
        if PLATFORM == "darwin":
            return subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True,  # noqa: S603, S607
                                  text=True, encoding="utf-8", timeout=5, check=True).stdout.strip() or None
        return platform.processor() or platform.machine() or None
    except (OSError, subprocess.SubprocessError):
        return None


def models_dir() -> Path:
    """Where Ollama keeps model files: $OLLAMA_MODELS, else ~/.ollama/models (the default on every OS)."""
    custom = os.environ.get("OLLAMA_MODELS")
    return Path(custom).expanduser() if custom else Path.home() / ".ollama" / "models"


def free_disk_gb(path: Path) -> float | None:
    """Free space on the disk that holds `path` (or its nearest existing parent)."""
    p = path
    while not p.exists() and p.parent != p:
        p = p.parent
    try:
        return shutil.disk_usage(p).free / GB
    except OSError:
        return None


def ollama_binary() -> str | None:
    """The installed `ollama` program, if any (the macOS app's copy counts: it isn't always on PATH)."""
    found = shutil.which("ollama")
    if found:
        return found
    candidates = []
    if PLATFORM == "darwin":
        candidates.append(Path("/Applications/Ollama.app/Contents/Resources/ollama"))
    elif PLATFORM == "win32" and (base := os.environ.get("LOCALAPPDATA")):
        candidates.append(Path(base) / "Programs" / "Ollama" / "ollama.exe")
    return next((str(p) for p in candidates if p.is_file()), None)


def os_label() -> str:
    return {"Darwin": "macOS", "Windows": "Windows", "Linux": "Linux"}.get(platform.system(), platform.system())


# Ollama's own installers (https://ollama.com/download): install.sh covers macOS and Linux, install.ps1
# Windows (both checked December 2026). Shown in full and run only after the user says yes.
OLLAMA_DOWNLOAD_PAGE = "https://ollama.com/download"


def ollama_install_command() -> list[str]:
    if PLATFORM == "win32":
        return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                "irm https://ollama.com/install.ps1 | iex"]
    return ["/bin/sh", "-c", "curl -fsSL https://ollama.com/install.sh | sh"]


def ollama_start_hint() -> str:
    if PLATFORM == "darwin":
        return "open the Ollama app (or run: open -a Ollama)"
    if PLATFORM == "win32":
        return "open Ollama from the Start menu"
    return "run: ollama serve   (or, if it was installed as a service: sudo systemctl start ollama)"
