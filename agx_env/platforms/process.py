"""Cross-platform process creation flags, Win32 Job Objects, and tree termination."""

from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from typing import Any


CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_PROCESS_GROUP = 0x00000200


def popen_kwargs(*, hide_window: bool = True, new_group: bool = True) -> dict[str, Any]:
    """Return safe subprocess.Popen kwargs tailored to Windows vs POSIX."""
    if sys.platform == "win32":
        flags = 0
        if hide_window:
            flags |= CREATE_NO_WINDOW
        if new_group:
            flags |= CREATE_NEW_PROCESS_GROUP
        return {"creationflags": flags} if flags else {}
    return {"start_new_session": bool(new_group)} if new_group else {}


def shell_argv(command: str, *, prefer_powershell: bool = True) -> list[str]:
    """Return platform-appropriate non-interactive shell command argv."""
    cmd = str(command or "")
    if sys.platform == "win32":
        if prefer_powershell:
            ps = shutil.which("pwsh") or shutil.which("powershell")
            if ps:
                return [ps, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", cmd]
        comspec = os.environ.get("COMSPEC", "cmd.exe")
        return [comspec, "/d", "/s", "/c", cmd]
    bash = shutil.which("bash") or "/bin/sh"
    return [bash, "-c", cmd]


def kill_tree(proc_or_pid: subprocess.Popen[Any] | int | None, *, timeout: float = 3.0) -> bool:
    """Terminate a process and all its children safely on POSIX and Windows."""
    if proc_or_pid is None:
        return True
    is_proc = hasattr(proc_or_pid, "pid")
    pid = int(proc_or_pid.pid) if is_proc else int(proc_or_pid)  # type: ignore[arg-type]
    if pid <= 0:
        return True

    if sys.platform == "win32":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=max(1.0, float(timeout)),
                **popen_kwargs(hide_window=True, new_group=False),
            )
        except Exception:
            if is_proc:
                try:
                    proc_or_pid.kill()  # type: ignore[union-attr]
                except Exception:
                    pass
        if is_proc:
            try:
                proc_or_pid.wait(timeout=timeout)  # type: ignore[union-attr]
            except Exception:
                pass
        return True

    # POSIX: signal the whole process group only when the target leads its own group and that
    # group is not ours. A process started without new_group (e.g. by a shell's `nohup … &`)
    # shares its starter's group; killpg on it would also kill the caller and its siblings.
    for sig_name, wait_s in (("SIGTERM", min(2.0, timeout)), ("SIGKILL", 1.0)):
        sig = getattr(signal, sig_name, signal.SIGTERM)
        try:
            pgid = os.getpgid(pid)
        except ProcessLookupError:
            return True
        except Exception:
            pgid = None
        try:
            if pgid is not None and pgid == pid and pgid != os.getpgrp():
                os.killpg(pgid, sig)
            else:
                for child in _posix_descendants(pid):
                    try:
                        os.kill(child, sig)
                    except OSError:
                        pass
                os.kill(pid, sig)
        except ProcessLookupError:
            return True
        except Exception:
            pass
        if is_proc:
            try:
                proc_or_pid.wait(timeout=wait_s)  # type: ignore[union-attr]
                return True
            except subprocess.TimeoutExpired:
                continue
            except Exception:
                return True
        elif _wait_pid_exit(pid, wait_s):          # a bare pid gets the same grace period before SIGKILL
            return True
    return True


OUTPUT_MAX = 16_000_000                       # bytes: nobody reads more, and what prints more rarely ends by itself


def collect(proc: subprocess.Popen[bytes], timeout: float, data: bytes = b"", most: int = OUTPUT_MAX) -> tuple[bytes, bytes, str]:
    """What `communicate` does, with a limit: (stdout, stderr, why it was stopped or ""). Without one, a menu whose input is
    over asks again and again, and all of that piles up in AGX's memory: 1.4 GB in a second."""
    pipes = [p for p in (proc.stdout, proc.stderr) if p is not None]
    got = {p: bytearray() for p in pipes}
    over = threading.Event()

    def hear(pipe: Any) -> None:
        try:
            while piece := os.read(pipe.fileno(), 65536):
                got[pipe] += piece
                if len(got[pipe]) > most:
                    over.set()
                    return
        except (OSError, ValueError):
            pass

    def feed() -> None:
        try:
            proc.stdin.write(data)  # type: ignore[union-attr]
            proc.stdin.close()  # type: ignore[union-attr]
        except (OSError, ValueError):
            pass

    ears = [threading.Thread(target=hear, args=(p,), daemon=True) for p in pipes]
    for t in ears + ([threading.Thread(target=feed, daemon=True)] if proc.stdin is not None else []):
        t.start()
    end, ended = time.monotonic() + timeout, False
    while not (ended or over.is_set()) and time.monotonic() < end:
        busy = next((t for t in ears if t.is_alive()), None)
        if busy:
            busy.join(0.05)
            continue
        try:
            proc.wait(max(0.01, end - time.monotonic()))
            ended = True
        except subprocess.TimeoutExpired:
            pass
    why = ""
    if over.is_set():
        why = (f"stopped: it printed more than {most // 1_000_000} MB. A program that asks for input gets none here and may ask "
               "without end: give it the input, or cut its output with `| head`")
    elif not ended:
        why = f"stopped after {timeout:g} s"
    if why:
        kill_tree(proc, timeout=2.0)
        for t in ears:                                         # what it had printed is kept
            t.join(2.0)
    for p, t in zip(pipes, ears):
        if not t.is_alive():
            p.close()
    out, err = (bytes(got.get(p, b"")) for p in (proc.stdout, proc.stderr))
    return out, err, why


