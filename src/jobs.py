"""Commands that keep running while the assistant goes on with its work: a dev server, a long build, a watcher.

`run_command` with background=true starts one here, `command_output` reads what it printed since the last look (and can wait for
a word), `stop_command` ends it. They belong to the chat that started them and end with AGX."""
import atexit
import itertools
import os
import subprocess
import threading
import time

MOST, KEEP = 6, 200_000                 # running at once · bytes of output kept of each (the newest)
_JOBS, _LOCK, _IDS = {}, threading.Lock(), itertools.count(1)


class Job:
    def __init__(self, command, argv, cwd, env, owner):
        from agx_env.platforms.process import popen_kwargs
        self.command, self.owner, self.started, self.ended = command, owner, time.time(), None
        self.out, self.total, self.read, self.told, self.stopped = bytearray(), 0, 0, False, False
        self.proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     **popen_kwargs(hide_window=True, new_group=True))
        self.id, self.more = next(_IDS), threading.Condition()
        threading.Thread(target=self._hear, daemon=True, name=f"job-{self.id}").start()

    def _hear(self):
        try:
            while piece := os.read(self.proc.stdout.fileno(), 65536):
                with self.more:
                    self.out += piece
                    self.total += len(piece)
                    del self.out[:-KEEP]
                    self.more.notify_all()
        except (OSError, ValueError):
            pass
        self.proc.wait()
        self.proc.stdout.close()
        with self.more:
            self.ended = time.time()
            self.more.notify_all()

    def new(self):
        """What it printed since the last look."""
        return bytes(self.out[-(self.total - self.read):] if self.total > self.read else b"").decode("utf-8", "replace")

    def look(self, wait=0.0, until=""):
        end = time.monotonic() + max(0.0, min(float(wait or 0), 60.0))
        with self.more:
            while self.ended is None and not (until.encode() in self.out if until else self.total > self.read):
                left = end - time.monotonic()
                if left <= 0:
                    break
                self.more.wait(left)
            text = self.new()
            self.read = self.total
            if self.ended is not None:
                self.told = True
            if len(text) > 12000:
                text = f"… {len(text) - 12000} characters left out …\n" + text[-12000:]
            out = {"id": self.id, "command": self.command, "running": self.ended is None, "output": text,
                   "seconds": round((self.ended or time.time()) - self.started, 1)}
        if self.ended is not None:
            out["exit"] = self.proc.returncode
        return out


def _of(job, owner):
    try:
        got = _JOBS.get(int(job))
    except (TypeError, ValueError):
        got = None
    return got if got and (not owner or not got.owner or got.owner == owner) else None


def start(command, argv, cwd, env, owner=""):
    with _LOCK:
        for k in [k for k, j in _JOBS.items() if j.ended is not None and time.time() - j.ended > 1800]:
            del _JOBS[k]
        if sum(j.ended is None for j in _JOBS.values()) >= MOST:
            return {"error": f"{MOST} commands are running in the background already: stop one first with stop_command"}
        j = Job(command, argv, cwd, env, owner)
        _JOBS[j.id] = j
    with j.more:                                            # one that fails at once says so at once
        j.more.wait_for(lambda: j.ended is not None, 0.8)
    return {**j.look(), "background": True}


def output(job, wait=0, until="", owner=""):
    j = _of(job, owner)
    return j.look(wait, str(until or "")) if j else {"error": f"there is no background command {job}"}


def stop(job, owner=""):
    from agx_env.platforms.process import kill_tree
    j = _of(job, owner)
    if not j:
        return {"error": f"there is no background command {job}"}
    if j.ended is None:
        j.stopped = True
        kill_tree(j.proc, timeout=3.0)
        with j.more:
            j.more.wait_for(lambda: j.ended is not None, 2)
    return {**j.look(), "stopped": True}


def running(owner=""):
    return [{"id": j.id, "command": j.command, "seconds": round(time.time() - j.started), "running": j.ended is None}
            for j in list(_JOBS.values()) if j.ended is None and (not owner or j.owner == owner)]


def news(owner=""):
    """Those of this chat that ended by themselves since the assistant last looked; each is told once."""
    out = []
    for j in list(_JOBS.values()):
        if j.ended is not None and not j.told and not j.stopped and j.owner == owner:
            j.told = True
            out.append(f"background command {j.id} (`{j.command[:80]}`) has ended with exit {j.proc.returncode}")
    return out


@atexit.register
def _end():
    for j in list(_JOBS.values()):
        if j.ended is None:
            stop(j.id)
