"""What the tests do with processes besides starting them, on each system: watch, stop, end and measure them."""

import ctypes
import os
import pathlib
import signal
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
WINDOWS = sys.platform == "win32"
BIN = os.environ.get("PDFBLOOD_BIN", str(ROOT / ("pdfblood.exe" if WINDOWS else "pdfblood")))

if WINDOWS:
    from ctypes import wintypes

    kernel32, ntdll = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("ntdll")
    kernel32.OpenProcess.restype = kernel32.CreateToolhelp32Snapshot.restype = kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    for name in ("CloseHandle", "TerminateProcess", "GetProcessTimes", "Process32FirstW", "Process32NextW", "AssignProcessToJobObject", "TerminateJobObject", "QueryInformationJobObject", "K32GetProcessMemoryInfo"):
        getattr(kernel32, name).argtypes = [wintypes.HANDLE, *{
            "TerminateProcess": [wintypes.UINT], "GetProcessTimes": [ctypes.c_void_p] * 4, "Process32FirstW": [ctypes.c_void_p], "Process32NextW": [ctypes.c_void_p],
            "AssignProcessToJobObject": [wintypes.HANDLE], "TerminateJobObject": [wintypes.UINT], "QueryInformationJobObject": [ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p], "K32GetProcessMemoryInfo": [ctypes.c_void_p, wintypes.DWORD]}.get(name, [])]
    for name in ("NtSuspendProcess", "NtResumeProcess"):
        getattr(ntdll, name).argtypes = [wintypes.HANDLE]
    ALL_ACCESS, CREATE_SUSPENDED = 0x1FFFFF, 4

    class Entry(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD), ("heap", ctypes.c_size_t), ("module", wintypes.DWORD),
                    ("threads", wintypes.DWORD), ("parent", wintypes.DWORD), ("priority", wintypes.LONG), ("flags", wintypes.DWORD), ("name", ctypes.c_wchar * 260)]


def may_link(folder: pathlib.Path) -> bool:
    """Whether links can be made: Windows leaves that to administrators."""
    try:
        (folder / "try-link").symlink_to("nowhere")
        (folder / "try-link").unlink()
        return True
    except OSError:
        return False


def processes() -> dict[int, tuple[int, bool, float]]:
    """Of each process its parent, whether it runs still, and the seconds of work it has done."""
    out = {}
    if WINDOWS:
        shot, entry = kernel32.CreateToolhelp32Snapshot(2, 0), Entry(size=ctypes.sizeof(Entry))
        more = kernel32.Process32FirstW(shot, ctypes.byref(entry))
        while more:
            # the others are not ours to ask, and there are many
            if entry.name.lower().startswith(("pdfblood", "python")) and (process := kernel32.OpenProcess(ALL_ACCESS, False, entry.pid)):
                times = [ctypes.c_uint64() for _ in range(4)]
                kernel32.GetProcessTimes(process, *map(ctypes.byref, times))
                kernel32.CloseHandle(process)
                out[entry.pid] = (entry.parent, times[1].value == 0, (times[2].value + times[3].value) / 1e7)
            more = kernel32.Process32NextW(shot, ctypes.byref(entry))
        kernel32.CloseHandle(shot)
        return out
    if os.path.exists("/proc/self/stat"):
        for path in pathlib.Path("/proc").glob("[0-9]*/stat"):
            try:
                part = path.read_text().rsplit(")", 1)[1].split()
            except OSError:
                continue
            out[int(path.parent.name)] = (int(part[1]), part[0] != "Z", (int(part[11]) + int(part[12])) / os.sysconf("SC_CLK_TCK"))
        return out
    for line in subprocess.run(["ps", "-axo", "pid=,ppid=,stat=,time="], capture_output=True, text=True).stdout.splitlines():
        pid, parent, state, used = line.split()
        parts = [float(x) for x in used.replace(",", ".").split(":")]
        out[int(pid)] = (int(parent), "Z" not in state, sum(x * 60**i for i, x in enumerate(reversed(parts))))
    return out


