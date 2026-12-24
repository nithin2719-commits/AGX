"""Runs inside the solver's sandbox from its first command to its last, so that what one command starts is still there for
the next: a server, a tunnel, cookies in /tmp, an open connection.

One JSON request per line on stdin, one JSON answer per line on stdout:
  {"id", "op": "run", "script", "log", "timeout", "detach"}      -> {"id", "rc", "left", "flood"}
        rc is null when it was cut off (or, with detach, still runs); left: what it started that goes on running;
        flood: it was ended because it printed too much
  {"id", "op": "open", "name", "target" | "command", "log"}      -> {"id", "text", "alive"}
  {"id", "op": "send", "name", "hex", "wait"}                    -> {"id", "text", "alive"}
  {"id", "op": "close", "name"}
"""
import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time

QUIET = 0.4                  # seconds of silence after which an answer counts as complete
MOST = 200_000               # characters of one answer
LOG_MAX = 64_000_000         # bytes of one command's output: what prints more rarely ends by itself, and would fill the disk
FLOOD = b"\n[ended: it printed more than 64 MB]\n"
LOGS = {}                    # the logs something may still write to -> whether that was ended
TALKS = {}
_LOCK = threading.Lock()
_CUTTING = threading.Lock()   # the watcher and the command's own end look at the same log


def say(**answer):
    with _LOCK:
        sys.stdout.write(json.dumps(answer) + "\n")
        sys.stdout.flush()


def processes():
    """{pid: (session, command line)} of what runs in the sandbox besides this program."""
    out = {}
    for d in os.listdir("/proc"):
        if not d.isdigit() or int(d) in (1, os.getpid()):
            continue
        try:
            with open(f"/proc/{d}/stat") as fh:
                rest = fh.read().rsplit(")", 1)[1].split()
            with open(f"/proc/{d}/cmdline", "rb") as fh:
                cmd = fh.read().replace(b"\0", b" ").decode("utf-8", "replace").strip()
        except (OSError, IndexError):
            continue
        if rest[0] not in "ZX":
            out[int(d)] = (int(rest[3]), cmd)
    return out


def end(session):
    for _ in range(5):
        mine = [p for p, (s, _) in processes().items() if s == session]
        for p in mine:
            try:
                os.kill(p, signal.SIGKILL)
            except OSError:
                pass
        if not mine:
            return
        time.sleep(0.02)


def writers(path):
    """The processes that have this file open."""
    file, out = os.stat(path), []
    for pid in processes():
        try:
            if any(os.path.samestat(os.stat(f"/proc/{pid}/fd/{fd}"), file) for fd in os.listdir(f"/proc/{pid}/fd")):
                out.append(pid)
        except OSError:
            continue
    return out


def cut(log):
    """Ends everything that writes to this log when there is too much in it. Whether it was too much."""
    with _CUTTING:                                     # half done it looks like a log that is just not too long
        if LOGS.get(log) is not False:
            return bool(LOGS.get(log))
        try:
            if os.path.getsize(log) <= LOG_MAX:
                return False
            for _ in range(5):
                mine = writers(log)
                for pid in mine:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:                    # it has just ended by itself
                        pass
                if not mine:
                    break
                time.sleep(0.02)
            os.truncate(log, LOG_MAX)
            with open(log, "ab") as fh:
                fh.write(FLOOD)
            LOGS[log] = True
            return True
        except OSError:
            return False


def watch():
    """Most often it is a menu whose input is over, asking again and again, perhaps in the background."""
    while True:
        time.sleep(0.2)
        for log, ended in list(LOGS.items()):
            if not ended:
                cut(log)


