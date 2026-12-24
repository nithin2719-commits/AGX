"""Cross-platform desktop helpers: screenshots, clipboard, notifications, URL opening."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import webbrowser
from typing import Any

from agx_env.platforms.process import popen_kwargs
from agx_env.platforms.session import session_env


def open_url(url: str) -> tuple[bool, str]:
    """Open an external HTTP/HTTPS URL safely via webbrowser without xdg-open Linux assumptions."""
    target = str(url or "").strip()
    if not (target.startswith("http://") or target.startswith("https://")):
        return False, "only http/https URLs allowed"
    try:
        opened = webbrowser.open(target, new=2)
        return bool(opened), "webbrowser"
    except Exception as exc:
        return False, f"open_url failed: {exc}"


def capture_screenshot(out_path: str) -> tuple[bool, str]:
    """Capture desktop screenshot using native Windows Pillow/mss or Linux grim/scrot/import."""
    dest = os.path.abspath(out_path)
    parent = os.path.dirname(dest)
    if parent:
        os.makedirs(parent, exist_ok=True)

    if sys.platform == "win32":
        try:
            from PIL import ImageGrab  # type: ignore[import-not-found]

            img = ImageGrab.grab(all_screens=True)
            img.save(dest)
            return True, "PIL.ImageGrab"
        except Exception as exc:
            return False, f"Windows screenshot unavailable: {exc}"

    for tool, args in (
        ("grim", [dest]),
        ("scrot", [dest]),
        ("gnome-screenshot", ["-f", dest]),
        ("import", ["-window", "root", dest]),
    ):
        exe = shutil.which(tool)
        if not exe:
            continue
        try:
            r = subprocess.run([exe] + args, capture_output=True, timeout=5.0, env=session_env())
            if r.returncode == 0 and os.path.isfile(dest):
                return True, tool
        except Exception:
            continue
    return False, "no screenshot backend available"


def clipboard_get() -> tuple[bool, str]:
    """Read clipboard text across Windows and Linux."""
    if sys.platform == "win32":
        ps = shutil.which("pwsh") or shutil.which("powershell")
        if ps:
            r = subprocess.run(
                [ps, "-NoProfile", "-Command", "Get-Clipboard"],
                capture_output=True,
                text=True,
                timeout=3.0,
                **popen_kwargs(hide_window=True, new_group=False),
            )
            if r.returncode == 0:
                return True, r.stdout
        return False, "clipboard unavailable"

    for exe, args in (("wl-paste", ["-n"]), ("xclip", ["-o", "-selection", "clipboard"]), ("xsel", ["--clipboard", "--output"])):
        path = shutil.which(exe)
        if not path:
            continue
        try:
            r = subprocess.run([path] + args, capture_output=True, text=True, timeout=2.0, env=session_env())
            if r.returncode == 0:
                return True, r.stdout
        except Exception:
            continue
    return False, "no clipboard tool found"


def clipboard_set(text: str) -> tuple[bool, str]:
    """Write text to system clipboard across Windows and Linux."""
    val = str(text or "")
    if sys.platform == "win32":
        clip = shutil.which("clip") or "clip.exe"
        try:
            r = subprocess.run(
                [clip],
                input=val,
                text=True,
                capture_output=True,
                timeout=3.0,
                **popen_kwargs(hide_window=True, new_group=False),
            )
            if r.returncode == 0:
                return True, "clip.exe"
        except Exception as exc:
            return False, str(exc)
        return False, "clip.exe failed"

    for exe, args in (("wl-copy", []), ("xclip", ["-selection", "clipboard"]), ("xsel", ["--clipboard", "--input"])):
        path = shutil.which(exe)
        if not path:
            continue
        try:
            r = subprocess.run([path] + args, input=val, text=True, capture_output=True, timeout=2.0, env=session_env())
            if r.returncode == 0:
                return True, exe
        except Exception:
            continue
    return False, "no clipboard tool found"


def send_notification(title: str, message: str) -> tuple[bool, str]:
    """Display a desktop toast/notification cleanly across Linux and Windows."""
    clean_title = str(title or "AGX")[:120]
    clean_msg = str(message or "")[:400]
    if sys.platform == "win32":
        ps = shutil.which("pwsh") or shutil.which("powershell")
        if ps:
            script = (
                "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null; "
                "$xml = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02); "
                "$nodes = $xml.GetElementsByTagName('text'); "
                "$nodes.Item(0).AppendChild($xml.CreateTextNode($env:AGX_NOTIFY_TITLE)) > $null; "
                "$nodes.Item(1).AppendChild($xml.CreateTextNode($env:AGX_NOTIFY_BODY)) > $null; "
                "$toast = [Windows.UI.Notifications.ToastNotification]::new($xml); "
                "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('AGX').Show($toast)"
            )
            env = dict(os.environ, AGX_NOTIFY_TITLE=clean_title, AGX_NOTIFY_BODY=clean_msg)
            try:
                r = subprocess.run(
                    [ps, "-NoProfile", "-NonInteractive", "-Command", script],
                    env=env,
                    capture_output=True,
                    timeout=5.0,
                    **popen_kwargs(hide_window=True, new_group=False),
                )
                return r.returncode == 0, "windows-toast"
            except Exception as exc:
                return False, str(exc)
        return False, "PowerShell unavailable"

    exe = shutil.which("notify-send")
    if exe:
        try:
            r = subprocess.run([exe, clean_title, clean_msg], capture_output=True, timeout=3.0, env=session_env())
            return r.returncode == 0, "notify-send"
        except Exception as exc:
            return False, str(exc)
    return False, "notify-send not installed"
