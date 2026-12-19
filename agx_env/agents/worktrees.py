"""Worker agents in their own copies of a repository.

Each worker gets a git worktree on its own branch (agx/<name>) under AGX's state folder, so several
agents can change code at the same time without touching the repository you are in, or each other.
When they finish, every worker's work is committed on its branch and returned as a diff to review.
Nothing is merged: that stays your decision (`git merge agx/<name>`, or discard with `remove`).

A worker may read and write files inside its worktree and run code in the sandbox. It cannot run shell
commands, use the desktop, the browser or MCP tools, or start helpers of its own. After each worker the
original repository is checked, and a change there is reported as an escape.
"""

from __future__ import annotations

import atexit
import collections
import hashlib
import json
import os
import queue
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
from typing import Any, Callable, Iterable

from agx_env.core.paths import state_dir

MAX_WORKERS = 4
WORKER_STEPS = 14
WORKER_TIMEOUT = 900             # seconds a worker may run before it is ended
WORKER_MAIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "worker_main.py")
WORKER_TOOLS = ("list_files", "read_file", "search_files", "find_files", "repo_map", "write_file", "edit_file",
                "make_dir", "run_code", "todo")
BRANCH_PREFIX = "agx/"
_SLUG = re.compile(r"[^a-z0-9]+")
_CREATE = threading.Lock()          # git takes its own locks on a repository; one worktree is made at a time


class WorktreeError(RuntimeError):
    pass


def _git(cwd: str, *args: str, ok: bool = True) -> str:
    try:
        r = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise WorktreeError(f"git {args[0]}: {e}") from e
    if ok and r.returncode != 0:
        raise WorktreeError(f"git {args[0]} failed: {(r.stderr or r.stdout).strip()[:300]}")
    return r.stdout


def repo_root(path: str) -> str:
    return os.path.realpath(_git(path, "rev-parse", "--show-toplevel").strip())


def slug(text: str, fallback: str = "task") -> str:
    return (_SLUG.sub("-", str(text).lower()).strip("-")[:32].strip("-")) or fallback


def root_for(repo: str) -> str:
    """Where this repository's worktrees live: <state>/worktrees/<name>-<hash of its path>/."""
    repo = os.path.realpath(repo)
    tag = hashlib.sha256(repo.encode()).hexdigest()[:8]
    return os.path.join(state_dir(), "worktrees", f"{slug(os.path.basename(repo), 'repo')}-{tag}")


def _ours(repo: str, path: str) -> str:
    path = os.path.realpath(path)
    root = os.path.realpath(root_for(repo))
    if os.path.commonpath([path, root]) != root or path == root:
        raise WorktreeError("not one of AGX's worktrees for this repository")
    return path


def create(repo: str, name: str, base: str = "HEAD") -> dict[str, str]:
    with _CREATE:
        return _create(repo, name, base)


def _create(repo: str, name: str, base: str) -> dict[str, str]:
    repo = repo_root(repo)
    root = root_for(repo)
    os.makedirs(root, mode=0o700, exist_ok=True)
    stem = slug(name)
    n, branch, path = 0, "", ""
    while True:                                          # a name that is taken gets -2, -3 …
        suffix = "" if n == 0 else f"-{n + 1}"
        branch, path = f"{BRANCH_PREFIX}{stem}{suffix}", os.path.join(root, stem + suffix)
        taken = _git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}", ok=False).strip()
        if not taken and not os.path.exists(path):
            break
        n += 1
    sha = _git(repo, "rev-parse", "--verify", base).strip()
    _git(repo, "worktree", "add", "-b", branch, path, sha)
    return {"repo": repo, "path": path, "branch": branch, "base": sha}


def listing(repo: str) -> list[dict[str, str]]:
    repo = repo_root(repo)
    root, out, cur = os.path.realpath(root_for(repo)), [], {}
    for line in _git(repo, "worktree", "list", "--porcelain").splitlines() + [""]:
        if not line:
            if cur.get("worktree", "").startswith(root + os.sep):
                out.append({"path": cur["worktree"], "branch": cur.get("branch", "").replace("refs/heads/", ""),
                            "head": cur.get("HEAD", "")[:10]})
            cur = {}
        elif " " in line:
            k, v = line.split(" ", 1)
            cur[k] = v
    return out