def plain(data: bytes) -> str:
    """A program's output as text: any bytes, and one kind of line end."""
    return re.sub(r"\r\n?", "\n", data.decode("utf-8", "replace"))


def _posix_descendants(pid: int) -> list[int]:
    """Children, grandchildren, ... of `pid`, deepest first (Linux /proc; empty elsewhere)."""
    found: list[int] = []
    stack = [pid]
    while stack:
        parent = stack.pop()
        try:
            tasks = os.listdir(f"/proc/{parent}/task")
        except OSError:
            continue
        for tid in tasks:
            try:
                with open(f"/proc/{parent}/task/{tid}/children", encoding="ascii") as fh:
                    kids = [int(k) for k in fh.read().split()]
            except (OSError, ValueError):
                continue
            for kid in kids:
                if kid not in found and kid != os.getpid():
                    found.append(kid)
                    stack.append(kid)
    return list(reversed(found))


def _wait_pid_exit(pid: int, timeout: float) -> bool:
    """Wait for a process we may not be the parent of; an unreaped zombie counts as exited."""
    deadline = time.monotonic() + max(0.0, float(timeout))
    while True:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            pass
        try:
            with open(f"/proc/{pid}/stat", encoding="ascii") as fh:
                if fh.read().rsplit(")", 1)[1].split()[0] == "Z":
                    return True
        except (OSError, IndexError):
            pass
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.05)


class Win32JobObject:
    """Windows Job Object binding child lifetimes cleanly to the parent (no-op on POSIX)."""

    def __init__(self, *, silent_breakaway: bool = True) -> None:
        self._handle: Any = None
        if sys.platform != "win32":
            return
        try:
            import ctypes
            from ctypes import wintypes

            kernel32 = ctypes.windll.kernel32
            job = kernel32.CreateJobObjectW(None, None)
            if not job:
                return

            class IO_COUNTERS(ctypes.Structure):
                _fields_ = [(n, ctypes.c_uint64) for n in (
                    "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                    "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
                )]

            class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("PerProcessUserTimeLimit", ctypes.c_int64),
                    ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD),
                ]

            class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                    ("IoInfo", IO_COUNTERS),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t),
                ]

            JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
            JOB_OBJECT_LIMIT_BREAKAWAY_OK = 0x0800
            JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK = 0x1000
            JobObjectExtendedLimitInformation = 9

            info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            flags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_BREAKAWAY_OK
            if silent_breakaway:
                flags |= JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK
            info.BasicLimitInformation.LimitFlags = flags
            ok = kernel32.SetInformationJobObject(
                job,
                JobObjectExtendedLimitInformation,
                ctypes.byref(info),
                ctypes.sizeof(info),
            )
            if ok:
                self._handle = job
            else:
                kernel32.CloseHandle(job)
        except Exception:
            self._handle = None

    @property
    def active(self) -> bool:
        return bool(self._handle)

    def assign_pid(self, pid: int) -> bool:
        if not self._handle or sys.platform != "win32":
            return False
        try:
            import ctypes

            PROCESS_SET_QUOTA = 0x0100
            PROCESS_TERMINATE = 0x0001
            kernel32 = ctypes.windll.kernel32
            proc = kernel32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, int(pid))
            if not proc:
                return False
            try:
                return bool(kernel32.AssignProcessToJobObject(self._handle, proc))
            finally:
                kernel32.CloseHandle(proc)
        except Exception:
            return False

    def close(self) -> None:
        if self._handle and sys.platform == "win32":
            try:
                import ctypes

                ctypes.windll.kernel32.CloseHandle(self._handle)
            except Exception:
                pass
            self._handle = None