def second_process(first: int, worked: float) -> int | None:
    """The process that reads for `first`, once it has worked for so many seconds."""
    for _ in range(4000):
        now = processes()
        if first not in now or not now[first][1]:
            return None
        for pid, (parent, runs, used) in now.items():
            if parent == first and runs and used >= worked:
                return pid
        time.sleep(0.002)
    return None


def with_process(pid: int, action) -> None:
    process = kernel32.OpenProcess(ALL_ACCESS, False, pid)
    if not process:
        raise ProcessLookupError(pid)
    action(process)
    kernel32.CloseHandle(process)


def pause(pid: int) -> None:
    with_process(pid, ntdll.NtSuspendProcess) if WINDOWS else os.kill(pid, signal.SIGSTOP)


def go_on(pid: int) -> None:
    with_process(pid, ntdll.NtResumeProcess) if WINDOWS else os.kill(pid, signal.SIGCONT)


def end(pid: int, by_fault: bool = False) -> None:
    """Ends a process from outside, or as a fault of its own would."""
    if WINDOWS:
        # the status of an access that is not allowed, or the one that Task Manager gives
        with_process(pid, lambda process: kernel32.TerminateProcess(process, 0xC0000005 if by_fault else 1))
    else:
        # macOS keeps a report of every process that ends by a fault
        os.kill(pid, (signal.SIGUSR1 if sys.platform == "darwin" else signal.SIGSEGV) if by_fault else signal.SIGKILL)


def end_softly(pid: int) -> None:
    """Asks a process to end, as `kill` and time limits do. Windows has no such request."""
    end(pid) if WINDOWS else os.kill(pid, signal.SIGTERM)


def interrupt(p: subprocess.Popen) -> None:
    """What Ctrl+C does; on Windows Ctrl+Break, which can be sent to one group of processes."""
    p.send_signal(signal.CTRL_BREAK_EVENT if WINDOWS else signal.SIGINT)


def measured(command: list[str], seconds: float, stdout, stderr, env: dict[str, str] | None = None) -> tuple[int, float, float, int]:
    """Windows only: exit status, seconds, seconds of work, and the most memory in KiB of any process of the program. -1 when it had
    to be ended, -2 when it left a process behind. A run too short to be looked at counts what it asked for, used or not."""
    job, began = kernel32.CreateJobObjectW(None, None), time.monotonic()
    p = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr, env=env, creationflags=CREATE_SUSPENDED)
    kernel32.AssignProcessToJobObject(job, int(p._handle))
    ntdll.NtResumeProcess(int(p._handle))
    # the peak of a process can be asked for as long as somebody has a handle on it, also after its end
    known, listed = {}, (ctypes.c_uint64 * 64)()
    while True:
        kernel32.QueryInformationJobObject(job, 3, listed, 512, None)
        for pid in listed[1 : 1 + (listed[0] >> 32)]:
            if pid not in known:
                known[pid] = kernel32.OpenProcess(ALL_ACCESS, False, pid)
        try:
            code = p.wait(0.002)
            break
        except subprocess.TimeoutExpired:
            if time.monotonic() - began > seconds:
                kernel32.TerminateJobObject(job, 1)
                p.wait()
                code = -1
                break
    took = time.monotonic() - began
    account, limits = (ctypes.c_uint64 * 6)(), (ctypes.c_uint64 * 18)()
    for _ in range(100):
        kernel32.QueryInformationJobObject(job, 1, account, 48, None)
        left = account[5] & 0xFFFFFFFF
        if not left:
            break
        time.sleep(0.01)
    kernel32.QueryInformationJobObject(job, 9, limits, 144, None)
    if left:
        kernel32.TerminateJobObject(job, 1)
        code = -2
    kernel32.CloseHandle(job)
    peaks = []
    for process in filter(None, known.values()):
        counters = (ctypes.c_uint64 * 9)(72)
        if kernel32.K32GetProcessMemoryInfo(process, counters, 72):
            peaks.append(counters[1])
        kernel32.CloseHandle(process)
    # the program and the process that reads for it
    most = max(peaks) if len(peaks) > 1 else limits[17]
    return code, took, (account[0] + account[1]) / 1e7, most // 1024