def commit_all(path: str, message: str) -> str:
    """Commit everything the worker changed on its branch; the commit id, or '' if nothing changed."""
    _git(path, "add", "-A")
    if not _git(path, "status", "--porcelain").strip():
        return ""
    _git(path, "-c", "user.name=AGX worker", "-c", "user.email=agx-worker@localhost", "-c", "commit.gpgsign=false",
         "commit", "-q", "-m", message[:200] or "worker changes")
    return _git(path, "rev-parse", "--short", "HEAD").strip()


def diff(repo: str, path: str, base: str, limit: int = 60000) -> dict[str, Any]:
    path = _ours(repo, path)
    stat = _git(path, "diff", "--stat", base, "HEAD").strip()
    names = [l for l in _git(path, "diff", "--name-only", base, "HEAD").splitlines() if l]
    patch = _git(path, "diff", base, "HEAD")
    return {"files": names, "stat": stat, "patch": patch[:limit], "truncated": len(patch) > limit}


def remove(repo: str, path: str) -> None:
    repo = repo_root(repo)
    path = _ours(repo, path)
    branch = _git(path, "rev-parse", "--abbrev-ref", "HEAD", ok=False).strip()
    _git(repo, "worktree", "remove", "--force", path)
    if branch.startswith(BRANCH_PREFIX):
        _git(repo, "branch", "-D", branch, ok=False)
    shutil.rmtree(path, ignore_errors=True)


def _repo_state(repo: str) -> str:
    """What would show a change in the original repository: its files, HEAD, and every branch or tag that
    is not one of the workers' own (other workers make their own branches while this one runs)."""
    refs = [l for l in _git(repo, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads/", "refs/tags/").splitlines()
            if not l.startswith("refs/heads/" + BRANCH_PREFIX)]
    return _git(repo, "status", "--porcelain=v1", "-uall") + "\n".join(refs) + _git(repo, "rev-parse", "HEAD")


def _worker_approve(root: str) -> Callable[[str, dict[str, Any]], bool]:
    """A worker may change files in its own worktree and run sandboxed code; nothing else asks and nothing else passes."""
    def approve(kind: str, args: dict[str, Any]) -> bool:
        return kind in ("write_file", "edit_file", "make_dir", "run_code")
    return approve


# ------------------------------------------------------------------ a worker as its own process
_LIVE: set[subprocess.Popen] = set()
_LIVE_LOCK = threading.Lock()


def _kill_tree(proc: subprocess.Popen, grace: float = 3.0) -> None:
    """End the worker and everything it started: ask the process group, then insist."""
    if proc.poll() is not None and os.name == "nt":
        return
    for sig in (signal.SIGTERM, getattr(signal, "SIGKILL", signal.SIGTERM)):
        try:
            if os.name == "nt":
                proc.kill()
            else:
                os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError, OSError):
            pass
        end = time.monotonic() + (grace if sig == signal.SIGTERM else 5.0)
        while time.monotonic() < end:
            if proc.poll() is not None and (os.name == "nt" or not _group_alive(proc.pid)):
                return
            time.sleep(0.05)
        if os.name == "nt":
            return


