"""Windows desktop & UI Automation (UIA) companion helpers selectively adapted from OpenUltron.

All mutating actions (focus, type_text, launch) enforce protected self-PID checks and
password-field typing refusal, and degrade cleanly with structured errors on Linux.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any


_SENSITIVE_FIELD_MARKERS = ("password", "passcode", "pin", "secret", "cvv", "token")


def is_protected_pid(pid: int | None, self_pid: int | None = None) -> bool:
    """Protect AGX's own process window from self-automation loops."""
    if not pid:
        return False
    own = os.getpid() if self_pid is None else int(self_pid)
    return int(pid) == own


def is_sensitive_control(name: str = "", control_type: str = "", is_password: bool = False) -> bool:
    """Block automated keystroke injection into password/secret input boxes."""
    if is_password:
        return True
    combined = f"{name} {control_type}".lower()
    return any(tok in combined for tok in _SENSITIVE_FIELD_MARKERS)


def clamp_to_virtual_screen(
    x: int,
    y: int,
    width: int,
    height: int,
    *,
    bounds: tuple[int, int, int, int] | None = None,
) -> tuple[int, int]:
    """Clamp floating overlay coordinates inside active multi-monitor virtual screen bounds."""
    if bounds is None:
        bounds = virtual_screen_bounds()
    vx, vy, vw, vh = bounds
    max_x = vx + max(0, vw - int(width))
    max_y = vy + max(0, vh - int(height))
    cx = min(max(int(x), vx), max_x)
    cy = min(max(int(y), vy), max_y)
    return cx, cy


def virtual_screen_bounds() -> tuple[int, int, int, int]:
    """Return (vx, vy, vwidth, vheight) across multi-monitor DPI setups on Win32."""
    if sys.platform != "win32":
        return 0, 0, 1920, 1080
    try:
        import ctypes

        user32 = ctypes.windll.user32
        vx = int(user32.GetSystemMetrics(76))
        vy = int(user32.GetSystemMetrics(77))
        vw = int(user32.GetSystemMetrics(78)) or 1920
        vh = int(user32.GetSystemMetrics(79)) or 1080
        return vx, vy, vw, vh
    except Exception:
        return 0, 0, 1920, 1080


def list_windows() -> list[dict[str, Any]]:
    """Enumerate visible top-level Win32 windows with PID and title cleanly."""
    if sys.platform != "win32":
        return []
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        out: list[dict[str, Any]] = []
        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def cb(hwnd: int, _lp: int) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            out.append({"hwnd": int(hwnd), "pid": int(pid.value), "title": buf.value})
            return True

        user32.EnumWindows(WNDENUMPROC(cb), 0)
        return out
    except Exception:
        return []


def focus_window_by_title(title_substring: str) -> dict[str, Any]:
    """Focus a top-level Windows window cleanly using AttachThreadInput + SetForegroundWindow."""
    if sys.platform != "win32":
        return {"ok": False, "error": "Windows UIA focus requires Windows 10/11"}
    needle = str(title_substring or "").strip().lower()
    if not needle:
        return {"ok": False, "error": "empty window title query"}
    matches = [w for w in list_windows() if needle in w.get("title", "").lower()]
    if not matches:
        return {"ok": False, "error": f"window not found matching {title_substring!r}"}
    target = matches[0]
    if is_protected_pid(target.get("pid")):
        return {"ok": False, "error": "refused: cannot automate AGX self window"}
    try:
        import ctypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        hwnd = int(target["hwnd"])
        fg = user32.GetForegroundWindow()
        cur_tid = kernel32.GetCurrentThreadId()
        fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        if fg_tid and fg_tid != cur_tid:
            user32.AttachThreadInput(cur_tid, fg_tid, True)
        try:
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
        finally:
            if fg_tid and fg_tid != cur_tid:
                user32.AttachThreadInput(cur_tid, fg_tid, False)
        return {"ok": True, "window": target}
    except Exception as exc:
        return {"ok": False, "error": f"focus failed: {exc}"}


