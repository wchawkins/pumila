"""Windows Job Objects through ctypes: a handle that holds a process and everything it starts.

A job created with KILL_ON_JOB_CLOSE ends all its processes when its last handle closes, so commands
can't outlive smolcoder even when its console window is closed and atexit never runs.
Windows only; imported by procs.py there.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_ntdll = ctypes.WinDLL("ntdll")

_JobObjectBasicAccountingInformation = 1
_JobObjectExtendedLimitInformation = 9
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
_PROCESS_SET_QUOTA = 0x0100
_PROCESS_TERMINATE = 0x0001
_PROCESS_SUSPEND_RESUME = 0x0800


class _BasicLimit(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD)]


class _IoCounters(ctypes.Structure):
    _fields_ = [(name, ctypes.c_uint64) for name in ("ReadOperationCount", "WriteOperationCount",
                                                     "OtherOperationCount", "ReadTransferCount",
                                                     "WriteTransferCount", "OtherTransferCount")]


class _ExtendedLimit(ctypes.Structure):
    _fields_ = [("BasicLimitInformation", _BasicLimit), ("IoInfo", _IoCounters),
                ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]


class _Accounting(ctypes.Structure):
    _fields_ = [("TotalUserTime", ctypes.c_int64), ("TotalKernelTime", ctypes.c_int64),
                ("ThisPeriodTotalUserTime", ctypes.c_int64), ("ThisPeriodTotalKernelTime", ctypes.c_int64),
                ("TotalPageFaultCount", wintypes.DWORD), ("TotalProcesses", wintypes.DWORD),
                ("ActiveProcesses", wintypes.DWORD), ("TotalTerminatedProcesses", wintypes.DWORD)]


_kernel32.CreateJobObjectW.restype = wintypes.HANDLE
_kernel32.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
_kernel32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
_kernel32.QueryInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                                ctypes.c_void_p)
_kernel32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
_kernel32.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
_kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
_kernel32.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
_ntdll.NtResumeProcess.argtypes = (wintypes.HANDLE,)
_ntdll.NtResumeProcess.restype = ctypes.c_long


EVENTS: list = []          # throwaway probe


def job_for(pid: int) -> int | None:
    """A new kill-on-close job holding process `pid`; None if that fails (the command still runs, but
    what it leaves behind can't be found)."""
    job = _kernel32.CreateJobObjectW(None, None)
    if not job:
        return None
    info = _ExtendedLimit()
    info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    proc = _kernel32.OpenProcess(_PROCESS_SET_QUOTA | _PROCESS_TERMINATE, False, pid)
    ok = bool(proc) and _kernel32.SetInformationJobObject(job, _JobObjectExtendedLimitInformation,
                                                          ctypes.byref(info), ctypes.sizeof(info))
    ok = ok and _kernel32.AssignProcessToJobObject(job, proc)
    if proc:
        _kernel32.CloseHandle(proc)
    if not ok:
        EVENTS.append(("job_for_failed", pid, ctypes.get_last_error()))
        _kernel32.CloseHandle(job)
        return None
    return job


def resume(pid: int) -> None:
    """Let a process created suspended (CREATE_SUSPENDED) run. One that can't be resumed is ended:
    left suspended, its command would hang until the timeout."""
    proc = _kernel32.OpenProcess(_PROCESS_SUSPEND_RESUME | _PROCESS_TERMINATE, False, pid)
    if not proc:
        return
    if _ntdll.NtResumeProcess(proc) != 0:
        _kernel32.TerminateProcess(proc, 1)
    _kernel32.CloseHandle(proc)


def active_processes(job: int) -> int:
    info = _Accounting()
    if not _kernel32.QueryInformationJobObject(job, _JobObjectBasicAccountingInformation, ctypes.byref(info),
                                               ctypes.sizeof(info), None):
        return 0
    return int(info.ActiveProcesses)


def terminate(job: int) -> None:
    info = _Accounting()
    _kernel32.QueryInformationJobObject(job, _JobObjectBasicAccountingInformation, ctypes.byref(info),
                                        ctypes.sizeof(info), None)
    ok = _kernel32.TerminateJobObject(job, 1)
    EVENTS.append(("terminate", int(info.ActiveProcesses), int(info.TotalProcesses), bool(ok),
                   ctypes.get_last_error()))


def close(job: int) -> None:
    _kernel32.CloseHandle(job)
