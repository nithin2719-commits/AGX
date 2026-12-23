"""Cross-platform OS, Linux distro, Windows version, and runtime detection."""

from __future__ import annotations

import os
import platform
import shutil
import sys
from typing import Any

from agx_env.platforms.session import session_env


def parse_os_release(path: str = "/etc/os-release") -> dict[str, str]:
    """Parse /etc/os-release cleanly without executing shell."""
    out: dict[str, str] = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                ln = line.strip()
                if not ln or ln.startswith("#") or "=" not in ln:
                    continue
                k, _, v = ln.partition("=")
                out[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


def detect_linux_distro(os_release_path: str = "/etc/os-release") -> dict[str, str]:
    info = parse_os_release(os_release_path)
    did = info.get("ID", "").lower()
    like = info.get("ID_LIKE", "").lower()
    if did == "arch" or "arch" in like:
        family = "arch"
    elif did == "ubuntu":
        family = "ubuntu"
    elif did == "debian" or "debian" in like:
        family = "debian"
    else:
        family = did or "linux"
    return {
        "id": did or "linux",
        "family": family,
        "version_id": info.get("VERSION_ID", ""),
        "pretty_name": info.get("PRETTY_NAME", platform.platform()),
    }


def detect_windows_version() -> dict[str, Any]:
    ver = platform.version()
    rel = platform.release()
    build = 0
    if sys.platform == "win32":
        try:
            winver = sys.getwindowsversion()  # type: ignore[attr-defined]
            build = int(getattr(winver, "build", 0))
            rel = "11" if build >= 22000 else ("10" if winver.major >= 10 else rel)
        except Exception:
            pass
    return {"release": str(rel), "version": ver, "build": build}


def detect_desktop_environment() -> str:
    if sys.platform == "win32" or os.name == "nt":
        return "win32"
    env = session_env()                     # the dashboard starts before the desktop does
    if env.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return "hyprland"
    if env.get("WAYLAND_DISPLAY"):
        return "wayland"
    if env.get("DISPLAY"):
        return "x11"
    return "headless"


def has_systemd() -> bool:
    if sys.platform.startswith("linux"):
        return os.path.isdir("/run/systemd/system")
    return False


def is_wsl() -> bool:
    if not sys.platform.startswith("linux"):
        return False
    if os.environ.get("WSL_DISTRO_NAME") or os.environ.get("WSL_INTEROP"):
        return True
    try:
        with open("/proc/version", encoding="utf-8", errors="replace") as fh:
            return "microsoft" in fh.read().lower()
    except OSError:
        return False


def platform_info() -> dict[str, Any]:
    """Return accurate platform, OS/distro, init, desktop, and binary capability metadata."""
    is_win = sys.platform == "win32" or os.name == "nt"
    is_linux = sys.platform.startswith("linux")
    distro = detect_linux_distro() if is_linux else {}
    win_info = detect_windows_version() if is_win else {}
    os_name = "windows" if is_win else (distro.get("family") or sys.platform)

    bins = {
        "python3": bool(shutil.which("python3") or sys.executable),
        "ollama": bool(shutil.which("ollama")),
        "nvidia_smi": bool(shutil.which("nvidia-smi")),
        "docker": bool(shutil.which("docker")),
        "podman": bool(shutil.which("podman")),
        "bwrap": bool(shutil.which("bwrap")),
        "chromium": bool(
            shutil.which("chromium")
            or shutil.which("chromium-browser")
            or shutil.which("google-chrome")
        ),
        "ffmpeg": bool(shutil.which("ffmpeg")),
        "pw_record": bool(shutil.which("pw-record")),
        "arecord": bool(shutil.which("arecord")),
        "powershell": bool(shutil.which("pwsh") or shutil.which("powershell")),
    }
    return {
        "platform": sys.platform,
        "os": os_name,
        "arch": platform.machine().lower(),
        "python": platform.python_version(),
        "is_windows": is_win,
        "is_linux": is_linux,
        "is_wsl": is_wsl(),
        "distro": distro,
        "windows": win_info,
        "desktop": detect_desktop_environment(),
        "systemd": has_systemd(),
        "binaries": bins,
    }
