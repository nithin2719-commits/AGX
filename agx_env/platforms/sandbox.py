"""Cross-platform workspace command sandboxing with honest capability reporting."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from typing import Any

from agx_env.platforms.process import kill_tree, popen_kwargs, shell_argv


def build_bwrap_argv(work_dir: str, cmd: str, *, allow_network: bool = False) -> list[str]:
    """Construct bubblewrap argv cleanly across usrmerge (Arch/Ubuntu/Debian>=12) and split /lib systems."""
    args: list[str] = [
        "bwrap",
        "--unshare-user",
        "--unshare-pid",
        "--unshare-ipc",
        "--unshare-uts",
    ]
    if not allow_network:
        args.append("--unshare-net")
    args += ["--die-with-parent", "--new-session", "--ro-bind", "/usr", "/usr"]

    # On Debian/Arch/Ubuntu usrmerge systems /bin, /lib, /lib64 are symlinks into /usr.
    for d in ("lib", "lib64", "bin", "sbin"):
        host_p = f"/{d}"
        if os.path.islink(host_p):
            args += ["--symlink", f"usr/{d}", host_p]
        elif os.path.isdir(host_p):
            args += ["--ro-bind", host_p, host_p]

    if os.path.isdir("/etc/ssl"):
        args += ["--ro-bind", "/etc/ssl", "/etc/ssl"]
    args += [
        "--dev", "/dev",
        "--proc", "/proc",
        "--tmpfs", "/tmp",
        "--bind", os.path.abspath(work_dir), "/work",
        "--chdir", "/work",
        "--setenv", "HOME", "/work",
        "--setenv", "TMPDIR", "/tmp",
        "--",
        "bash", "-c", cmd,
    ]
    return args


def sandbox_capabilities() -> dict[str, Any]:
    """Report actual available command sandboxing mechanisms honestly."""
    has_bwrap = bool(sys.platform.startswith("linux") and shutil.which("bwrap"))
    has_docker = bool(shutil.which("docker"))
    return {
        "os_namespace_sandbox": has_bwrap,
        "container_sandbox": has_docker,
        "backend": "bwrap" if has_bwrap else ("tempdir_unsandboxed" if sys.platform == "win32" else "process_group"),
        "bwrap_path": shutil.which("bwrap") or "",
        "docker_path": shutil.which("docker") or "",
    }


def run_sandboxed_command(
    cmd: str,
    *,
    work_dir: str | None = None,
    timeout: int = 30,
    stdin_data: str = "",
    allow_network: bool = False,
    prefer_bwrap: bool = True,
) -> dict[str, Any]:
    """Execute command inside bwrap on Linux when available, or isolated workdir on Windows/fallback."""
    created_tmp: tempfile.TemporaryDirectory[str] | None = None
    cwd = os.path.abspath(work_dir) if work_dir else None
    if not cwd:
        created_tmp = tempfile.TemporaryDirectory(prefix="agx_exec_")
        cwd = created_tmp.name

    try:
        use_bwrap = bool(prefer_bwrap and sys.platform.startswith("linux") and shutil.which("bwrap"))
        if use_bwrap:
            argv = build_bwrap_argv(cwd, cmd, allow_network=allow_network)
            sandboxed = True
            backend = "bwrap"
        else:
            argv = shell_argv(cmd)
            sandboxed = False
            backend = "win32-process" if sys.platform == "win32" else "posix-process"

        proc = subprocess.Popen(
            argv,
            cwd=None if use_bwrap else cwd,
            stdin=subprocess.PIPE if stdin_data else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            **popen_kwargs(hide_window=True, new_group=True),
        )
        try:
            out, err = proc.communicate(input=stdin_data or None, timeout=max(1, int(timeout)))
            return {
                "ok": proc.returncode == 0,
                "returncode": proc.returncode,
                "stdout": (out or "")[:20000],
                "stderr": (err or "")[:8000],
                "sandboxed": sandboxed,
                "backend": backend,
            }
        except subprocess.TimeoutExpired:
            kill_tree(proc)
            return {
                "ok": False,
                "returncode": -1,
                "stdout": "",
                "stderr": f"timed out after {timeout}s",
                "sandboxed": sandboxed,
                "backend": backend,
                "timed_out": True,
            }
    finally:
        if created_tmp is not None:
            created_tmp.cleanup()