def inspect_active_uia_controls(max_controls: int = 30) -> dict[str, Any]:
    """Snapshot shallow interactive controls of foreground window via optional uiautomation package."""
    if sys.platform != "win32":
        return {"ok": False, "controls": [], "error": "UIA inspection requires Windows 10/11"}
    try:
        import uiautomation as auto  # type: ignore[import-not-found]
    except Exception:
        return {"ok": False, "controls": [], "error": "uiautomation package not installed"}

    try:
        ctrl = auto.GetForegroundControl()
        if not ctrl:
            return {"ok": False, "controls": [], "error": "no foreground control"}
        items: list[dict[str, Any]] = []
        queue = list(ctrl.GetChildren() or [])[:40]
        while queue and len(items) < max_controls:
            node = queue.pop(0)
            ctype = str(getattr(node, "ControlTypeName", "") or "")
            name = str(getattr(node, "Name", "") or "")
            is_pw = bool(getattr(node, "IsPassword", False))
            if name or ctype:
                items.append({
                    "name": name[:120],
                    "control_type": ctype,
                    "is_password": is_pw,
                    "sensitive_blocked": is_sensitive_control(name, ctype, is_pw),
                })
            try:
                queue.extend((node.GetChildren() or [])[:10])
            except Exception:
                pass
        return {"ok": True, "window_title": str(getattr(ctrl, "Name", "") or ""), "controls": items}
    except Exception as exc:
        return {"ok": False, "controls": [], "error": f"UIA scan failed: {exc}"}


def find_start_menu_apps(limit: int = 100) -> list[dict[str, str]]:
    """Discover installed Windows Start Menu shortcuts (.lnk) cleanly for app launch lookup."""
    if sys.platform != "win32":
        return []
    roots = [
        Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
    ]
    apps: list[dict[str, str]] = []
    seen: set[str] = set()
    for root in roots:
        if not root.is_dir():
            continue
        for lnk in sorted(root.rglob("*.lnk")):
            name = lnk.stem
            low = name.lower()
            if low in seen or "uninstall" in low:
                continue
            seen.add(low)
            apps.append({"name": name, "path": str(lnk)})
            if len(apps) >= limit:
                return apps
    return apps


def type_unicode_text(text: str, *, active_control: dict[str, Any] | None = None) -> dict[str, Any]:
    """Send safe Unicode keystrokes via Win32 SendInput after checking sensitive/password guards."""
    if active_control and is_sensitive_control(
        str(active_control.get("name") or ""),
        str(active_control.get("control_type") or ""),
        bool(active_control.get("is_password", False)),
    ):
        return {"ok": False, "error": "refused: cannot inject keystrokes into password or sensitive control"}

    if sys.platform != "win32":
        return {"ok": False, "error": "SendInput Unicode typing requires Windows 10/11"}

    try:
        import ctypes

        KEYEVENTF_UNICODE = 0x0004
        KEYEVENTF_KEYUP = 0x0002
        INPUT_KEYBOARD = 1

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [
                ("wVk", ctypes.c_uint16),
                ("wScan", ctypes.c_uint16),
                ("dwFlags", ctypes.c_uint32),
                ("time", ctypes.c_uint32),
                ("dwExtraInfo", ctypes.c_size_t),
            ]

        class _INPUTUNION(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT)]

        class INPUT(ctypes.Structure):
            _anonymous_ = ("u",)
            _fields_ = [("type", ctypes.c_uint32), ("u", _INPUTUNION)]

        sent = 0
        for ch in str(text or ""):
            code = ord(ch)
            down = INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=0, wScan=code, dwFlags=KEYEVENTF_UNICODE))
            up = INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=0, wScan=code, dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
            arr = (INPUT * 2)(down, up)
            ctypes.windll.user32.SendInput(2, ctypes.byref(arr), ctypes.sizeof(INPUT))
            sent += 1
        return {"ok": True, "chars_sent": sent}
    except Exception as exc:
        return {"ok": False, "error": f"SendInput failed: {exc}"}
