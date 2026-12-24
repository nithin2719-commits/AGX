"""A stand-in for agx_env/agents/worker_main.py: speaks the same protocol, but its behaviour comes from a
MODE:<name> word in the task, so the process lifecycle (stop, time limit, crash, cleanup) can be tested with
real processes and no model."""
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from agx_env.agents.worker_main import watch_parent  # noqa: E402
import threading  # noqa: E402


def emit(kind, value=None):
    sys.stdout.write(json.dumps({"t": kind, "v": value}) + "\n")
    sys.stdout.flush()


payload = json.load(sys.stdin)
task, cwd = payload["task"], payload["cwd"]
mode = task.split("MODE:", 1)[1].split()[0] if "MODE:" in task else "ok"
threading.Thread(target=watch_parent, args=(os.getppid(), os._exit, 0.2), daemon=True).start()


def write(name, text="x\n"):
    with open(os.path.join(cwd, name), "w") as fh:
        fh.write(text)


emit("tool", f"pid={os.getpid()}")
if mode == "ok":
    write("made.txt", "made by the worker\n")
    emit("tool", "wrote made.txt")
    emit("delta", "all done")
    emit("end")
elif mode == "sleep":                       # does nothing for a long time
    emit("tool", "started")
    time.sleep(120)
elif mode == "partial":                     # changes a file, then hangs
    write("partial.txt", "half\n")
    emit("tool", "wrote partial.txt")
    time.sleep(120)
elif mode == "child":                       # starts a helper process in the same group, then hangs
    child = subprocess.Popen(["sleep", "120"])
    emit("tool", f"child={child.pid}")
    time.sleep(120)
elif mode == "lock":                        # killed in the middle of a git command: the lock stays
    gitdir = subprocess.run(["git", "-C", cwd, "rev-parse", "--absolute-git-dir"], capture_output=True, text=True).stdout.strip()
    open(os.path.join(gitdir, "index.lock"), "w").close()
    write("locked.txt", "work\n")
    emit("tool", "wrote locked.txt")
    time.sleep(120)
elif mode == "escape":                      # a helper in its own session: group kill cannot reach it
    esc = subprocess.Popen(["sleep", "120"], start_new_session=True)
    emit("tool", f"escaper={esc.pid}")
    time.sleep(120)
elif mode == "crash":
    sys.stderr.write("Traceback: boom, key was sk-abcdefghijklmnopqrstuvwxyz123456\n")
    sys.exit(3)
elif mode == "exit0":                       # leaves quietly without saying it finished
    emit("delta", "half an answer")
elif mode == "garbage":
    print("this is not json")
    print("{broken")
    write("g.txt")
    emit("delta", "fine")
    emit("end")
elif mode == "error":
    emit("error", "the model refused")
    emit("end")
