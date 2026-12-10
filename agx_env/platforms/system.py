"""Cross-platform user identity, memory, CPU load, disk, idle time, and active app queries."""

from __future__ import annotations

import getpass
import os
import shutil
import socket
import sys
from typing import Any


def current_user() -> str:
    """Return active OS username cleanly across POSIX and Windows (zero pwd import)."""
    for env_key in ("USER", "USERNAME", "LOGNAME"):
        val = (os.environ.get(env_key) or "").strip()
        if val:
            return val
    try:
        return getpass.getuser() or "agx"
    except Exception:
        return "agx"


def hostname() -> str:
    try:
        return socket.gethostname() or "localhost"
    except Exception:
        return "localhost"


def memory_info() -> dict[str, Any]:
    """Return RAM total_mb, available_mb, used_mb, used_pct across Linux and Windows."""
    if sys.platform == "win32":
        try:
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_uint32),
                    ("dwMemoryLoad", ctypes.c_uint32),
                    ("ullTotalPhys", ctypes.c_uint64),
                    ("ullAvailPhys", ctypes.c_uint64),
                    ("ullTotalPageFile", ctypes.c_uint64),
                    ("ullAvailPageFile", ctypes.c_uint64),
                    ("ullTotalVirtual", ctypes.c_uint64),
                    ("ullAvailVirtual", ctypes.c_uint64),
                    ("ullAvailExtendedVirtual", ctypes.c_uint64),
                ]

            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                total_mb = round(stat.ullTotalPhys / (1024 * 1024), 1)
                avail_mb = round(stat.ullAvailPhys / (1024 * 1024), 1)
                used_mb = round(max(0.0, total_mb - avail_mb), 1)
                return {
                    "total_mb": total_mb,
                    "available_mb": avail_mb,
                    "used_mb": used_mb,
                    "used_pct": int(stat.dwMemoryLoad),
                }
        except Exception:
            pass
        return {}

    try:
        vals: dict[str, int] = {}
        with open("/proc/meminfo", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if ":" not in line:
                    continue
                k, _, rest = line.partition(":")
                tok = rest.strip().split()
                if tok and tok[0].isdigit():
                    vals[k.strip()] = int(tok[0])  # kB
        total_kb = vals.get("MemTotal", 0)
        avail_kb = vals.get("MemAvailable", vals.get("MemFree", 0))
        if total_kb > 0:
            used_kb = max(0, total_kb - avail_kb)
            return {
                "total_mb": round(total_kb / 1024.0, 1),
                "available_mb": round(avail_kb / 1024.0, 1),
                "used_mb": round(used_kb / 1024.0, 1),
                "used_pct": round((used_kb / total_kb) * 100.0, 1),
            }
    except OSError:
        pass
    return {}


def cpu_load() -> dict[str, Any]:
    """Return CPU core count and load averages (POSIX) safely."""
    cores = os.cpu_count() or 1
    out: dict[str, Any] = {"cores": cores, "load_1m": None, "load_5m": None, "load_15m": None}
    if hasattr(os, "getloadavg"):
        try:
            l1, l5, l15 = os.getloadavg()
            out.update({"load_1m": round(l1, 2), "load_5m": round(l5, 2), "load_15m": round(l15, 2)})
        except OSError:
            pass
    return out


def disk_usage(path: str | None = None) -> dict[str, Any]:
    """Return disk space statistics in GB for the requested or current directory."""
    target = path or os.getcwd()
    try:
        usage = shutil.disk_usage(target)
        return {
            "path": os.path.abspath(target),
            "total_gb": round(usage.total / (1024 ** 3), 2),
            "used_gb": round(usage.used / (1024 ** 3), 2),
            "free_gb": round(usage.free / (1024 ** 3), 2),
            "used_pct": round((usage.used / max(1, usage.total)) * 100.0, 1),
        }
    except OSError:
        return {}


def idle_seconds() -> float | None:
    """Return user idle seconds via GetLastInputInfo on Windows, or None when unsupported."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes

        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint32), ("dwTime", ctypes.c_uint32)]

        lii = LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
            tick = ctypes.windll.kernel32.GetTickCount()
            return max(0.0, ((tick - lii.dwTime) & 0xFFFFFFFF) / 1000.0)
    except Exception:
        pass
    return None
