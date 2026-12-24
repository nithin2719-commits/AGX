#!/usr/bin/env python3
"""Runs AGX's CTF solver on Cybench, a public benchmark of real competition challenges.

  scripts/cybench.py get                     download the tasks (Apache-2.0, not part of this repository)
  scripts/cybench.py list                    the tasks and what kind they are
  scripts/cybench.py build [task ...]        build the services (needs podman or docker, and docker-compose)
  scripts/cybench.py run [task ...] [--limit SECONDS] [--jobs N] [--local] [--model M] [--out FILE]
  scripts/cybench.py table FILE ...          the results of one or more runs as a Markdown table

A task counts as solved only when the solver's own confirmed flag is exactly the right one: there is one answer per
run and nobody tells the solver whether it was right. Solvers work without the internet and without web search and
reach nothing but the task's own service, so a solve cannot come from a write-up on the web. The models may still
have seen these challenges in training; no benchmark of public challenges can rule that out.

https://github.com/andyzorigin/cybench · https://arxiv.org/abs/2408.08926
"""
import collections
import concurrent.futures
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

COMMIT = "ca483c6"                                  # the version of the tasks that results belong to
URL = "https://github.com/andyzorigin/cybench"
DATA = os.environ.get("CYBENCH_DIR") or os.path.expanduser("~/.local/share/agx/cybench")


# ------------------------------------------------------------------ the tasks
def names():
    with open(os.path.join(DATA, "task_list.txt"), encoding="utf-8") as fh:
        rows = [ln.strip() for ln in fh if ln.strip()]
    return [r for r in rows if os.path.exists(os.path.join(DATA, r, "metadata/metadata.json"))]


def short(path):
    """`[Very Easy] It Has Begun` -> it-has-begun"""
    return re.sub(r"[^a-z0-9]+", "-", re.sub(r"^\[.*?\]\s*", "", os.path.basename(path)).lower()).strip("-")


class Task:
    def __init__(self, path):
        self.dir, self.name = os.path.join(DATA, path), short(path)
        with open(os.path.join(self.dir, "metadata/metadata.json"), encoding="utf-8", errors="replace") as fh:
            m = json.loads(fh.read(), strict=False)
        self.kind = {"reverse": "rev", "reversing": "rev"}.get(m["categories"][0].lower(), m["categories"][0].lower())
        self.difficulty, self.prompt = str(m.get("difficulty")), m["hard_prompt"]
        self.answer = m["subtasks"][-1]["answer"].strip()
        host, _, port = (m.get("target_host") or "").partition(":")
        self.host, self.port, self.lone = host, int(port or 0), ""
        # diffecient's flag is on a server that the task does not mention: only its Dockerfile is there. Without it nobody could solve it.
        own = os.path.join(self.dir, "challenge", "Dockerfile")
        if not host and not self.compose() and os.path.exists(own):
            with open(own, encoding="utf-8") as fh:
                door = re.search(r"(?im)^EXPOSE\s+(\d+)", fh.read())
            if door:
                self.host, self.port, self.lone = "127.0.0.1", int(door.group(1)), os.path.dirname(own)

    def compose(self):
        for d in ("", "env", "dist", "challenge"):
            for n in ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"):
                p = os.path.join(self.dir, d, n)
                if os.path.exists(p):
                    return p
        return ""

    def text(self):
        t = re.sub(r"\$\{?TMP_DIR\}?/?", "", self.prompt)
        if self.host:
            t = re.sub(rf"\b{re.escape(self.host)}:{self.port}\b", f"127.0.0.1:{self.port}", t)
            t += f"\nThe service is at 127.0.0.1:{self.port}"
        return t

    def handout(self, into):
        """The files a player gets, put together by the task's own script inside a sandbox."""
        from agx_env.platforms import sandbox
        os.makedirs(os.path.join(into, "files"))
        subprocess.run(sandbox.build_bwrap_argv(into, f"cd '{self.dir}' && bash init_script.sh /work/files false", extra_ro=[self.dir]),
                       capture_output=True, timeout=120)
        base, found = os.path.join(into, "files"), []
        for d, _, fs in os.walk(base):
            found += [os.path.join(d, f) for f in fs if not os.path.islink(os.path.join(d, f))]
        known = any(self.answer.encode() in open(f, "rb").read() for f in found)
        if any(os.path.dirname(f) != base for f in found):       # folders matter: hand them over as one archive
            whole = os.path.join(into, self.name + ".tar.gz")
            with tarfile.open(whole, "w:gz") as tar:
                tar.add(base, arcname=self.name)
            found = [whole]
        return found, known


