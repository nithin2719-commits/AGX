"""Desktop floating HUD orb state, single-instance lock, and tray controller (OpenUltron pattern)."""

from __future__ import annotations

import math
import os
import sys
from typing import Any, Callable

from agx_env.core.locks import PidLockFile
from agx_env.core.paths import temp_dir
from agx_env.platforms.windows_uia import clamp_to_virtual_screen


STATE_COLORS: dict[str, str] = {
    "idle": "#4f8cff",
    "listening": "#22d3ee",
    "thinking": "#a78bfa",
    "speaking": "#34d399",
    "error": "#f87171",
    "offline": "#64748b",
}


class DesktopHudInstanceGuard:
    """Single-instance guard using Win32 named mutex on Windows or PidLockFile on Linux."""

    def __init__(self, name: str = "AGXDesktopHudSingleton") -> None:
        self.name = name
        self._mutex: Any = None
        self._pid_lock: PidLockFile | None = None

    def acquire(self) -> bool:
        if sys.platform == "win32":
            try:
                import ctypes

                kernel32 = ctypes.windll.kernel32
                ERROR_ALREADY_EXISTS = 183
                handle = kernel32.CreateMutexW(None, False, f"Local\\{self.name}")
                if not handle:
                    return False
                if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
                    kernel32.CloseHandle(handle)
                    return False
                self._mutex = handle
                return True
            except Exception:
                return True
        lock_file = os.path.join(temp_dir(), f"{self.name}.lock")
        pl = PidLockFile(lock_file, metadata={"component": "desktop_hud"})
        ok, _owner = pl.acquire()
        if ok:
            self._pid_lock = pl
        return ok

    def release(self) -> None:
        if self._mutex and sys.platform == "win32":
            try:
                import ctypes

                ctypes.windll.kernel32.CloseHandle(self._mutex)
            except Exception:
                pass
            self._mutex = None
        if self._pid_lock:
            self._pid_lock.release()
            self._pid_lock = None


def orb_frame_geometry(voice_state: str, tick: float, *, radius: float = 34.0) -> dict[str, Any]:
    """Compute real-time orbital HUD visual parameters purely from active AGX voice state."""
    st = str(voice_state or "idle").lower()
    color = STATE_COLORS.get(st, STATE_COLORS["idle"])
    speed = {"listening": 3.4, "thinking": 4.2, "speaking": 5.0}.get(st, 1.2)
    amp = {"listening": 5.0, "thinking": 3.5, "speaking": 7.5}.get(st, 1.5)
    pulse = radius + amp * math.sin(float(tick) * speed)
    return {
        "state": st,
        "color": color,
        "radius": round(pulse, 2),
        "ring_angle": round((float(tick) * speed * 45.0) % 360.0, 1),
    }


def safe_overlay_position(x: int, y: int, width: int = 340, height: int = 190) -> tuple[int, int]:
    """Clamp desktop orb window coordinates inside visible virtual monitor bounds."""
    return clamp_to_virtual_screen(x, y, width, height)


def create_optional_tray(
    *,
    title: str = "AGX 4.0",
    on_toggle_window: Callable[[], None] | None = None,
    on_quit: Callable[[], None] | None = None,
) -> Any | None:
    """Create optional pystray system tray icon cleanly without failing on headless hosts."""
    try:
        import pystray  # type: ignore[import-not-found]
        from PIL import Image, ImageDraw  # type: ignore[import-not-found]

        img = Image.new("RGBA", (32, 32), (14, 17, 23, 255))
        draw = ImageDraw.Draw(img)
        draw.ellipse((4, 4, 28, 28), fill=(79, 140, 255, 255))
        menu = pystray.Menu(
            pystray.MenuItem("Show / Hide Orb", lambda *_a: on_toggle_window() if on_toggle_window else None),
            pystray.MenuItem("Exit", lambda *_a: on_quit() if on_quit else None),
        )
        icon = pystray.Icon("agx_hud", img, title, menu)
        return icon
    except Exception:
        return None
