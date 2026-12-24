"""Cross-platform path resolution and drive-safe filesystem containment for AGX 4.0."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path


def repo_root() -> str:
    """Return the root directory of the AGX installation/checkout."""
    env = (os.environ.get("AGX_HOME") or "").strip()
    if env:
        return str(Path(env).expanduser().resolve())
    return home()


def code_dir() -> str:
    """Where the modules are: src/ in a checkout, site-packages when AGX was installed with pip."""
    return str(Path(__file__).resolve().parent.parent.parent)


def home() -> str:
    """The AGX folder, which holds state/, config.env, web/ and skills/: the one above src/ in a checkout, the folder
    with the modules when AGX was installed with pip."""
    code = Path(code_dir())
    return str(code.parent if code.name == "src" else code)


def temp_dir() -> str:
    """Return an OS-appropriate temporary directory (never hardcoding /tmp)."""
    return tempfile.gettempdir()


def state_dir(base: str | None = None) -> str:
    """Return the writable runtime state directory, honoring AGX_STATE_DIR everywhere."""
    env = (os.environ.get("AGX_STATE_DIR") or "").strip()
    if env:
        p = Path(env).expanduser()
    else:
        anchor = Path(base or repo_root())
        if is_installed_location(anchor):
            p = Path(data_dir()) / "state"
        else:
            p = anchor / "state"
    p.mkdir(parents=True, exist_ok=True)
    return str(p)


def is_installed_location(path: str | Path) -> bool:
    """True for code installed as a package (site-packages / dist-packages) or in a read-only
    location; False for a writable source checkout."""
    s = str(path)
    return "site-packages" in s or "dist-packages" in s or not os.access(s, os.W_OK)


def app_files_dir(base: str | Path) -> str:
    """Where user-edited app files (settings, logs, project list) live: next to the code in a
    source checkout, in the user data directory when AGX runs from an installed package."""
    return data_dir() if is_installed_location(base) else str(base)


def config_dir() -> str:
    """Return the user-level configuration directory (~/.agx or %APPDATA%/AGX)."""
    env = (os.environ.get("AGX_CONFIG_DIR") or "").strip()
    if env:
        p = Path(env).expanduser()
    elif os.name == "nt":
        base = os.environ.get("APPDATA") or os.environ.get("LOCALAPPDATA") or str(Path.home())
        p = Path(base) / "AGX"
    else:
        p = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")) / "agx"
    p.mkdir(parents=True, exist_ok=True)
    return str(p)


def data_dir() -> str:
    """Return persistent user data/models root directory (OS-appropriate)."""
    env = (os.environ.get("AGX_DATA_DIR") or "").strip()
    if env:
        p = Path(env).expanduser()
    elif os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or str(Path.home())
        p = Path(base) / "AGX"
    else:
        p = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")) / "agx"
    p.mkdir(parents=True, exist_ok=True)
    return str(p)


def models_dir(configured: str | None = None) -> str:
    """Return the external local speech/model directory without colliding across OSes."""
    raw = (configured or os.environ.get("AGX_MODELS_DIR") or "").strip()
    if raw:
        return str(Path(raw).expanduser())
    return str(Path(data_dir()) / "models")


def safe_path(path: str, root: str) -> str | None:
    """Resolve `path` strictly within `root`, blocking traversal, escaping symlinks, and cross-drive escapes.

    Returns resolved path string on success, or None if outside `root` (including cross-drive Win32 paths).
    """
    if root is None:
        return None
    try:
        base = os.path.realpath(os.path.expanduser(str(root)))
        raw_p = str(path or "").strip()
        if not raw_p:
            return base
        candidate = os.path.expanduser(raw_p)
        target = candidate if os.path.isabs(candidate) else os.path.join(base, candidate)
        real_target = os.path.realpath(target)
        norm_base = os.path.normcase(base)
        norm_target = os.path.normcase(real_target)
        if os.path.commonpath([norm_base, norm_target]) == norm_base:
            return real_target
    except (OSError, ValueError, TypeError):
        return None
    return None


def is_windows() -> bool:
    return sys.platform == "win32" or os.name == "nt"
