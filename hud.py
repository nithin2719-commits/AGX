#!/usr/bin/env python3
"""Hyprland IPC, Circuit Breaker, and AGX Tactical HUD telemetry.

Combines direct Hyprland UNIX socket IPC (<10 ms queries/dispatches), fail-fast
CircuitBreaker protection, live voice/HUD state broadcasting (/tmp/agx_voice_state*),
and Linux hardware telemetry (/proc, /sys, optional psutil, GPU VRAM).
"""
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from enum import Enum

import providers

STATE_FILE = os.environ.get("AGX_HUD_STATE_FILE", "/tmp/agx_voice_state")
STATE_JSON_FILE = STATE_FILE + ".json"
SOCKET_TIMEOUT = 2.0

APP_ALIASES = {
    "browser": ["google-chrome", "chrome", "chromium", "zen", "firefox", "brave"],
    "chrome": ["google-chrome", "chromium", "chrome"],
    "zen": ["zen"],
    "firefox": ["firefox"],
    "terminal": ["kitty", "alacritty", "foot", "wezterm", "ghostty"],
    "kitty": ["kitty"],
    "vscode": ["code", "codium"],
    "code": ["code", "codium"],
    "editor": ["code", "codium", "nvim"],
    "files": ["thunar", "nautilus", "dolphin", "yazi", "pcmanfm"],
    "music": ["spotify", "rhythmbox", "vlc"],
    "spotify": ["spotify"],
    "discord": ["discord", "vesktop"],
}

_ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]+$")
_VALID_VOICE_STATES = {
    "idle", "connecting", "listening", "speech_detected", "transcribing",
    "thinking", "speaking", "interrupted", "recovering", "error",
    "closed", "offline", "starting",
}
_TRACE_LOCK = threading.Lock()
_RECENT_TRACES = []


# ------------------------------------------------------------------ Circuit Breaker
class CircuitState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitOpenError(RuntimeError):
    """Raised instead of calling an external backend whose circuit is open."""

    def __init__(self, name, retry_after):
        self.name = name
        self.retry_after = float(retry_after)
        super().__init__(f"circuit '{name}' is open; retry in {retry_after:.0f}s")


class CircuitBreaker:
    """Fail-fast breaker for local/remote model, STT, or TTS endpoints."""

    def __init__(self, name, failure_threshold=2, recovery_timeout=30.0, clock=time.monotonic):
        if failure_threshold < 1:
            raise ValueError("failure_threshold must be >= 1")
        if recovery_timeout < 0:
            raise ValueError("recovery_timeout must be >= 0")
        self.name = name
        self.failure_threshold = int(failure_threshold)
        self.recovery_timeout = float(recovery_timeout)
        self._clock = clock
        self._lock = threading.Lock()
        self._state = CircuitState.CLOSED
        self._failures = 0
        self._opened_at = 0.0
        self._probe_in_flight = False

    def _current_state(self):
        if self._state == CircuitState.OPEN:
            if (self._clock() - self._opened_at) >= self.recovery_timeout:
                self._state = CircuitState.HALF_OPEN
                self._probe_in_flight = False
        return self._state

    @property
    def state(self):
        with self._lock:
            return self._current_state()

    def retry_after(self):
        with self._lock:
            if self._current_state() != CircuitState.OPEN:
                return 0.0
            return max(0.0, self._opened_at + self.recovery_timeout - self._clock())

    def allow(self):
        """Raise CircuitOpenError if calls should fail fast right now."""
        with self._lock:
            st = self._current_state()
            if st == CircuitState.OPEN:
                raise CircuitOpenError(self.name, max(0.0, self._opened_at + self.recovery_timeout - self._clock()))
            if st == CircuitState.HALF_OPEN:
                if self._probe_in_flight:
                    raise CircuitOpenError(self.name, 1.0)
                self._probe_in_flight = True

    def record_success(self):
        with self._lock:
            self._state = CircuitState.CLOSED
            self._failures = 0
            self._probe_in_flight = False

    def record_failure(self):
        with self._lock:
            self._probe_in_flight = False
            if self._state == CircuitState.HALF_OPEN:
                self._state = CircuitState.OPEN
                self._opened_at = self._clock()
                return
            self._failures += 1
            if self._failures >= self.failure_threshold:
                self._state = CircuitState.OPEN
                self._opened_at = self._clock()

    def call(self, fn, *args, **kwargs):
        self.allow()
        try:
            out = fn(*args, **kwargs)
        except Exception:
            self.record_failure()
            raise
        self.record_success()
        return out


