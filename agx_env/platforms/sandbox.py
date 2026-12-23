"""Cross-platform workspace command sandboxing with honest capability reporting."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from typing import Any

from agx_env.platforms.process import kill_tree, popen_kwargs, shell_argv
from agx_env.platforms.session import SESSION_VARS, session_env


_SECRET_ENV_SUBSTRINGS = (
    "KEY",
    "SECRET",
    "TOKEN",
    "PASSWORD",
    "PASSWD",
    "AUTH",
    "COOKIE",
    "SESSION",
    "PRIVATE",
    "CREDENTIAL",
    "AWS_",
    "AZURE_",
    "GCP_",
    "GOOGLE_APPLICATION_CREDENTIALS",
    "SSH_",
    "PGPASSWORD",
    "DATABASE_URL",
)


def minimal_sandbox_env(work_dir: str | None = None, *, extra: dict[str, str] | None = None) -> dict[str, str]:
    """Construct an explicit minimal environment omitting all host secrets and tokens."""
    env: dict[str, str] = {}
    safe_pass = ("PATH", "LANG", "LC_ALL", "TZ")
    if sys.platform == "win32":
        safe_pass = ("PATH", "LANG", "LC_ALL", "SYSTEMROOT", "COMSPEC", "WINDIR", "TEMP", "TMP", "PATHEXT")
    for k in safe_pass:
        val = os.environ.get(k)
        if val:
            env[k] = val
    if not env.get("PATH"):
        env["PATH"] = os.defpath
    if work_dir:
        w = os.path.abspath(work_dir)
        env["HOME"] = w
        env["TMPDIR"] = w if sys.platform == "win32" else "/tmp"
    else:
        env.setdefault("HOME", "/work" if sys.platform != "win32" else os.getcwd())
        env.setdefault("TMPDIR", "/tmp")
    env.setdefault("LANG", "C.UTF-8")
    env["CI"] = "1"
    env["GIT_PAGER"] = "cat"
    env["PAGER"] = "cat"
    env["TERM"] = "dumb"
    if extra:
        for ek, ev in extra.items():
            if not any(tok in ek.upper() for tok in _SECRET_ENV_SUBSTRINGS):
                env[str(ek)] = str(ev)
    return env


def scrub_command_env(work_dir: str | None = None) -> dict[str, str]:
    """Build host execution env for non-sandboxed approved commands while stripping known secret env vars."""
    out = dict(minimal_sandbox_env(work_dir))
    env = session_env()                     # an approved command may be about the desktop: tell it where that is
    for k in ("VIRTUAL_ENV", "CONDA_PREFIX", "PYTHONPATH", *SESSION_VARS):
        val = env.get(k)
        if val:
            out[k] = val
    return out


def build_bwrap_argv(
    work_dir: str,
    cmd: str | list[str],
    *,
    allow_network: bool = False,
    work_mount: str = "/work",
    extra_env: dict[str, str] | None = None,
    extra_ro: list[str] | tuple[str, ...] | None = None,
) -> list[str]:
    """Construct bubblewrap argv cleanly with --clearenv, minimal binds, and real usrmerge symlinks."""
    mount_target = work_mount or "/work"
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

    # Resolve real symlink targets (e.g. Arch /lib64 -> usr/lib, /sbin -> usr/bin) rather than hardcoding usr/{d}.
    for d in ("lib", "lib64", "bin", "sbin"):
        host_p = f"/{d}"
        if os.path.islink(host_p):
            target = os.readlink(host_p).lstrip("/")
            if target:
                args += ["--symlink", target, host_p]
        elif os.path.isdir(host_p):
            args += ["--ro-bind", host_p, host_p]

    for extra_p in ("/opt", "/etc/alternatives", "/etc/java-openjdk", "/etc/ssl", "/etc/ca-certificates", "/etc/ld.so.cache"):
        if os.path.exists(extra_p):
            args += ["--ro-bind", extra_p, extra_p]

    if allow_network:                     # without these a host name never resolves inside
        for net_p in ("/etc/resolv.conf", "/etc/hosts", "/etc/nsswitch.conf"):
            if os.path.exists(net_p):
                args += ["--ro-bind", os.path.realpath(net_p), net_p]

    if extra_ro:
        for ro_p in extra_ro:
            ap = os.path.abspath(os.path.expanduser(str(ro_p)))
            if os.path.exists(ap):
                args += ["--ro-bind", ap, ap]

    args += [
        "--dev", "/dev",
        "--proc", "/proc",
        "--tmpfs", "/tmp",
        "--bind", os.path.abspath(work_dir), mount_target,
        "--chdir", mount_target,
        "--clearenv",
        "--setenv", "PATH", "/usr/bin:/bin",
        "--setenv", "HOME", mount_target,
        "--setenv", "TMPDIR", "/tmp",
        "--setenv", "LANG", "C.UTF-8",
        "--setenv", "CI", "1",
        "--setenv", "GIT_PAGER", "cat",
        "--setenv", "PAGER", "cat",
        "--setenv", "TERM", "dumb",
    ]
    if extra_env:
        for ek, ev in extra_env.items():
            if not any(tok in str(ek).upper() for tok in _SECRET_ENV_SUBSTRINGS):
                args += ["--setenv", str(ek), str(ev)]

    if isinstance(cmd, (list, tuple)):
        args += ["--", *(str(x) for x in cmd)]
    else:
        args += ["--", "bash", "-c", str(cmd)]
    return args


UBUNTU_ALLOW = ("sudo apt install apparmor-profiles && sudo install -m 644 /usr/share/apparmor/extra-profiles/bwrap-userns-restrict "
                "/etc/apparmor.d/ && sudo apparmor_parser -r /etc/apparmor.d/bwrap-userns-restrict")
_STARTED = False


def _ubuntu_forbids() -> bool:
    try:
        with open("/proc/sys/kernel/apparmor_restrict_unprivileged_userns", encoding="ascii") as fh:
            return fh.read().strip() == "1"
    except OSError:
        return False


def _in_container() -> bool:
    return any(map(os.path.exists, ("/.dockerenv", "/run/.containerenv")))


def problem() -> str:
    """Why no sandbox can be started here and what to do about it, or "" when one can. An installed bubblewrap is not
    enough: Ubuntu 24.04 and newer forbid it until it is allowed, and so do most containers."""
    global _STARTED
    if _STARTED:
        return ""
    if not sys.platform.startswith("linux"):
        return "sandboxes need Linux"
    if not shutil.which("bwrap"):
        return "install the package bubblewrap"
    try:
        r = subprocess.run(["bwrap", "--unshare-all", "--ro-bind", "/", "/", "--proc", "/proc", "true"],
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=10)
        _STARTED = r.returncode == 0
        said = r.stderr.strip()[-300:]
    except (OSError, subprocess.TimeoutExpired) as e:
        said = str(e)
    if _STARTED:
        return ""
    if _ubuntu_forbids():
        return "Ubuntu does not let bubblewrap start one until you allow it, once: " + UBUNTU_ALLOW
    if _in_container():
        return ("this container may not start one. Run it with --security-opt seccomp=unconfined --security-opt unmask=ALL (podman), "
                "or --security-opt seccomp=unconfined --security-opt systempaths=unconfined (docker)")
    return f"bubblewrap cannot start one: {said or 'no reason given'}"


def sandbox_capabilities() -> dict[str, Any]:
    """Report actual available command sandboxing mechanisms honestly."""
    why = problem()
    has_bwrap = not why
    has_docker = bool(shutil.which("docker"))
    return {
        "os_namespace_sandbox": has_bwrap,
        "container_sandbox": has_docker,
        "backend": "bwrap" if has_bwrap else ("tempdir_unsandboxed" if sys.platform == "win32" else "process_group"),
        "bwrap_path": shutil.which("bwrap") or "",
        "problem": why,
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
    extra_ro: list[str] | tuple[str, ...] | None = None,
    extra_env: dict[str, str] | None = None,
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
            argv = build_bwrap_argv(cwd, cmd, allow_network=allow_network,
                                    extra_ro=extra_ro, extra_env=extra_env)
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
            errors="replace",             # commands print binary too
            env=minimal_sandbox_env(cwd),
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
            try:                          # keep what it printed before the limit
                out, err = proc.communicate(timeout=3)
            except Exception:
                out, err = "", ""
            return {
                "ok": False,
                "returncode": -1,
                "stdout": (out or "")[:20000],
                "stderr": (err or "")[:7900] + f"timed out after {timeout}s",
                "sandboxed": sandboxed,
                "backend": backend,
                "timed_out": True,
            }
    finally:
        if created_tmp is not None:
            created_tmp.cleanup()