def run(r):
    before = processes()
    LOGS[r["log"]] = False
    with open(r["log"], "ab") as log:
        # from a file and not with -c: `pkill -f server.py` must not find its own command line
        p = subprocess.Popen(["bash", r["script"]], stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    try:
        rc = p.wait(r["timeout"])
    except subprocess.TimeoutExpired:
        rc = None
        if not r.get("detach"):
            end(p.pid)
            p.wait()
    known = {s for s, _ in before.values()}               # a loop from earlier has new children all the time
    left = [] if rc is None else [f"{cmd[:120]} (pid {pid})" for pid, (s, cmd) in processes().items()
                                  if pid not in before and s not in known and cmd and not cmd.startswith("bash /work/.logs/")]
    flood = cut(r["log"])
    if flood or not (left or r.get("detach")):
        LOGS.pop(r["log"], None)
    return {"rc": 128 - rc if rc is not None and rc < 0 else rc, "left": left[:6], "flood": flood}


# ------------------------------------------------------------ conversations
class Talk:
    """An open connection or a program in a terminal of its own; what it says is collected all the time."""

    def __init__(self, target, command, log):
        self.data, self.last, self.alive = bytearray(), time.monotonic(), True
        self.log, self.pid, self.sock = open(log, "ab"), 0, None
        if target:
            host, port, tls = address(target)
            self.sock = socket.create_connection((host, port), 10)
            self.sock.settimeout(None)
            if tls:
                import ssl
                ctx = ssl.create_default_context()
                ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
                self.sock = ctx.wrap_socket(self.sock, server_hostname=host)
        else:
            import pty
            import tty
            self.pid, self.fd = pty.fork()
            if not self.pid:
                try:
                    tty.setraw(0)                       # no echo, no line length limit, bytes as they are
                    os.execvp("bash", ["bash", "-c", command])
                finally:
                    os._exit(127)
        threading.Thread(target=self.hear, daemon=True).start()

    def hear(self):
        while True:
            try:
                got = self.sock.recv(65536) if self.sock else os.read(self.fd, 65536)
            except OSError:
                got = b""
            if not got:
                break
            self.data += got
            self.last = time.monotonic()
            self.log.write(got)
            self.log.flush()
            if self.log.tell() > LOG_MAX:
                self.log.write(FLOOD)
                self.log.flush()
                self.data += FLOOD
                self.close()
                break
        self.alive = False
        if self.pid:
            try:
                os.waitpid(self.pid, 0)
            except OSError:
                pass

    def send(self, data):
        if self.sock:
            self.sock.sendall(data)
        elif data == b"\x03":                            # control-C, for a program that does not come back
            os.killpg(os.tcgetpgrp(self.fd), signal.SIGINT)
        else:
            while data:
                data = data[os.write(self.fd, data):]

    def answer(self, wait):
        """What came since the last time, once it has been quiet for a moment."""
        begun = time.monotonic()
        while self.alive:
            now = time.monotonic()
            if self.data and now - self.last > QUIET or now - begun > (wait if not self.data else max(wait, 20)) or len(self.data) > MOST:
                break
            time.sleep(0.03)
        else:
            time.sleep(0.05)
        got = bytes(self.data)
        del self.data[:len(got)]
        return {"text": got.decode("utf-8", "backslashreplace")[:MOST], "alive": self.alive}

    def close(self):
        try:
            if self.sock:
                self.sock.close()
            else:
                end(self.pid)
        except OSError:
            pass


def address(target):
    """(host, port, tls) from host:port, "nc host port", ssl://host:port, ncat --ssl host port, openssl s_client -connect ..."""
    tls = bool(re.search(r"(?i)\b(ssl|tls|s_client)\b", target))
    m = re.search(r"\[([0-9a-fA-F:]+)\][:\s]+(\d{1,5})", target) or re.search(r"([\w.-]+)[:\s]+(\d{1,5})\s*(?:/|$|\s)", re.sub(r"\w+://", "", target))
    if not m:
        raise ValueError("the target must look like host:port")
    return m.group(1), int(m.group(2)), tls


def talk(r):
    name = str(r.get("name") or "1")
    old = TALKS.get(name)
    if r["op"] == "open":
        if old:
            old.close()
        TALKS[name] = old = Talk(r.get("target"), r.get("command"), r["log"])
    elif not old:
        return {"error": f"there is no open session {name!r}; open: {', '.join(sorted(TALKS)) or 'none'}"}
    elif r["op"] == "close":
        TALKS.pop(name).close()
        return {"text": "", "alive": False}
    elif r.get("hex"):
        if not old.alive:
            return dict(old.answer(0), error="it has ended, so nothing was sent; open it again")
        old.send(bytes.fromhex(r["hex"]))
    return old.answer(float(r.get("wait") or 5))


def handle(r):
    try:
        got = run(r) if r["op"] == "run" else talk(r)
    except Exception as e:
        got = {"error": f"{type(e).__name__}: {e}"}
    say(id=r.get("id"), **got)


# ------------------------------------------------------ services without a network
def bridge(port, path=""):
    """127.0.0.1:port in here is the service behind a socket file. The sandbox itself has no network then."""
    door = socket.socket()
    door.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    door.bind(("127.0.0.1", port))
    door.listen(128)

    def pump(a, b):
        try:
            while True:
                got = a.recv(65536)
                if not got:
                    break
                b.sendall(got)
        except OSError:
            pass
        try:
            b.shutdown(socket.SHUT_WR)
        except OSError:
            pass

    def serve(near):
        far = socket.socket(socket.AF_UNIX)
        with near, far:
            try:
                far.connect(path or f"/run/ctf/{port}")
            except OSError:
                return
            back = threading.Thread(target=pump, args=(far, near), daemon=True)
            back.start()
            pump(near, far)
            back.join()

    def loop():
        while True:
            try:
                near = door.accept()[0]
            except OSError:
                return
            threading.Thread(target=serve, args=(near,), daemon=True).start()
    threading.Thread(target=loop, daemon=True).start()
    return door


if __name__ == "__main__":
    threading.Thread(target=watch, daemon=True).start()
    for p in os.environ.get("CTF_PORTS", "").split():
        bridge(int(p))
    for line in sys.stdin:
        threading.Thread(target=handle, args=(json.loads(line),), daemon=True).start()
