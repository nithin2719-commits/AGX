"""Cross-platform file locking and PID liveness helpers for AGX 4.0."""

from __future__ import annotations

import errno
import json
import os
import sys
import time
from types import TracebackType
from typing import Any


def is_pid_alive(pid: int) -> bool:
    """Return True if a local OS process with the given PID exists."""
    try:
        pid_int = int(pid)
    except (TypeError, ValueError):
        return False
    if pid_int <= 0:
        return False

    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            STILL_ACTIVE = 259
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid_int)
            if not handle:
                return False
            try:
                code = wintypes.DWORD()
                if kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                    return code.value == STILL_ACTIVE
                return True
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return False

    try:
        os.kill(pid_int, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError as exc:
        if exc.errno == errno.ESRCH:
            return False
        if exc.errno == errno.EPERM:
            return True
        return False
    return True


class FileLock:
    """Portable exclusive advisory lock (fcntl.flock on POSIX, msvcrt.locking on Windows)."""

    def __init__(self, path: str, timeout: float = 5.0, poll_interval: float = 0.05) -> None:
        self.path = path
        self.timeout = max(0.0, float(timeout))
        self.poll_interval = max(0.01, float(poll_interval))
        self._fd: int | None = None

    def acquire(self) -> bool:
        parent = os.path.dirname(os.path.abspath(self.path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        flags = os.O_CREAT | os.O_RDWR
        fd = os.open(self.path, flags, 0o600)
        deadline = time.monotonic() + self.timeout
        try:
            while True:
                if self._try_lock_fd(fd):
                    self._fd = fd
                    return True
                if time.monotonic() >= deadline:
                    os.close(fd)
                    return False
                time.sleep(self.poll_interval)
        except Exception:
            try:
                os.close(fd)
            except OSError:
                pass
            raise

    @staticmethod
    def _try_lock_fd(fd: int) -> bool:
        if sys.platform == "win32":
            import msvcrt

            try:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                return True
            except OSError:
                return False
        import fcntl

        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN):
                return False
            raise

    def release(self) -> None:
        fd = self._fd
        self._fd = None
        if fd is None:
            return
        try:
            if sys.platform == "win32":
                import msvcrt

                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            try:
                os.close(fd)
            except OSError:
                pass

    def __enter__(self) -> "FileLock":
        if not self.acquire():
            raise TimeoutError(f"timed out waiting for lock: {self.path}")
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.release()


class PidLockFile:
    """PID-backed atomic lock file with stale-owner detection and safe reaping."""

    def __init__(self, path: str, metadata: dict[str, Any] | None = None) -> None:
        self.path = path
        self.metadata = dict(metadata or {})
        self.acquired = False

    def acquire(self) -> tuple[bool, dict[str, Any]]:
        parent = os.path.dirname(os.path.abspath(self.path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        payload = {"pid": os.getpid(), "started_at": time.time(), **self.metadata}
        raw = json.dumps(payload).encode("utf-8")

        for _attempt in range(2):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                try:
                    os.write(fd, raw)
                finally:
                    os.close(fd)
                self.acquired = True
                return True, payload
            except FileExistsError:
                owner = self.read_owner()
                owner_pid = owner.get("pid") if isinstance(owner, dict) else None
                if isinstance(owner_pid, int) and is_pid_alive(owner_pid):
                    return False, owner
                try:
                    os.remove(self.path)
                except FileNotFoundError:
                    continue
                except OSError:
                    return False, owner or {}
        return False, self.read_owner()

    def read_owner(self) -> dict[str, Any]:
        try:
            with open(self.path, "r", encoding="utf-8", errors="replace") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def release(self) -> None:
        if not self.acquired:
            return
        self.acquired = False
        owner = self.read_owner()
        if not owner or owner.get("pid") == os.getpid():
            try:
                os.remove(self.path)
            except FileNotFoundError:
                pass
            except OSError:
                pass

    def __enter__(self) -> "PidLockFile":
        ok, owner = self.acquire()
        if not ok:
            raise BlockingIOError(f"lock held by PID {owner.get('pid')}: {self.path}")
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.release()
