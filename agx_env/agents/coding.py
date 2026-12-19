"""Autonomous coding helpers: multi-file checkpoints, large output spills, and project discovery."""

from __future__ import annotations

import hashlib
import os
import subprocess
import time
import uuid
from typing import Any

from agx_env.core.config import atomic_write_json, atomic_write_text, read_json
from agx_env.core.paths import safe_path, state_dir


_EXT_LANG_MAP = {
    ".py": "Python",
    ".js": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".jsx": "JavaScript",
    ".rs": "Rust",
    ".go": "Go",
    ".c": "C",
    ".cpp": "C++",
    ".h": "C/C++ Header",
    ".sh": "Shell",
    ".ps1": "PowerShell",
    ".html": "HTML",
    ".css": "CSS",
    ".md": "Markdown",
    ".json": "JSON",
    ".toml": "TOML",
    ".yml": "YAML",
    ".yaml": "YAML",
}

_SENSITIVE_FILENAMES = frozenset({".env", "config.env", "id_rsa", "id_ed25519", ".npmrc", ".pypirc"})
_IGNORE_DIRS = frozenset({".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", "dist", "build", "state"})


class CodingCheckpointManager:
    """Multi-file shadow restore points with diff summaries and atomic rollback."""

    def __init__(self, base_dir: str | None = None) -> None:
        self._base = base_dir

    def _root(self) -> str:
        root = self._base or os.path.join(state_dir(), "checkpoints")
        os.makedirs(root, exist_ok=True)
        return root

    def capture(self, paths: list[str], *, label: str = "") -> dict[str, Any]:
        cid = f"cp_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
        cp_dir = os.path.join(self._root(), cid)
        os.makedirs(cp_dir, exist_ok=True)
        entries: list[dict[str, Any]] = []
        for idx, raw_p in enumerate(paths or []):
            abspath = os.path.abspath(raw_p)
            existed = os.path.isfile(abspath)
            snap_name = f"blob_{idx}.bak"
            sha = ""
            if existed:
                with open(abspath, "rb") as src:
                    blob = src.read()
                sha = hashlib.sha256(blob).hexdigest()
                with open(os.path.join(cp_dir, snap_name), "wb") as dst:
                    dst.write(blob)
            entries.append({
                "path": abspath,
                "existed": existed,
                "sha256": sha,
                "snapshot": snap_name if existed else "",
            })
        manifest = {"id": cid, "label": str(label or "")[:120], "created_at": time.time(), "files": entries}
        atomic_write_json(os.path.join(cp_dir, "manifest.json"), manifest, private=True)
        return manifest

    def restore(self, checkpoint_id: str) -> dict[str, Any]:
        root = self._root()
        cp_dir = safe_path(checkpoint_id, root)
        if not cp_dir or not os.path.isdir(cp_dir):
            return {"ok": False, "error": f"checkpoint not found: {checkpoint_id}"}
        manifest = read_json(os.path.join(cp_dir, "manifest.json"), default=None)
        if not isinstance(manifest, dict):
            return {"ok": False, "error": "corrupted checkpoint manifest"}
        restored: list[str] = []
        removed: list[str] = []
        for entry in manifest.get("files") or []:
            target = entry.get("path")
            if not target:
                continue
            if entry.get("existed"):
                snap_file = os.path.join(cp_dir, str(entry.get("snapshot") or ""))
                if not os.path.isfile(snap_file):
                    continue
                with open(snap_file, "rb") as fh:
                    blob = fh.read()
                parent = os.path.dirname(target)
                if parent:
                    os.makedirs(parent, exist_ok=True)
                tmp = f"{target}.agxrestore.{os.getpid()}.tmp"
                with open(tmp, "wb") as out:
                    out.write(blob)
                os.replace(tmp, target)
                restored.append(target)
            elif os.path.isfile(target):
                os.remove(target)
                removed.append(target)
        return {"ok": True, "id": checkpoint_id, "restored": restored, "removed": removed}