# ------------------------------------------------------------------ Hyprland UNIX Socket IPC
class HyprError(RuntimeError):
    pass


def hypr_socket_path():
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if not sig or not runtime:
        raise HyprError("not inside a Hyprland session")
    path = os.path.join(runtime, "hypr", sig, ".socket.sock")
    if not os.path.exists(path):
        raise HyprError("Hyprland socket not found")
    return path


def hypr_request(command):
    """Send raw command over Hyprland UNIX socket (sub-10 ms)."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(SOCKET_TIMEOUT)
            s.connect(hypr_socket_path())
            s.sendall(command.encode("utf-8"))
            chunks = []
            while True:
                data = s.recv(65536)
                if not data:
                    break
                chunks.append(data)
        return b"".join(chunks).decode("utf-8", "replace")
    except (OSError, socket.timeout) as e:
        raise HyprError(f"Hyprland socket error: {e}") from e


def hypr_query(name):
    """Run JSON query on Hyprland socket (`clients`, `activewindow`, `workspaces`, `cursorpos`), with hyprctl fallback."""
    try:
        raw = hypr_request(f"j/{name}")
        return json.loads(raw)
    except HyprError:
        if not shutil.which("hyprctl"):
            raise
        r = subprocess.run(["hyprctl", name, "-j"], capture_output=True, text=True, timeout=3)
        if r.returncode != 0:
            raise HyprError((r.stderr or r.stdout or "hyprctl failed").strip()[:160])
        return json.loads(r.stdout or "{}")


def hypr_dispatch(*args):
    """Dispatch a Hyprland command directly or via hyprctl fallback."""
    cmd = " ".join(str(a) for a in args)
    try:
        reply = hypr_request(f"dispatch {cmd}").strip()
        if reply != "ok":
            raise HyprError((reply.splitlines()[0] if reply else "no reply")[:160])
        return True
    except HyprError:
        if not shutil.which("hyprctl"):
            raise
        r = subprocess.run(["hyprctl", "dispatch", *[str(a) for a in args]], capture_output=True, text=True, timeout=3)
        if r.returncode != 0:
            raise HyprError((r.stderr or r.stdout or "dispatch failed").strip()[:160])
        return True


def expand_app_aliases(name):
    key = re.sub(r"\s+", " ", (name or "").strip().lower())
    key = re.sub(r"^(?:the|my)\s+", "", key)
    key = re.sub(r"\s+(?:window|app)$", "", key)
    return APP_ALIASES.get(key, [key] if key else [])


def find_window(name, windows=None):
    """Resolve spoken/text app name, class, title, or address against Hyprland clients."""
    clients = windows if windows is not None else hypr_query("clients")
    raw = (name or "").strip()
    if not raw:
        return next((w for w in clients if w.get("focusHistoryID") == 0), clients[0] if clients else None)
    low = raw.lower()
    if _ADDRESS_RE.match(raw):
        for w in clients:
            if (w.get("address") or "").lower() == low:
                return w
    aliases = expand_app_aliases(raw)
    by_class = [w for w in clients if any(a in (w.get("class") or "").lower() for a in aliases)]
    if by_class:
        by_class.sort(key=lambda w: w.get("focusHistoryID", 99))
        return by_class[0]
    by_title = [w for w in clients if low in (w.get("title") or "").lower()]
    if by_title:
        by_title.sort(key=lambda w: w.get("focusHistoryID", 99))
        return by_title[0]
    return None


# ------------------------------------------------------------------ HUD State & Telemetry
_VOICE_STATE = {"state": "idle", "detail": "", "level": 0.0, "at": 0.0}
_VOICE_LOCK = threading.Lock()


def set_voice_state(state, detail="", level=0.0):
    """Update live voice HUD state and mirror atomically for Waybar / external listeners."""
    st = str(state or "idle").lower()
    if st not in _VALID_VOICE_STATES:
        st = "idle"
    payload = {
        "state": st,
        "detail": str(detail or "")[:140],
        "level": round(max(0.0, min(1.0, float(level or 0.0))), 3),
        "at": time.time(),
    }
    with _VOICE_LOCK:
        _VOICE_STATE.update(payload)
    try:
        tmp_txt = STATE_FILE + ".tmp"
        with open(tmp_txt, "w", encoding="utf-8") as f:
            f.write(st + "\n")
        os.replace(tmp_txt, STATE_FILE)
        tmp_js = STATE_JSON_FILE + ".tmp"
        with open(tmp_js, "w", encoding="utf-8") as f:
            json.dump(payload, f)
        os.replace(tmp_js, STATE_JSON_FILE)
    except OSError:
        pass
    return dict(payload)


def get_voice_state():
    with _VOICE_LOCK:
        if _VOICE_STATE["at"] > 0:
            return dict(_VOICE_STATE)
    try:
        with open(STATE_JSON_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return dict(_VOICE_STATE)


def record_trace(name, ok=True, ms=0.0, detail=""):
    """Keep a tiny circular execution telemetry log (Langfuse-style local span buffer)."""
    with _TRACE_LOCK:
        _RECENT_TRACES.append({
            "name": str(name)[:60],
            "ok": bool(ok),
            "ms": round(float(ms), 1),
            "detail": str(detail)[:120],
            "at": time.time(),
        })
        if len(_RECENT_TRACES) > 40:
            del _RECENT_TRACES[:-40]


def recent_traces(limit=12):
    with _TRACE_LOCK:
        return list(_RECENT_TRACES[-limit:])[::-1]


def _sys_metrics():
    """Collect CPU/memory/disk/temp/battery cleanly via psutil if installed or Linux /proc + /sys."""
    out = {}
    try:
        import psutil  # type: ignore
        out["cpu_pct"] = psutil.cpu_percent(interval=None)
        vm = psutil.virtual_memory()
        out["mem_pct"] = vm.percent
        out["mem_used_gb"] = round(vm.used / (1024 ** 3), 2)
        out["mem_total_gb"] = round(vm.total / (1024 ** 3), 2)
    except Exception:
        try:
            l1, _, _ = os.getloadavg()
            cores = os.cpu_count() or 1
            out["cpu_pct"] = round(min(100.0, (l1 / cores) * 100.0), 1)
        except OSError:
            pass
        try:
            mem = {}
            with open("/proc/meminfo", encoding="utf-8") as f:
                for line in f:
                    k, _, v = line.partition(":")
                    m = re.search(r"\d+", v)
                    if m:
                        mem[k] = int(m.group())
            tot = mem.get("MemTotal", 0)
            avail = mem.get("MemAvailable", mem.get("MemFree", 0))
            if tot > 0:
                used = tot - avail
                out["mem_pct"] = round(used / tot * 100.0, 1)
                out["mem_used_gb"] = round(used / (1024 ** 2), 2)
                out["mem_total_gb"] = round(tot / (1024 ** 2), 2)
        except OSError:
            pass
    try:
        du = shutil.disk_usage(os.path.expanduser("~"))
        out["disk_pct"] = round(du.used / du.total * 100.0, 1) if du.total else 0.0
    except OSError:
        pass
    try:
        for base in ("/sys/class/power_supply/BAT0", "/sys/class/power_supply/BAT1"):
            cap = os.path.join(base, "capacity")
            if os.path.isfile(cap):
                with open(cap, encoding="utf-8") as cf:
                    out["battery"] = int(cf.read().strip())
                st_f = os.path.join(base, "status")
                if os.path.isfile(st_f):
                    with open(st_f, encoding="utf-8") as sf:
                        out["power_status"] = sf.read().strip()
                else:
                    out["power_status"] = ""
                break
    except Exception:
        pass
    return out


def snapshot():
    """Full live AGX Tactical HUD snapshot (voice state, Hyprland window, GPU, system metrics, runtimes)."""
    win = None
    win_count = 0
    try:
        aw = hypr_query("activewindow")
        if isinstance(aw, dict) and aw.get("title"):
            win = {"title": aw.get("title", "")[:80], "class": aw.get("class", ""), "address": aw.get("address", "")}
        cls = hypr_query("clients")
        if isinstance(cls, list):
            win_count = len(cls)
    except Exception:
        pass

    ext_ok = False
    try:
        import browser
        ext_ok = browser.ext_connected_local() if hasattr(browser, "ext_connected_local") else browser.ext_connected()
    except Exception:
        pass

    gpu = None
    try:
        gpu = providers.gpu_stats()
    except Exception:
        pass

    return {
        "ok": True,
        "voice": get_voice_state(),
        "system": _sys_metrics(),
        "gpu": gpu,
        "hyprland": {
            "active": bool(os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")),
            "window": win,
            "windows": win_count,
        },
        "chrome_ext": ext_ok,
        "runtimes": {
            "ollama": providers.ollama_up() if os.environ.get("AGX_HUD_PROBE_LOCAL") == "1" else None,
            "bwrap": bool(shutil.which("bwrap")),
            "uv": bool(shutil.which("uv")),
            "docker": bool(shutil.which("docker")),
        },
        "traces": recent_traces(10),
    }