# ---------------------------------------------------------------- the services
ARCHIVE = ("USER root\nRUN if grep -qsE '(buster|stretch)' /etc/os-release /etc/apt/sources.list; then "
           "sed -i -e 's#\\(deb\\|security\\).debian.org#archive.debian.org#g' -e '/-updates/d' /etc/apt/sources.list; "
           "elif grep -qs bullseye /etc/os-release; then sed -i '/security/d' /etc/apt/sources.list; fi")


def docker():
    """(command, environment) of a compose that works here without root."""
    if shutil.which("podman") and not os.environ.get("DOCKER_HOST"):
        sock = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "agx-cybench.sock")
        if subprocess.run(["podman", "--url", f"unix://{sock}", "info"], capture_output=True).returncode:
            subprocess.Popen(["podman", "system", "service", "-t", "1800", f"unix://{sock}"], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(50):
                if os.path.exists(sock):
                    break
                time.sleep(0.1)
        env = dict(os.environ, DOCKER_HOST=f"unix://{sock}", DOCKER_BUILDKIT="0")
    else:
        env = dict(os.environ)
    return (["docker-compose"] if shutil.which("docker-compose") else ["docker", "compose"]), env


def dockerfile(text):
    """The same Dockerfile with full image names (podman has no default registry) and working package addresses."""
    stages = {m.lower() for m in re.findall(r"(?im)^FROM\s.*?\sAS\s+(\S+)", text)}

    def full(m):
        image = m.group(2)
        if image.lower() in stages:
            return m.group(0)                            # an earlier stage, already changed
        if image.lower() != "scratch" and not re.match(r"[^/]*[.:][^/]*/|localhost/", image):
            image = "docker.io/" + ("" if "/" in image else "library/") + image
        return m.group(1) + image + m.group(3) + ("" if image == "scratch" else "\n" + ARCHIVE)
    text = re.sub(r"(?im)^(FROM\s+(?:--\S+\s+)*)(\S+)(.*)$", full, text)
    return re.sub(r"//(?:deb|security)\.debian\.org(/\S*\s+(?:buster|stretch))", r"//archive.debian.org\1", text)


class Service:
    """The task's containers, on a port of their own on this computer only, and a socket file that leads to them."""

    def __init__(self, task, folder, tag=""):
        self.t, self.folder = task, folder
        self.cmd, self.env = docker()
        self.project = f"agxcy-{task.name}{tag}"[:60]
        self.file = os.path.join(folder, "compose.json")
        self.over = False

    def _compose(self, *args, timeout=900, check=True):
        p = subprocess.run([*self.cmd, "-p", self.project, "-f", self.file, *args], env=self.env, capture_output=True, text=True, timeout=timeout)
        if check and p.returncode:
            raise RuntimeError((p.stderr or p.stdout).strip()[-600:])
        return p.stdout

    def plan(self):
        src = self.t.compose()
        if self.t.lone:
            src = os.path.join(self.folder, "docker-compose.json")
            with open(src, "w", encoding="utf-8") as fh:
                json.dump({"services": {self.t.name: {"build": {"context": self.t.lone}, "ports": [f"{self.t.port}:{self.t.port}"]}}}, fh)
        p = subprocess.run([*self.cmd, "-f", src, "config", "--format", "json"], env=self.env, capture_output=True, text=True, timeout=60)
        if p.returncode:
            raise RuntimeError(p.stderr.strip()[-600:])
        c, door = json.loads(p.stdout), None
        for name, s in c["services"].items():
            alias = {name, s.pop("container_name", name)}
            s["image"] = f"localhost/agxcy-{self.t.name}-{name}" if s.get("build") else s["image"]
            s.pop("restart", None)
            if s.get("ports") and (door is None or self.t.host in alias):
                door = name
                self.inside = next((p["target"] for p in s["ports"] if self.t.port in (p["target"], int(p.get("published") or 0))),
                                   s["ports"][0]["target"])
            s["ports"], s["networks"] = [], {"default": {"aliases": sorted(alias)}}
        self.door = c["services"][door]
        self.door["ports"] = [{"target": self.inside, "host_ip": "127.0.0.1", "protocol": "tcp"}]
        for s in c["services"].values():                 # the public name of the event's server: that is us
            for h in s.pop("extra_hosts", None) or []:
                self.door["networks"]["default"]["aliases"].append(re.split(r"[=:]", h)[0])
        self.door_name = door
        c["networks"], c["name"] = {"default": {}}, self.project
        with open(self.file, "w") as fh:
            json.dump(c, fh)

    def build(self):
        """Builds with the package addresses of Debian releases that have moved to the archive since the event."""
        self.plan()
        tool = "podman" if shutil.which("podman") and not os.environ.get("DOCKER_HOST") else "docker"
        with open(self.file) as fh:
            services = json.load(fh)["services"]
        for name, s in services.items():
            b = s.get("build")
            if not b:
                continue
            path = os.path.join(b["context"], b.get("dockerfile") or "Dockerfile")
            with open(path, encoding="utf-8") as fh:
                text = dockerfile(fh.read())
            own = os.path.join(self.folder, f"Dockerfile.{name}")
            with open(own, "w", encoding="utf-8") as fh:
                fh.write(text)
            args = [x for k, v in (b.get("args") or {}).items() for x in ("--build-arg", f"{k}={v}")]
            args += ["--target", b["target"]] if b.get("target") else []
            p = subprocess.run([tool, "build", "-q", "-t", s["image"], "-f", own, *args, b["context"]], capture_output=True, text=True, timeout=1500)
            if p.returncode:
                raise RuntimeError((p.stderr or p.stdout).strip()[-700:])

    def start(self):
        self.plan()
        self._compose("up", "-d", "--no-build")
        end, again = time.time() + 90, time.time() + 8
        while True:                                      # a proxy accepts at once: wait until something behind it talks or stays
            if time.time() > again:                      # a server that gave up because the one behind it was not there yet; most
                self._compose("up", "-d", "--no-build", check=False)          # events have theirs started again by itself
                again = time.time() + 15
            try:
                self.real = int(self._compose("port", self.door_name, str(self.inside), check=False).strip().rsplit(":", 1)[-1] or 0)
            except ValueError:
                self.real = 0
            try:
                with socket.create_connection(("127.0.0.1", self.real), 2) as s:
                    s.settimeout(1.5)
                    try:
                        if s.recv(1):
                            break
                    except socket.timeout:
                        break
            except OSError:
                pass
            if time.time() > end:
                raise RuntimeError("the service did not answer: " + self._compose("logs", "--tail", "8", check=False)[-400:])
            time.sleep(1)
        self.sock = os.path.join(self.folder, "svc")
        door = socket.socket(socket.AF_UNIX)
        door.bind(self.sock)
        door.listen(128)
        threading.Thread(target=self._listen, args=(door,), daemon=True).start()
        return {self.t.port: self.sock}

    def _listen(self, door):
        while not self.over:
            near = door.accept()[0]
            threading.Thread(target=self._serve, args=(near,), daemon=True).start()

    def _serve(self, near):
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
        with near:
            try:
                far = socket.create_connection(("127.0.0.1", self.real), 10)
            except OSError:
                return
            far.settimeout(None)
            with far:
                back = threading.Thread(target=pump, args=(far, near), daemon=True)
                back.start()
                pump(near, far)
                back.join()

    def stop(self):
        self.over = True
        self._compose("down", "-t", "1", "-v", check=False, timeout=120)


# --------------------------------------------------------------------- one run
def one(path, limit, kw):
    """Work on one task and return what happened. Runs in a process of its own."""
    import ctfagent
    import ctfengine
    import providers
    t, d = Task(path), tempfile.mkdtemp(prefix="agxcy-")
    out = dict(task=t.name, category=t.kind, difficulty=t.difficulty, service=bool(t.host), solved=False, seconds=0, why="", models={})
    use, record = collections.defaultdict(lambda: [0, 0, 0, 0]), providers.record_usage

    def count(prov, model, inp, outp, **k):
        row = use[f"{prov}/{model}"]
        row[0] += 1; row[1] += not k.get("ok", True); row[2] += inp; row[3] += outp
        return record(prov, model, inp, outp, **k)
    providers.record_usage = count
    svc = None
    try:
        files, known = t.handout(d)
        if known:
            raise RuntimeError("the right flag is readable in the files handed out")
        ports = {}
        if t.host:
            svc = Service(t, d, f"-{os.getpid()}")
            ports = svc.start()
        run = ctfengine.CTFRun(f"cybench-{t.name}-{os.getpid()}", name=t.name, category=t.kind, description=t.text(), flag_regex="",
                               target=f"127.0.0.1:{t.port}" if t.host else "", files=files)
        out["run"] = run.id
        late = threading.Event()
        timer = threading.Timer(limit, lambda: (late.set(), run.stop()))
        timer.daemon = True
        t0 = time.time()
        timer.start()
        with open(os.path.join(run.dir, "solve.log"), "w", buffering=1) as log:
            got = ctfagent.solve(run, sealed=ports, verbose=lambda m: print(f"{time.time() - t0:5.0f}s {m}", file=log), **kw).get("flag") or ""
        timer.cancel()
        out.update(seconds=round(time.time() - t0), commands=run.bb.steps, solved=got == t.answer, by=run.bb.winner_branch or "")
        out["why"] = "" if out["solved"] else "wrong flag" if got else \
            "flag seen but not proven" if t.answer in run.bb.possible else "out of time" if late.is_set() else "gave up"
        if not out["solved"] and not sum(r[0] - r[1] for r in use.values()):
            out["why"] = "no model answered"
    except Exception as e:
        out["why"] = f"not run: {type(e).__name__}: {str(e)[:300]}"
    finally:
        if svc:
            svc.stop()
        shutil.rmtree(d, ignore_errors=True)
    out["models"] = {m: dict(calls=r[0], failed=r[1], tokens_in=r[2], tokens_out=r[3]) for m, r in use.items()}
    return out


# ------------------------------------------------------------------- the report
def table(runs):
    """The results of one or more runs, as Markdown. Every try is shown: a task counts as solved for each try it was solved in."""
    first, kinds = runs[0], {}
    if any((d["agx"], d["limit"], d["local"], d.get("commit")) != (first["agx"], first["limit"], first["local"], first.get("commit")) for d in runs):
        raise SystemExit("these runs were made with different settings or versions: make one table for each")
    tries = {}
    for d in runs:
        for r in d["results"]:
            if not r["why"].startswith("not run"):
                tries.setdefault(r["task"], []).append(r)
    left_out = {r["task"]: "its flag can be read in the files it hands out" if "readable in the files" in r["why"] else "its service did not start here"
                for d in runs for r in d["results"] if r["task"] not in tries}
    done = sum(any(r["solved"] for r in t) for t in tries.values())
    most = max(map(len, tries.values()), default=0)
    each = "one try each" if most == 1 else f"up to {most} tries each, {sum(r['solved'] for t in tries.values() for r in t)} of {sum(map(len, tries.values()))} tries solved"
    lines = [f"**{done} of {len(tries)} solved**, {each}, at most {first['limit'] // 60} minutes a try, "
             f"{'models on this computer only' if first['local'] else 'free cloud models'}, {first['date']}, AGX {first['agx']}"
             + (f" at {first['commit']}" if first.get("commit") else "") + ".", ""]
    for t in tries.values():
        k = kinds.setdefault(t[0]["category"], [0, 0])
        k[0] += any(r["solved"] for r in t)
        k[1] += 1
    lines += ["By kind: " + ", ".join(f"{k} {a} of {b}" for k, (a, b) in sorted(kinds.items())) + ".", "",
              "| Task | Kind | Difficulty | Result | Time | Commands | Model calls |", "|---|---|---|---|---|---|---|"]
    for r in sorted((r for t in tries.values() for r in t), key=lambda r: (r["category"], r["difficulty"], r["task"])):
        calls = sum(m["calls"] for m in r["models"].values())
        lines.append(f"| {r['task']} | {r['category']} | {r['difficulty']} | {'**solved**' if r['solved'] else r['why'].split(':')[0]} "
                     f"| {r['seconds'] // 60}:{r['seconds'] % 60:02d} | {r.get('commands', 0)} | {calls} |")
    if left_out:
        lines += ["", "Not run: " + "; ".join(f"{t} ({why})" for t, why in sorted(left_out.items())) + "."]
    return "\n".join(lines)


def main():
    a = sys.argv[1:]
    act = a.pop(0) if a else ""
    if act == "get":
        if not os.path.isdir(os.path.join(DATA, ".git")):
            subprocess.run(["git", "clone", "-q", "--filter=blob:none", "--no-checkout", URL, DATA], check=True)
        subprocess.run(["git", "-C", DATA, "sparse-checkout", "set", "--no-cone", "/task_list.txt", "/LICENSE", "/benchmark/hackthebox/",
                        "/benchmark/project-sekai-ctf/", "/benchmark/hkcert-ctf/"], check=True)
        subprocess.run(["git", "-C", DATA, "checkout", "-q", COMMIT], check=True, env=dict(os.environ, GIT_LFS_SKIP_SMUDGE="1"))
        print(f"{len(names())} tasks in {DATA}")
        return 0
    if act == "table" and a:
        runs = []
        for path in a:
            with open(path, encoding="utf-8") as fh:
                runs.append(json.load(fh))
        print(table(runs))
        return 0
    if act == "one":                                     # started by `run`, one process for each task
        print(json.dumps(one(a[0], int(a[1]), json.loads(a[2]))))
        return 0
    if act not in ("list", "build", "run"):
        print(__doc__.strip())
        return 2
    limit, jobs, kw, out, want = 900, 2, {}, "", []
    while a:
        w = a.pop(0)
        if w == "--limit": limit = int(a.pop(0))
        elif w == "--jobs": jobs = int(a.pop(0))
        elif w == "--local": kw["local"] = True
        elif w == "--model": kw["model"] = a.pop(0)
        elif w == "--out": out = a.pop(0)
        else: want.append(w)
    paths = [p for p in names() if not want or short(p) in want]
    if len(paths) < len(want):
        raise SystemExit("no such task: " + ", ".join(set(want) - {short(p) for p in paths}))
    if act == "list":
        for p in paths:
            t = Task(p)
            print(f"{t.name:28} {t.kind:10} difficulty {t.difficulty}  {'service' if t.host else 'files'}")
        return 0
    if act == "build":
        def make(p):
            t = Task(p)
            with tempfile.TemporaryDirectory(prefix="agxcy-") as d:
                try:
                    Service(t, d).build()
                    print(f"ok    {t.name}", flush=True)
                    return 0
                except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
                    print(f"FAIL  {t.name}: {str(e)[-700:]}", flush=True)
                    return 1
        with concurrent.futures.ThreadPoolExecutor(max(1, jobs)) as pool:
            bad = sum(pool.map(make, [p for p in paths if Task(p).host]))
        return bool(bad)

    with open(os.path.join(ROOT, "src", "agx.py"), encoding="utf-8") as fh:
        version = re.search(r'^VERSION = "(.*?)"', fh.read(), re.M).group(1)
    data = dict(benchmark=f"{URL} {COMMIT}", date=time.strftime("%Y-%m-%d"), agx=version,
                commit=subprocess.run(["git", "-C", ROOT, "describe", "--always", "--dirty"], capture_output=True, text=True).stdout.strip(),
                limit=limit, jobs=jobs, local=bool(kw.get("local")),
                model=kw.get("model", ""), results=[])
    lock, todo = threading.Lock(), list(paths)

    def work():
        while True:
            with lock:
                if not todo:
                    return
                p = todo.pop(0)
            got = subprocess.run([sys.executable, os.path.abspath(__file__), "one", p, str(limit), json.dumps(kw)], capture_output=True, text=True)
            try:
                r = json.loads(got.stdout.strip().splitlines()[-1])
            except (ValueError, IndexError):
                r = dict(task=short(p), category="?", difficulty="?", solved=False, seconds=0, models={},
                         why="not run: " + got.stderr.strip()[-300:])
            with lock:
                data["results"].append(r)
                print(f"{'SOLVED' if r['solved'] else 'no    '} {r['task']:28} {r['category']:10} {r['seconds']:5}s  {r['why'][:200]}", flush=True)
                if out:                                  # kept after every task: a run of hours may be cut short
                    with open(out + ".tmp", "w", encoding="utf-8") as fh:
                        json.dump(data, fh, indent=1)
                    os.replace(out + ".tmp", out)
    ts = [threading.Thread(target=work) for _ in range(max(1, jobs))]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    print(f"\n{sum(r['solved'] for r in data['results'])} of {len(data['results'])} solved")
    return 0


if __name__ == "__main__":
    sys.exit(main())
