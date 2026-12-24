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


def chosen_name() -> str:
    """The name you want AGX to call you (`agx name ...`, AGX_NAME in config.env), or "". Read every time, so a change
    shows without a restart."""
    from agx_env.core.config import read_config_env
    return _clean_name(read_config_env().get("AGX_NAME") or os.environ.get("AGX_NAME"))


def _clean_name(raw) -> str:
    return " ".join("".join(c if c.isprintable() else " " for c in str(raw or "")).split())[:32].strip()


def choose_name(name) -> str:
    """Keeps the name in config.env; an empty one goes back to the account's. What is now chosen."""
    from agx_env.core.config import set_config_env_value
    set_config_env_value("AGX_NAME", _clean_name(name))
    return chosen_name()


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


def uptime_seconds() -> int:
    """Return host uptime in whole seconds across Windows and Linux."""
    if sys.platform == "win32":
        try:
            import ctypes
            return int(ctypes.windll.kernel32.GetTickCount64() // 1000)
        except Exception:
            return 0
    try:
        with open("/proc/uptime", encoding="utf-8") as fh:
            first = (fh.read().split() or ["0"])[0]
            return int(float(first))
    except OSError:
        return 0


def top_processes(limit: int = 10) -> list[dict[str, Any]]:
    """Return top running processes cross-platform without requiring POSIX `ps` on Windows."""
    import subprocess

    lim = max(1, min(50, int(limit or 10)))
    try:
        import psutil  # type: ignore[import-not-found]
        rows = []
        for proc in psutil.process_iter(["pid", "name", "cpu_percent", "memory_percent"]):
            info = proc.info
            rows.append({
                "pid": int(info.get("pid") or 0),
                "name": str(info.get("name") or "")[:32],
                "cpu": float(info.get("cpu_percent") or 0.0),
                "mem": round(float(info.get("memory_percent") or 0.0), 1),
            })
        rows.sort(key=lambda r: (-r["cpu"], -r["mem"]))
        return rows[:lim]
    except Exception:
        pass

    if sys.platform == "win32":
        try:
            from agx_env.platforms.process import popen_kwargs
            ps = shutil.which("pwsh") or shutil.which("powershell")
            if ps:
                cmd = [
                    ps, "-NoProfile", "-Command",
                    f"Get-Process | Sort-Object CPU -Descending | Select-Object -First {lim} Id,ProcessName,CPU,WorkingSet64 | ConvertTo-Json -Compress",
                ]
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=4.0, **popen_kwargs(hide_window=True))
                if r.returncode == 0 and r.stdout.strip():
                    import json
                    raw = json.loads(r.stdout)
                    items = raw if isinstance(raw, list) else [raw]
                    return [
                        {
                            "pid": int(it.get("Id") or 0),
                            "name": str(it.get("ProcessName") or "")[:32],
                            "cpu": round(float(it.get("CPU") or 0.0), 1),
                            "mem": round(float(it.get("WorkingSet64") or 0) / (1024 * 1024), 1),
                        }
                        for it in items
                    ][:lim]
        except Exception:
            pass
        return []

    if shutil.which("ps"):
        try:
            out = subprocess.run(["ps", "-eo", "pid,comm,%cpu,%mem", "--sort=-%cpu"], capture_output=True, text=True, timeout=2.0).stdout
            procs = []
            for line in out.splitlines()[1:lim + 1]:
                parts = line.split(None, 3)
                if len(parts) == 4:
                    procs.append({"pid": int(parts[0]), "name": parts[1], "cpu": float(parts[2]), "mem": float(parts[3])})
            return procs
        except Exception:
            pass
    return []


def network_interfaces() -> list[dict[str, Any]]:
    """Return active non-loopback interface addresses cleanly across Linux and Windows."""
    import subprocess

    try:
        import psutil  # type: ignore[import-not-found]
        out = []
        for iface, addrs in psutil.net_if_addrs().items():
            if iface.lower() in ("lo", "loopback pseudo-interface 1"):
                continue
            ips = [a.address for a in addrs if getattr(a, "family", None) in (socket.AF_INET, socket.AF_INET6)]
            if ips:
                out.append({"iface": iface, "state": "UP", "addrs": ips[:4]})
        if out:
            return out
    except Exception:
        pass

    if sys.platform != "win32" and shutil.which("ip"):
        try:
            res = subprocess.run(["ip", "-brief", "addr"], capture_output=True, text=True, timeout=2.0).stdout
            out = []
            for line in res.splitlines():
                parts = line.split()
                if parts and parts[0] != "lo":
                    out.append({"iface": parts[0], "state": parts[1] if len(parts) > 1 else "", "addrs": parts[2:]})
            return out
        except Exception:
            pass

    try:
        host = socket.gethostname()
        addrs = list(dict.fromkeys(socket.gethostbyname_ex(host)[2]))
        if addrs:
            return [{"iface": "host", "state": "UP", "addrs": addrs[:4]}]
    except Exception:
        pass
    return []
