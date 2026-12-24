"""Unified lifecycle, resource ownership, graceful shutdown, and truthful health checks."""

from __future__ import annotations

import atexit
import signal
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class SubsystemStatus:
    name: str
    status: str  # "healthy", "degraded", "unavailable"
    detail: str = ""
    checked_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "detail": self.detail,
            "checked_at": self.checked_at,
        }


class LifecycleManager:
    """Tracks owned threads, processes, cleanup hooks, and subsystem health checks."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.stop_event = threading.Event()
        self._cleanups: list[tuple[str, Callable[[], None]]] = []
        self._threads: list[tuple[str, threading.Thread]] = []
        self._health_probes: dict[str, Callable[[], SubsystemStatus | dict[str, Any]]] = {}
        self._shutting_down = False
        self._signals_installed = False

    def register_cleanup(self, name: str, fn: Callable[[], None]) -> None:
        with self._lock:
            self._cleanups.append((str(name or "cleanup"), fn))

    def register_thread(self, name: str, thread: threading.Thread) -> threading.Thread:
        with self._lock:
            self._threads.append((str(name or thread.name), thread))
        return thread

    def register_health_probe(
        self,
        name: str,
        probe: Callable[[], SubsystemStatus | dict[str, Any]],
    ) -> None:
        with self._lock:
            self._health_probes[str(name)] = probe

    def health_report(self) -> dict[str, Any]:
        """Execute registered probes and derive overall status without masking degraded state."""
        with self._lock:
            probes = dict(self._health_probes)
        subsystems: dict[str, dict[str, Any]] = {}
        overall = "healthy"
        for name, probe in probes.items():
            try:
                res = probe()
                if isinstance(res, SubsystemStatus):
                    entry = res.to_dict()
                elif isinstance(res, dict):
                    entry = {
                        "name": name,
                        "status": str(res.get("status") or ("healthy" if res.get("ok") else "unavailable")),
                        "detail": str(res.get("detail") or ""),
                        "checked_at": float(res.get("checked_at") or time.time()),
                    }
                    for extra_k, extra_v in res.items():
                        if extra_k not in entry:
                            entry[extra_k] = extra_v
                else:
                    entry = {"name": name, "status": "degraded", "detail": "invalid probe return"}
            except Exception as exc:
                entry = {"name": name, "status": "unavailable", "detail": f"probe error: {exc}"}
            st = entry["status"]
            if st == "unavailable":
                overall = "unavailable" if overall != "degraded" and not any(v["status"] == "healthy" for v in subsystems.values()) else "degraded"
            elif st == "degraded" and overall == "healthy":
                overall = "degraded"
            subsystems[name] = entry

        if any(v["status"] != "healthy" for v in subsystems.values()) and overall == "healthy":
            overall = "degraded"
        if subsystems and all(v["status"] == "unavailable" for v in subsystems.values()):
            overall = "unavailable"
        return {
            "ok": overall == "healthy",
            "status": overall,
            "shutting_down": self._shutting_down,
            "subsystems": subsystems,
            "ts": time.time(),
        }

    def shutdown(self, timeout_s: float = 5.0) -> list[str]:
        """Signal stop_event, execute cleanup callbacks in LIFO order, and join threads."""
        errors: list[str] = []
        with self._lock:
            self._shutting_down = True
            self.stop_event.set()
            cleanups = list(reversed(self._cleanups))
            threads = list(self._threads)

        for name, fn in cleanups:
            try:
                fn()
            except Exception as exc:
                errors.append(f"cleanup[{name}]: {exc}")

        deadline = time.monotonic() + max(0.1, float(timeout_s))
        for name, th in threads:
            if th is threading.current_thread() or not th.is_alive():
                continue
            rem = max(0.05, deadline - time.monotonic())
            th.join(timeout=rem)
            if th.is_alive():
                errors.append(f"thread[{name}] still alive after {timeout_s}s")
        return errors

    def install_signal_handlers(self) -> None:
        """Install idempotent atexit and SIGINT/SIGTERM shutdown hooks on the main thread."""
        with self._lock:
            if self._signals_installed:
                return
            self._signals_installed = True
        atexit.register(self.shutdown)
        if threading.current_thread() is threading.main_thread():
            for sig_name in ("SIGINT", "SIGTERM"):
                sig = getattr(signal, sig_name, None)
                if sig is None:
                    continue
                prev = signal.getsignal(sig)

                def _handler(signum, frame, _prev=prev):
                    self.shutdown(timeout_s=3.0)
                    if callable(_prev) and _prev not in (signal.SIG_DFL, signal.SIG_IGN):
                        _prev(signum, frame)
                    elif signum == signal.SIGINT:
                        raise KeyboardInterrupt()

                try:
                    signal.signal(sig, _handler)
                except (ValueError, OSError):
                    pass


LIFECYCLE = LifecycleManager()
