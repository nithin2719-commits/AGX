"""Unified atomic configuration, settings.json, and secret file persistence for AGX 4.0."""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import threading

from . import paths

_CFG_LOCK = threading.RLock()
_SENSITIVE_KEY_RE = re.compile(r"(?:API_KEY|TOKEN|SECRET|PASSWORD|PASSWD)$", re.I)


def restrict_private_permissions(path: str) -> None:
    """Restrict file access to the current user (POSIX chmod 0600, Windows NTFS current-user ACL)."""
    try:
        if os.name == "nt":
            user = os.environ.get("USERNAME") or os.environ.get("USER") or ""
            if user:
                no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                subprocess.run(
                    ["icacls", path, "/inheritance:r", "/grant:r", f"{user}:(R,W)"],
                    capture_output=True,
                    timeout=5,
                    creationflags=no_win,
                )
        else:
            os.chmod(path, 0o600)
    except Exception:
        pass


def atomic_write_text(path: str, text: str, private: bool = False) -> None:
    """Atomically write UTF-8 text via same-directory temp file + os.replace."""
    target = os.path.abspath(path)
    parent = os.path.dirname(target)
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".agx_tmp_", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        if private and os.name != "nt":
            os.chmod(tmp, 0o600)
        os.replace(tmp, target)
        if private:
            restrict_private_permissions(target)
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        raise


def atomic_write_json(path: str, data: object, indent: int = 2, private: bool = False) -> None:
    """Atomically serialize JSON to `path`."""
    atomic_write_text(path, json.dumps(data, indent=indent, ensure_ascii=False) + "\n", private=private)


def read_json(path: str, default: object = None) -> object:
    """Safely read JSON file returning `default` on missing or corrupt files."""
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def read_config_env(config_path: str | None = None) -> dict[str, str]:
    """Parse `config.env` (`export KEY=VALUE` or `KEY=VALUE`) safely without executing shell."""
    target = config_path or os.environ.get("AGX_CONFIG_FILE") or os.path.join(paths.repo_root(), "config.env")
    out: dict[str, str] = {}
    try:
        with open(target, encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return out
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        k, _, v = line.partition("=")
        key = k.strip()
        val = v.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1].replace("'\"'\"'", "'") if val[0] == "'" else val[1:-1]      # as set_config_env_value writes it
        if key:
            out[key] = val
    return out


def set_config_env_value(key: str, value: str, config_path: str | None = None, update_environ: bool = True) -> str:
    """Safely upsert `export KEY='VAL'` into `config.env` with atomic replace and private ACLs."""
    k = str(key or "").strip()
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", k):
        raise ValueError(f"invalid environment variable key: {key!r}")
    v = str(value if value is not None else "").replace("\r", "").replace("\n", "")
    target = config_path or os.environ.get("AGX_CONFIG_FILE") or os.path.join(paths.repo_root(), "config.env")
    with _CFG_LOCK:
        try:
            with open(target, encoding="utf-8", errors="replace") as fh:
                existing = fh.read().splitlines()
        except OSError:
            existing = []
        filtered = [
            ln for ln in existing
            if not re.match(rf"^(?:export\s+)?{re.escape(k)}\s*=", ln.strip())
        ]
        safe_v = v.replace("'", "'\"'\"'")
        if v:
            filtered.append(f"export {k}='{safe_v}'")
        body = "\n".join(filtered).rstrip("\n") + ("\n" if filtered else "")
        atomic_write_text(target, body, private=True)
        if update_environ:
            if v:
                os.environ[k] = v
            else:
                os.environ.pop(k, None)
    return target
