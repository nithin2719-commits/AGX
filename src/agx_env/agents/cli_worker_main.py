#!/usr/bin/env python3
"""A worker that runs another command-line agent (see cli_agents.py), with the same stdin/stdout protocol as
worker_main.py: the parent sends {"task", "cwd", ...} and reads JSON lines {"t": delta|tool|error|end, "v": ...}."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, BASE)
from agx_env.agents import worker_main as W   # noqa: E402  (emit, watch_parent)

TAIL = 6000


def main(name: str) -> int:
    payload = json.load(sys.stdin)
    threading.Thread(target=W.watch_parent, args=(os.getppid(),), daemon=True).start()
    from agx_env.agents import cli_agents
    task = payload["task"]
    try:
        argv = cli_agents.argv_for(name, task)
    except KeyError:
        W.emit("error", f"no CLI agent named {name!r}")
        W.emit("end")
        return 0
    W.emit("tool", f"running {os.path.basename(argv[0])}")
    try:
        proc = subprocess.Popen(argv, cwd=payload["cwd"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", bufsize=1)
    except FileNotFoundError:
        W.emit("error", f"{argv[0]} was not found on this computer")
        W.emit("end")
        return 0
    except OSError as e:
        W.emit("error", f"could not start {argv[0]}: {e}")
        W.emit("end")
        return 0
    tail = ""
    for line in proc.stdout:                                   # what the agent prints is its report
        tail = (tail + line)[-TAIL:]
        if line.strip():
            W.emit("tool", line.strip()[:160])
    code = proc.wait()
    W.emit("delta", tail.strip())
    if code != 0:
        W.emit("error", f"{os.path.basename(argv[0])} ended with exit code {code}")
    W.emit("end")
    return 0


if __name__ == "__main__":
    try:
        rc = main(sys.argv[1] if len(sys.argv) > 1 else "")
    except BaseException as e:
        try:
            W.emit("error", f"{type(e).__name__}: {e}"[:500])
        except Exception:
            pass
        rc = 1
    sys.stdout.flush()
    os._exit(rc)