def _group_alive(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
        return True
    except (ProcessLookupError, PermissionError, OSError):
        return False


@atexit.register
def _end_live_workers() -> None:
    with _LIVE_LOCK:
        live = list(_LIVE)
    for p in live:
        _kill_tree(p, grace=1.0)


def _clear_locks(path: str) -> None:
    """A worker that was ended in the middle of a git command can leave its lock files behind."""
    try:
        gitdir = _git(path, "rev-parse", "--absolute-git-dir").strip()
    except WorktreeError:
        return
    for name in ("index.lock", "HEAD.lock"):
        lock = os.path.join(gitdir, name)
        if os.path.isfile(lock):
            try:
                os.remove(lock)
            except OSError:
                pass


def _tail(lines: "collections.deque[str]", n: int = 3) -> str:
    try:
        from agx_env.core.security import redact_secrets
    except Exception:
        redact_secrets = lambda x: x  # noqa: E731
    text = " | ".join(l for l in list(lines)[-n:] if l.strip())
    return redact_secrets(text)[:300]


def _run_process(command: list[str], payload: dict[str, Any], *, cancel: threading.Event | None, timeout: float,
                 on_step: Callable[[str], None] | None = None) -> dict[str, Any]:
    """Run one worker process to the end, to its crash, to a cancel or to its time limit.
    Returns {"status": done|cancelled|timeout|crashed, "text", "steps", "error"}."""
    env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONDONTWRITEBYTECODE="1")
    kw: dict[str, Any] = {"start_new_session": True} if os.name != "nt" else {"creationflags": 0x00000200}
    proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", errors="replace", bufsize=1, cwd=payload["cwd"], env=env, **kw)
    with _LIVE_LOCK:
        _LIVE.add(proc)
    out: queue.Queue[str | None] = queue.Queue()
    err: collections.deque[str] = collections.deque(maxlen=40)

    def read_out() -> None:
        try:
            for line in proc.stdout:                       # type: ignore[union-attr]
                out.put(line)
        except (ValueError, OSError):
            pass
        finally:
            out.put(None)
            try:
                proc.stdout.close()                        # type: ignore[union-attr]   (its reader closes it)
            except Exception:
                pass

    def read_err() -> None:
        try:
            for line in proc.stderr:                       # type: ignore[union-attr]
                err.append(line.rstrip())
        except (ValueError, OSError):
            pass
        finally:
            try:
                proc.stderr.close()                        # type: ignore[union-attr]
            except Exception:
                pass

    for fn in (read_out, read_err):
        threading.Thread(target=fn, daemon=True).start()
    text, steps, error, ended, status = "", [], "", False, ""
    try:
        try:
            proc.stdin.write(json.dumps(payload))          # type: ignore[union-attr]
            proc.stdin.close()                             # type: ignore[union-attr]
        except (BrokenPipeError, OSError):
            pass
        deadline = time.monotonic() + timeout
        while True:
            if cancel is not None and cancel.is_set():
                status = "cancelled"
                break
            if time.monotonic() > deadline:
                status = "timeout"
                break
            try:
                line = out.get(timeout=0.2)
            except queue.Empty:
                continue
            if line is None:
                break
            try:
                ev = json.loads(line)
                kind, val = ev["t"], ev.get("v")
            except (ValueError, KeyError, TypeError):
                continue                                   # anything else on stdout is not an event
            if kind == "delta":
                text = (text + str(val))[:20000]
            elif kind == "tool":
                steps.append(str(val))
                if on_step:
                    on_step(str(val))
            elif kind == "error":
                error = str(val)
            elif kind == "end":
                ended = True
        if status:
            _kill_tree(proc)
        else:
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                _kill_tree(proc)
    finally:
        if proc.poll() is None:
            _kill_tree(proc)
        with _LIVE_LOCK:
            _LIVE.discard(proc)
        # The pipes are left to their reader threads: closing one from here would wait for a thread that is
        # blocked reading it, and a process the worker started that escaped the kill (it left the process
        # group) still holds the other end open. They close themselves when that process ends.
    code = proc.returncode
    if not status:
        status = "done" if ended and code == 0 else "crashed"
        if status == "crashed" and not error:
            error = f"the worker process ended unexpectedly (exit code {code})" + (f": {_tail(err)}" if err else "")
    elif status == "timeout":
        error = error or f"the worker ran longer than {int(timeout)} s and was ended"
    elif status == "cancelled":
        error = error or "stopped"
    return {"status": status, "text": text, "steps": steps, "error": error}