def spill_large_output(
    text: str,
    *,
    threshold: int = 25000,
    preview_chars: int = 6000,
    label: str = "tool",
) -> dict[str, Any]:
    """Spill oversized tool outputs cleanly to disk instead of blowing up model context."""
    raw = str(text or "")
    if len(raw) <= threshold:
        return {"spilled": False, "text": raw, "total_chars": len(raw), "spill_path": ""}
    spill_dir = os.path.join(state_dir(), "spills")
    os.makedirs(spill_dir, exist_ok=True)
    clean_lbl = "".join(c if c.isalnum() or c in "-_" else "_" for c in str(label or "tool"))[:32]
    fname = f"{clean_lbl}_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}.txt"
    fpath = os.path.join(spill_dir, fname)
    atomic_write_text(fpath, raw, private=True)
    head = raw[:preview_chars]
    notice = (
        f"\n... [Output spilled to {fpath} ({len(raw)} chars total); "
        "search it with search_spill(query), or read slices with read_spill_slice(path, offset, limit)]"
    )
    return {"spilled": True, "text": head + notice, "total_chars": len(raw), "spill_path": fpath}


def read_spill_slice(path: str, offset: int = 0, limit: int = 8000) -> dict[str, Any]:
    """Read bounded byte/char slice cleanly from a spilled tool output file inside state_dir()/spills."""
    spill_dir = os.path.join(state_dir(), "spills")
    verified = safe_path(path, spill_dir)
    if not verified or not os.path.isfile(verified):
        return {"ok": False, "error": "spill file not found inside state spills"}
    off = max(0, int(offset))
    lim = min(40000, max(100, int(limit)))
    with open(verified, "r", encoding="utf-8", errors="replace") as fh:
        content = fh.read()
    chunk = content[off:off + lim]
    return {"ok": True, "offset": off, "total_chars": len(content), "text": chunk}


def discover_project_intelligence(root: str, *, max_files: int = 400) -> dict[str, Any]:
    """Cross-platform repository profiling (languages, manifests, tests, git state) excluding secrets."""
    proj_root = os.path.abspath(root)
    if not os.path.isdir(proj_root):
        return {"ok": False, "error": f"project root not found: {root}"}

    lang_counts: dict[str, int] = {}
    manifests: list[str] = []
    test_files: list[str] = []
    key_files: list[str] = []
    total_files = 0

    for cur, dirs, names in os.walk(proj_root):
        dirs[:] = sorted(d for d in dirs if d not in _IGNORE_DIRS and not d.startswith("."))
        for name in sorted(names):
            low = name.lower()
            if low in _SENSITIVE_FILENAMES or low.endswith((".pem", ".key", ".p12")):
                continue
            rel = os.path.relpath(os.path.join(cur, name), proj_root).replace("\\", "/")
            total_files += 1
            ext = os.path.splitext(low)[1]
            if ext in _EXT_LANG_MAP:
                lang = _EXT_LANG_MAP[ext]
                lang_counts[lang] = lang_counts.get(lang, 0) + 1
            if low in {"pyproject.toml", "package.json", "cargo.toml", "go.mod", "requirements.txt", "makefile", "dockerfile"}:
                manifests.append(rel)
            if "test" in rel.lower() and ext in (".py", ".js", ".ts"):
                test_files.append(rel)
            if len(key_files) < 50 and "/" not in rel:
                key_files.append(rel)
            if total_files >= max_files:
                break
        if total_files >= max_files:
            break

    runners: list[str] = []
    if any(m.endswith("pyproject.toml") or m.endswith("requirements.txt") for m in manifests) or lang_counts.get("Python"):
        runners.append("unittest/pytest")
    if any(m.endswith("package.json") for m in manifests):
        runners.append("npm test")
    if any(m.endswith("cargo.toml") for m in manifests):
        runners.append("cargo test")

    git_state: dict[str, Any] = {"is_git": os.path.isdir(os.path.join(proj_root, ".git"))}
    if git_state["is_git"]:
        try:
            br = subprocess.run(["git", "-C", proj_root, "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True, timeout=2.0)
            st = subprocess.run(["git", "-C", proj_root, "status", "--short"], capture_output=True, text=True, timeout=2.0)
            git_state["branch"] = br.stdout.strip()
            git_state["dirty_count"] = len([ln for ln in st.stdout.splitlines() if ln.strip()])
        except Exception:
            pass

    return {
        "ok": True,
        "root": proj_root,
        "total_scanned_files": total_files,
        "languages": dict(sorted(lang_counts.items(), key=lambda kv: -kv[1])),
        "manifests": manifests,
        "test_files": test_files[:40],
        "test_runners": runners,
        "top_level_files": key_files,
        "git": git_state,
    }
