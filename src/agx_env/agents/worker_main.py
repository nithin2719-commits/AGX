#!/usr/bin/env python3
"""One worker, as its own process.

The parent (agx_env.agents.worktrees) sends one JSON object on stdin:
    {"task": ..., "cwd": <the worker's worktree>, "steps": N, "tools": [...]}
and reads JSON lines on stdout:  {"t": "delta" | "tool" | "error" | "end", "v": ...}

It runs in its own process group so the parent can end it, and anything it started, by killing the group.
If the parent goes away it stops by itself: a worker is never left running with nobody watching.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def emit(kind: str, value=None) -> None:
    sys.stdout.write(json.dumps({"t": kind, "v": value}, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def watch_parent(parent_pid: int, exit_fn=os._exit, interval: float = 1.0, getppid=os.getppid,
                 sleep=time.sleep, rounds: int | None = None) -> None:
    """Exit when the process that started this one is gone (it was reparented)."""
    n = 0
    while rounds is None or n < rounds:
        if getppid() != parent_pid:
            exit_fn(3)
            return
        sleep(interval)
        n += 1


def ultrawork_main(agent, cwd, prompt, payload, models) -> int:
    import subprocess
    from agx_env.agents import ultrawork
    from agx_env.agents.worktrees import _worker_approve
    goal = prompt.split("Task:", 1)[-1].strip()

    def ask(text):
        said, used = "", []
        for kind, val in agent.run([{"role": "user", "content": text}], tools=tuple(payload["tools"]), cwd=cwd,
                                   max_steps=int(payload.get("steps") or 14), approve=_worker_approve(cwd), models=models):
            if kind == "delta":
                said += val
            elif kind == "tool_done":
                used.append(str(val.get("name", "")) if isinstance(val, dict) else "")
            elif kind == "error":
                emit("error", str(val)[:500])
        return said, used

    def stat():
        r = subprocess.run(["git", "-C", cwd, "status", "--short"], capture_output=True, text=True)
        return r.stdout.strip()[:2000]

    res = ultrawork.run(goal, ask, lambda m: emit("tool", m), stat)
    emit("delta", res["summary"])
    if not res["complete"]:
        emit("error", "ultrawork did not finish: " + res["summary"].splitlines()[-1][:200])
    emit("end")
    return 0


def main() -> int:
    payload = json.load(sys.stdin)
    sys.path.insert(0, BASE)
    threading.Thread(target=watch_parent, args=(os.getppid(),), daemon=True).start()
    from agx_env.agents.worktrees import _worker_approve
    import agent
    cwd = payload["cwd"]
    prompt = payload["task"]
    models = agent.worker_models()
    if not models:
        emit("error", "no tool-capable model is ready: add a cloud key, or install a local model that supports tools (ollama)")
        emit("end")
        return 0
    emit("tool", "model " + "/".join(models[0]))
    if "--ultrawork" in sys.argv:
        return ultrawork_main(agent, cwd, prompt, payload, models)
    for kind, val in agent.run([{"role": "user", "content": prompt}], tools=tuple(payload["tools"]), cwd=cwd,
                               max_steps=int(payload.get("steps") or 14), approve=_worker_approve(cwd), models=models):
        if kind == "delta":
            emit("delta", val)
        elif kind == "tool_done":
            emit("tool", str(val.get("summary", ""))[:160] if isinstance(val, dict) else str(val)[:160])
        elif kind == "error":
            emit("error", str(val)[:500])
    emit("end")
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except BaseException as e:                      # a crash is reported, then the exit code says so
        try:
            emit("error", f"{type(e).__name__}: {e}"[:500])
        except Exception:
            pass
        code = 1
    sys.stdout.flush()
    os._exit(code)                                  # do not wait for helper threads