def run_worker(repo: str, task: str, name: str = "", *, runner: Callable[..., Iterable[tuple[str, Any]]] | None = None,
               steps: int = WORKER_STEPS, base: str = "HEAD", cancel: threading.Event | None = None,
               timeout: float = WORKER_TIMEOUT, command: list[str] | None = None,
               on_step: Callable[[str], None] | None = None) -> dict[str, Any]:
    """One worker: its own worktree, the task, then its changes committed and returned as a diff.

    Normally the worker is a separate process (`command`, default worker_main.py), so it can be stopped,
    time-limited and can crash without taking anything else with it. `runner` runs it in this process
    instead (tests only)."""
    task = str(task or "").strip()[:4000]
    if not task:
        return {"error": "a worker needs a task", "status": "failed"}
    if cancel is not None and cancel.is_set():
        return {"task": task[:200], "error": "stopped before it started", "status": "cancelled", "files": [], "stat": "",
                "patch": "", "truncated": False}
    wt = create(repo, name or task, base=base)
    before = _repo_state(wt["repo"])
    prompt = (f"You are a worker agent. Work only inside this folder: it is your own copy of the project, on branch "
              f"{wt['branch']}. Do exactly this task, keep the change small, and say briefly what you changed.\n\nTask: {task}")
    text, used, error, status = "", [], "", "done"
    if runner is not None:
        try:
            for kind, val in runner([{"role": "user", "content": prompt}], tools=WORKER_TOOLS, cwd=wt["path"],
                                    max_steps=steps, approve=_worker_approve(wt["path"])):
                if kind == "delta":
                    text += val
                elif kind == "tool_done":
                    used.append(str(val.get("summary", ""))[:160] if isinstance(val, dict) else str(val)[:160])
                elif kind == "error":
                    error = str(val)
        except Exception as e:                           # one worker failing must not lose the others
            error = f"{type(e).__name__}: {e}"
        if error:
            status = "failed"
    else:
        r = _run_process(command or [sys.executable, WORKER_MAIN],
                         {"task": prompt, "cwd": wt["path"], "steps": steps, "tools": list(WORKER_TOOLS)},
                         cancel=cancel, timeout=timeout, on_step=on_step)
        text, used, error, status = r["text"], r["steps"], r["error"], r["status"]
        if status == "done" and error:
            status = "failed"
    escaped = _repo_state(wt["repo"]) != before
    commit = ""
    try:
        _clear_locks(wt["path"])
        commit = commit_all(wt["path"], f"worker: {task[:70]}" + (" (partial)" if status in ("cancelled", "timeout", "crashed") else ""))
        d = diff(wt["repo"], wt["path"], wt["base"])
    except WorktreeError as e:
        d, error = {"files": [], "stat": "", "patch": "", "truncated": False}, error or str(e)
    res = {"task": task[:200], "branch": wt["branch"], "path": wt["path"], "base": wt["base"][:10], "commit": commit,
           "answer": text.strip()[:6000], "steps": used[:20], "error": error, "status": status, **d}
    if res["error"] and not res["files"] and not escaped:       # it failed and left nothing worth keeping
        try:
            remove(wt["repo"], wt["path"])
            res["path"], res["removed"] = "", True
        except WorktreeError:
            pass
    if escaped:
        res["escaped"] = True
        res["error"] = (res["error"] + " " if res["error"] else "") + "the original repository changed while this worker ran"
    return res


def parallelism(command: list[str] | None, runner: Any) -> int:
    """How many workers may run at once. One local model on one GPU answers one request at a time, and a second
    worker would sit waiting for its first word until the model is marked as failed: when every model a
    worker could use is local, they take turns."""
    if runner is not None or command is not None:
        return MAX_WORKERS
    try:
        import agent
        models = agent.worker_models()
    except Exception:
        return MAX_WORKERS
    return 1 if models and all(p == "ollama" for p, _ in models) else MAX_WORKERS


def run_workers(repo: str, tasks: list[str], *, runner: Callable[..., Iterable[tuple[str, Any]]] | None = None,
                steps: int = WORKER_STEPS, on_result: Callable[[int, dict[str, Any]], None] | None = None,
                cancel: threading.Event | None = None, timeout: float = WORKER_TIMEOUT, command: list[str] | None = None,
                on_step: Callable[[int, str], None] | None = None) -> list[dict[str, Any]]:
    """Up to MAX_WORKERS workers at once, each in its own worktree; results in task order."""
    tasks = [str(t).strip() for t in tasks if str(t).strip()][:MAX_WORKERS]
    if not tasks:
        return []
    repo = repo_root(repo)
    out: list[dict[str, Any] | None] = [None] * len(tasks)
    turns = threading.Semaphore(max(1, parallelism(command, runner)))

    def work(i: int, task: str) -> None:
        while not turns.acquire(timeout=0.2):               # waiting for a turn, still stoppable
            if cancel is not None and cancel.is_set():
                out[i] = {"task": task[:200], "error": "stopped before it started", "status": "cancelled", "files": [],
                          "stat": "", "patch": "", "truncated": False}
                if on_result:
                    on_result(i, out[i])
                return
        try:
            out[i] = run_worker(repo, task, name=f"{i + 1}-{task}", runner=runner, steps=steps, cancel=cancel,
                                timeout=timeout, command=command, on_step=(lambda s, i=i: on_step(i, s)) if on_step else None)
        except Exception as e:
            out[i] = {"task": task[:200], "error": f"{type(e).__name__}: {e}"}
        finally:
            turns.release()
        if on_result and out[i] is not None:
            on_result(i, out[i])

    threads = [threading.Thread(target=work, args=(i, t), daemon=True) for i, t in enumerate(tasks)]
    for t in threads:
        t.start()
        time.sleep(0.05)
    for t in threads:
        t.join()
    return [r for r in out if r is not None]


# ------------------------------------------------------------------ for the web app
def branches(repo: str) -> list[dict[str, Any]]:
    """Every worker branch of a repository, with what it changed relative to where it left the current branch."""
    repo = repo_root(repo)
    out = []
    for w in listing(repo):
        base = _git(repo, "merge-base", "HEAD", w["branch"], ok=False).strip()
        names = [l for l in _git(repo, "diff", "--name-only", base, w["branch"], ok=False).splitlines() if l] if base else []
        out.append({**w, "base": base[:10], "files": names, "name": w["branch"][len(BRANCH_PREFIX):]})
    return out


def _find(repo: str, branch: str) -> dict[str, str]:
    for w in listing(repo):
        if branch in (w["branch"], w["branch"][len(BRANCH_PREFIX):]):
            return w
    raise WorktreeError(f"no worker branch '{branch}'")


def branch_diff(repo: str, branch: str, limit: int = 60000) -> dict[str, Any]:
    repo = repo_root(repo)
    w = _find(repo, branch)
    base = _git(repo, "merge-base", "HEAD", w["branch"]).strip()
    return diff(repo, w["path"], base, limit)


def keep(repo: str, branch: str) -> dict[str, Any]:
    """Merge one worker's branch into the branch you are on, then remove its copy. A repository with
    uncommitted changes is left alone, and a merge that conflicts is undone."""
    repo = repo_root(repo)
    w = _find(repo, branch)
    if _git(repo, "status", "--porcelain", "-uno").strip():
        raise WorktreeError("the repository has uncommitted changes; commit or stash them first")
    current = _git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
    if current.startswith(BRANCH_PREFIX):
        raise WorktreeError("you are on a worker branch; switch to your own branch first")
    r = subprocess.run(["git", "-C", repo, "merge", "--no-ff", "-m", f"Merge {w['branch']} (AGX worker)", w["branch"]],
                       capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        _git(repo, "merge", "--abort", ok=False)
        raise WorktreeError("the merge conflicts with your changes and was undone; review the worker's diff and apply it by hand")
    remove(repo, w["path"])
    return {"merged": w["branch"], "into": current, "head": _git(repo, "rev-parse", "--short", "HEAD").strip()}


_JOBS: dict[str, dict[str, Any]] = {}
_JOBS_LOCK = threading.Lock()


def start_job(repo: str, tasks: list[str], runner: Callable[..., Iterable[tuple[str, Any]]] | None = None, *,
              timeout: float = WORKER_TIMEOUT, command: list[str] | None = None) -> dict[str, Any]:
    """Run workers in the background; one set at a time, so a click cannot spend a model quota twice."""
    repo = repo_root(repo)
    tasks = [str(t).strip()[:4000] for t in tasks if str(t).strip()][:MAX_WORKERS]
    if not tasks:
        raise WorktreeError("give each worker a task")
    with _JOBS_LOCK:
        if any(j["state"] == "running" for j in _JOBS.values()):
            raise WorktreeError("workers are already running; wait for them to finish")
        job = {"id": secrets.token_hex(4), "repo": repo, "tasks": tasks, "state": "running",
               "results": [None] * len(tasks), "live": [""] * len(tasks), "started": int(time.time()),
               "cancel": threading.Event()}
        _JOBS[job["id"]] = job
        for old in sorted(_JOBS, key=lambda k: _JOBS[k]["started"])[:-5]:
            if _JOBS[old]["state"] != "running":
                del _JOBS[old]

    def go() -> None:
        try:
            run_workers(repo, tasks, runner=runner, on_result=lambda i, r: job["results"].__setitem__(i, r),
                        cancel=job["cancel"], timeout=timeout, command=command,
                        on_step=lambda i, step: job["live"].__setitem__(i, step))
        except Exception as e:
            job["error"] = f"{type(e).__name__}: {e}"
        finally:
            job["state"] = "done"
    threading.Thread(target=go, daemon=True).start()
    return job


def cancel_job(job_id: str) -> dict[str, Any]:
    """Stop a running set: every worker process is ended (with what it started), and those that left changes keep them."""
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
    if job is None:
        raise WorktreeError("no such run")
    if job["state"] != "running":
        return {"state": job["state"]}
    job["cancel"].set()
    return {"state": "stopping"}


def jobs(repo: str | None = None) -> list[dict[str, Any]]:
    with _JOBS_LOCK:
        rows = [{k: v for k, v in dict(j, results=list(j["results"]), live=list(j["live"])).items() if k != "cancel"}
                for j in _JOBS.values() if repo is None or j["repo"] == os.path.realpath(repo)]
        for r, j in zip(rows, [j for j in _JOBS.values() if repo is None or j["repo"] == os.path.realpath(repo)]):
            if j["state"] == "running" and j["cancel"].is_set():
                r["state"] = "stopping"
    return sorted(rows, key=lambda j: -j["started"])
