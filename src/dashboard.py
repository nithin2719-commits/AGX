#!/usr/bin/env python3
"""Live GUI for the agent team. Run:  python3 src/dashboard.py  ->  http://localhost:8765

Shows every project: what each agent is doing, the plan you gave them, the tasks,
and the full text of their planning meetings and work logs.
"""
import http.server, socketserver, json, os, shutil, sys, subprocess, re, html, hmac, secrets, hashlib, threading, time
from http.cookies import SimpleCookie
from urllib.parse import parse_qs, urlparse

from agx_env.core.config import restrict_private_permissions
from agx_env.core.paths import app_files_dir as _app_files_dir, state_dir as _agx_state_dir

from agx_env.core.paths import home as _agx_home

BASE = _agx_home()
# Settings, logs and the project list sit next to the code in a source checkout; when AGX
# runs from an installed package they go to the user data directory, never site-packages.
APP_FILES = _app_files_dir(BASE)
LOGDIR = os.path.join(APP_FILES, "logs")
PORT = int(os.environ.get("AGX_PORT", "8765"))
AGENTS = ("claude", "agy")
# GitHub accounts that belong to the user, so the project scanner can tell
# their own repos apart from cloned third-party tools.
MINE = {"nithin2719-commits", "nithin2729-commits", "xcaptain09", "mano-dev-01"}
SETTINGS = os.path.join(APP_FILES, "settings.json")
TOKEN_FILE = os.path.join(_agx_state_dir(BASE), "token")
LOCAL_HOSTS = {"localhost", "127.0.0.1"}
MAX_BODY = 12_000_000          # an attached image for the Workspace tab
_SHUTDOWN = threading.Event()


def load_token():
    """The secret every POST must carry in X-AGX-Token. Created once, mode 600."""
    os.makedirs(os.path.dirname(TOKEN_FILE), exist_ok=True)
    try:
        fd = os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_urlsafe(32) + "\n")
    except FileExistsError:
        pass
    restrict_private_permissions(TOKEN_FILE)
    with open(TOKEN_FILE, encoding="utf-8") as f:
        tok = f.read().strip()
    if len(tok) < 32:
        raise SystemExit(f"{TOKEN_FILE} is too short; delete it to make a new one")
    return tok


TOKEN = load_token()

# Remote access over Tailscale. tailnet.sh runs `tailscale serve`, which
# proxies https://<machine>.<tailnet>.ts.net to this loopback port and adds
# forwarding headers, and writes that name to state/tailnet-host. A request
# that carries forwarding headers is remote: it must name the tailnet host and
# carry the session cookie from /login. Plain localhost needs no sign-in.
TAILNET_FILE = os.path.join(_agx_state_dir(BASE), "tailnet-host")
FORWARDED = ("X-Forwarded-For", "X-Forwarded-Host", "X-Forwarded-Proto", "Forwarded",
             "Tailscale-User-Login")
# The cookie is derived from the token, so a new token signs everyone out.
SESSION = hmac.new(TOKEN.encode(), b"agx-session-v1", hashlib.sha256).hexdigest()
SESSION_AGE = 30 * 24 * 3600
FONTS = ("atkinson", "jetbrains-mono", "orbitron")      # the page's own typefaces, web/fonts/*.woff2
PUBLIC = {"/login", "/app.css", *(f"/fonts/{f}.woff2" for f in FONTS)}      # what a signed-out remote browser may load
_TAILNET = {"mtime": None, "hosts": frozenset()}


def tailnet_hosts():
    """Names the tailnet may use. Empty when remote access is off."""
    try:
        m = os.path.getmtime(TAILNET_FILE)
    except OSError:
        return frozenset()
    if m != _TAILNET["mtime"]:
        names = {l.strip().lower().rstrip(".") for l in read(TAILNET_FILE, 2000).splitlines()}
        _TAILNET.update(mtime=m, hosts=frozenset(n for n in names if n))
    return _TAILNET["hosts"]

_MODEL_CACHE = {"t": 0, "v": None}


def discover_models():
    """Ask each CLI what it can actually run, instead of hardcoding a guess.

    agy publishes a real list via `agy models` (effort is baked into the model
    id, e.g. -low/-medium/-high). Claude Code takes aliases plus a separate
    reasoning-effort setting, so we build the combinations it accepts.
    """
    # `agy models` takes ~4.5 s, and /api is polled every few seconds: once a
    # list is known it is served as is and refreshed on a thread when stale, so
    # the page never waits on it (it used to stall every 10 minutes).
    if _MODEL_CACHE["v"]:
        if time.time() - _MODEL_CACHE["t"] >= 600 and not _MODEL_CACHE.get("busy"):
            _MODEL_CACHE["busy"] = True
            threading.Thread(target=_find_models, daemon=True).start()
        return _MODEL_CACHE["v"]
    return _find_models()


def _find_models():
    claude = []
    for mid, note in (("haiku", "fastest, cheapest"),
                      ("sonnet", "balanced"),
                      ("opus", "strongest")):
        for eff, elabel in (("", "default"), ("low", "low effort"),
                            ("medium", "medium effort"), ("high", "high effort")):
            claude.append({
                "id": f"{mid}|{eff}" if eff else mid,
                "label": f"{mid.title()}" + (f" · {eff}" if eff else ""),
                "note": note if not eff else elabel,
            })

    agy = []
    try:
        from agx_env.core.net import is_offline_env
        if is_offline_env():        # agy is a cloud CLI in its own process: the offline guard cannot see it
            raise RuntimeError("offline")
        out = subprocess.run(["agy", "models"], capture_output=True, text=True,
                             timeout=30).stdout
        for line in out.splitlines():
            if "\t" in line:
                mid, label = line.split("\t", 1)
                mid, label = mid.strip(), label.strip()
                if mid and not mid.lower().startswith("fetching"):
                    agy.append({"id": mid, "label": label, "note": ""})
    except Exception:
        pass
    if not agy:
        agy = [{"id": "gemini-3.1-pro-high", "label": "Gemini 3.1 Pro (High)",
                "note": "fallback - `agy models` unavailable"}]

    v = {"claude": claude, "agy": agy}
    _MODEL_CACHE.update({"t": time.time(), "v": v, "busy": False})
    return v


def settings():
    try:
        with open(SETTINGS, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {"model_claude": "", "model_agy": "", "session_note": ""}


def who():
    """The name to greet: the one chosen with `agx name`, else the account's first name, else its login."""
    from agx_env.platforms.system import chosen_name, current_user
    if chosen_name():
        return chosen_name()
    if os.name != "nt":
        try:
            import pwd
            rec = pwd.getpwuid(os.getuid())
            name = (rec.pw_gecos or "").split(",")[0].split()
            if name or rec.pw_name:
                return (name[0] if name else rec.pw_name).capitalize()
        except Exception:
            pass
    return current_user().capitalize()


# What cycle.sh's lines mean, for the Crew page's "last auto cycle" line. A
# cycle that only ever said "nothing to do" while its check was broken went
# unseen for weeks, so problems are pulled out and shown.
_CYCLE_HEAD = re.compile(r"^=== (.+): (\d+) task\(s\) waiting ===$")
_CYCLE_BAD = re.compile(r"integer expected|produced nothing|quota|No such file|not found|!!|Traceback", re.I)


def last_cycle():
    """{"at", "done", "projects": [{"name", "waiting", "did", "problem"}]} from
    logs/cycle-last.log, or None before the first logged cycle."""
    path = os.path.join(LOGDIR, "cycle-last.log")
    try:
        at = os.path.getmtime(path)
        lines = read(path, 400_000).splitlines()
    except OSError:
        return None
    projects, cur = [], None
    for line in lines:
        m = _CYCLE_HEAD.match(line)
        if m:
            cur = {"name": m[1], "waiting": int(m[2]), "did": "work", "problem": ""}
            projects.append(cur)
            continue
        if cur is None:
            continue
        s = line.strip()
        m = re.match(r"meeting produced (\d+) task", s)
        if m:
            cur["did"], cur["made"] = "meeting", int(m[1])
        elif s.startswith("nothing to do"):
            cur["did"] = "nothing"
        if not cur["problem"] and _CYCLE_BAD.search(s):
            cur["problem"] = s[:160]
    return {"at": at, "done": any(l.startswith("=== cycle complete") for l in lines), "projects": projects}


def save_settings(d):
    cur = settings()
    cur.update(d)
    with open(SETTINGS, "w") as f:
        json.dump(cur, f, indent=2)
    return cur


def all_projects():
    """Every registered project as (path, active). Paused ones are '#'-prefixed
    in projects.conf - they must still be visible, just clearly marked."""
    f = os.path.join(APP_FILES, "projects.conf")
    if not os.path.exists(f):
        return []
    out = []
    with open(f, encoding="utf-8") as fh:
        for l in fh:
            l = l.strip()
            if not l:
                continue
            active = not l.startswith("#")
            path = l.lstrip("#").strip()
            if path and os.path.isdir(path):
                out.append((path, active))
    return out


def projects():
    return [p for p, active in all_projects() if active]


def git(proj, *a):
    try:
        return subprocess.run(["git", "-C", proj, *a], capture_output=True,
                              text=True, timeout=10).stdout.strip()
    except Exception:
        return ""


def read(p, limit=200000):
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            return f.read(limit)
    except OSError:
        return ""


def pick_remote(proj):
    """Choose the remote that actually belongs to the user.

    A repo can have several remotes (a fork, a collaborator's, an old one).
    Blindly using 'origin' showed someone else's fork as if it were theirs, so
    prefer a remote whose GitHub owner is one of the user's accounts.
    """
    out = git(proj, "remote", "-v")
    remotes = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] not in remotes:
            remotes[parts[0]] = parts[1]
    if not remotes:
        return "", ""
    # An explicit choice always wins over any heuristic: write the remote name
    # into .agent-team/remote when a repo has several and only one is correct.
    pin = read(os.path.join(proj, ".agent-team", "remote"), 200).strip()
    if pin and pin in remotes:
        return pin, remotes[pin]
    owned = []
    for nm, url in remotes.items():
        m = re.search(r"github\.com[:/]([^/]+)/", url)
        if m and m.group(1).lower() in MINE:
            owned.append((nm, url))
    if owned:
        # Prefer a remote the current branch actually tracks, else the first.
        up = git(proj, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
        tracked = up.split("/")[0] if up and "/" in up else ""
        for nm, url in owned:
            if nm == tracked:
                return nm, url
        return owned[0]
    if "origin" in remotes:
        return "origin", remotes["origin"]
    return next(iter(remotes.items()))


def graph_stats(name):
    """Facts and commits the graph memory holds. Never fatal if Neo4j is down."""
    try:
        sys.path.insert(0, os.path.join(BASE, "crew", "graph"))
        from neo4j import GraphDatabase
        from agx_env.core.credentials import neo4j_auth
        auth, _why = neo4j_auth(BASE)
        if auth is None:                       # no password configured: the graph is simply off
            return {"facts": 0, "commits": 0, "up": False}
        uri = os.environ.get("NEO4J_URI", "bolt://127.0.0.1:7687")
        with GraphDatabase.driver(uri, auth=auth) as d, d.session() as s:
            f = s.run("MATCH (f:Fact)-[:ABOUT]->(:Project {name:$n}) RETURN count(f) AS c",
                      n=name).single()["c"]
            c = s.run("MATCH (x:Commit)-[:IN]->(:Project {name:$n}) RETURN count(x) AS c",
                      n=name).single()["c"]
        return {"facts": f, "commits": c, "up": True}
    except Exception:
        return {"facts": 0, "commits": 0, "up": False}


def collect():
    data = []
    for p, active in all_projects():
        mem = os.path.join(p, ".agent-team")
        name = os.path.basename(p)
        e = {"name": name, "path": p, "active": active, "agents": {},
             "commits": [], "progress": [],
             "tasks": {"done": 0, "todo": 0, "doing": 0}, "next_task": "",
             "plan": "", "talks": [], "logs": []}

        for a in AGENTS:
            sf = os.path.join(mem, f"status-{a}.json")
            if os.path.exists(sf):
                try:
                    with open(sf, encoding="utf-8") as fh:
                        st = json.load(fh)
                    # A "working" status is only real if the process still exists.
                    st["running"] = bool(st.get("pid")) and alive(st["pid"])
                    if st.get("state") == "working" and not st["running"]:
                        st["state"] = "stopped"
                        st["task"] = "(process gone)"
                    e["agents"][a] = st
                except Exception:
                    pass

        log = git(p, "log", "--oneline", "-8")
        e["commits"] = log.splitlines() if log else []

        # Who has actually done how much work. Commit prefixes are unreliable now
        # that agents follow each project's own convention, so count the runs the
        # workers themselves recorded in PROGRESS.md.
        prog = read(os.path.join(mem, "PROGRESS.md"), 200000)
        done = re.findall(r"^- .*?\|\s*(claude|agy)\s*\|\s*(.*)$", prog, re.M)
        e["work"] = {
            "claude": sum(1 for a, t in done if a == "claude" and "(no commit)" not in t),
            "agy": sum(1 for a, t in done if a == "agy" and "(no commit)" not in t),
            "failed": sum(1 for _, t in done if "(no commit)" in t),
        }
        allmsg = git(p, "log", "--pretty=%s")
        e["work"]["total"] = len(allmsg.splitlines()) if allmsg else 0

        # --- GitHub / remote status -------------------------------------
        rname, remote = pick_remote(p)
        branch = git(p, "rev-parse", "--abbrev-ref", "HEAD") or "?"
        gh = {"connected": bool(remote), "url": remote, "branch": branch,
              "remote_name": rname, "web": "", "ahead": 0, "behind": 0,
              "upstream": "", "dirty": 0}
        if remote:
            web = remote
            if web.startswith("git@"):                 # git@github.com:u/r.git
                web = "https://" + web[4:].replace(":", "/", 1)
            gh["web"] = re.sub(r"\.git$", "", web)
            up = git(p, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
            if up and "fatal" not in up:
                gh["upstream"] = up
                counts = git(p, "rev-list", "--left-right", "--count", f"{up}...HEAD")
                parts = counts.split()
                if len(parts) == 2:
                    gh["behind"], gh["ahead"] = int(parts[0]), int(parts[1])
        gh["dirty"] = len([l for l in git(p, "status", "--porcelain").splitlines() if l])
        e["github"] = gh

        # what the shared graph memory holds for this project
        e["graph"] = graph_stats(name)

        # does a graphify code graph exist, and how big is it?
        gj = os.path.join(p, "graphify-out", "graph.json")
        e["codegraph"] = {"built": os.path.exists(gj), "nodes": 0}
        if e["codegraph"]["built"]:
            try:
                with open(gj, encoding="utf-8") as fh:
                    e["codegraph"]["nodes"] = len(json.load(fh).get("nodes", []))
            except Exception:
                pass

        pl = read(os.path.join(mem, "PLAN.md"), 20000)
        e["plan_raw"] = pl
        if pl and "(nothing yet" not in pl:
            e["plan"] = pl[:4000]

        bl = os.path.join(mem, "backlog.md")
        if os.path.exists(bl):
            t = read(bl)
            e["tasks"]["done"] = len(re.findall(r"^- \[x\]", t, re.M))
            e["tasks"]["doing"] = len(re.findall(r"^- \[~\]", t, re.M))
            todo = re.findall(r"^- \[ \] *(.*)$", t, re.M)
            e["tasks"]["todo"] = len(todo)
            e["next_task"] = todo[0] if todo else ""
            # The task lists (state + text): what is open comes first in line, then the latest that got done.
            # (The first 60 lines of an old backlog are all finished: the queue came up empty with work waiting.)
            tasks = [{"state": st.strip() or " ", "text": txt}
                     for st, txt in re.findall(r"^- \[([ x~])\] *(.*)$", t, re.M)]
            e["all_tasks"] = ([x for x in tasks if x["state"] == "x"][-60:]
                              + [x for x in tasks if x["state"] != "x"][:60])

        pf = os.path.join(mem, "PROGRESS.md")
        if os.path.exists(pf):
            with open(pf, encoding="utf-8", errors="replace") as fh:
                e["progress"] = [l.strip() for l in fh if l.strip().startswith("- ")][-6:]

        # planning meetings
        dd = os.path.join(mem, "discussions")
        if os.path.isdir(dd):
            for f in sorted(os.listdir(dd), reverse=True)[:8]:
                e["talks"].append({"label": f.replace(".md", ""),
                                   "file": os.path.join(dd, f)})

        # worker logs for this project
        if os.path.isdir(LOGDIR):
            ls = [f for f in os.listdir(LOGDIR) if f.startswith(name + "-")]
            ls.sort(reverse=True)
            for f in ls[:8]:
                e["logs"].append({"label": f.replace(".log", ""),
                                  "file": os.path.join(LOGDIR, f)})

        # One honest status for the whole project, so it can be sorted and read
        # at a glance instead of inferred from two agent rows.
        working = [a for a in AGENTS
                   if e["agents"].get(a, {}).get("state") == "working"
                   and e["agents"].get(a, {}).get("running")]
        if working:
            e["status"] = "running"
            e["status_text"] = ("BOTH AGENTS WORKING" if len(working) > 1
                                else f"{working[0].upper()} WORKING")
        elif not active:
            e["status"] = "paused"
            e["status_text"] = "PAUSED - timers skip this project"
        elif e["tasks"]["doing"]:
            e["status"] = "stalled"
            e["status_text"] = "TASK CLAIMED BUT NOBODY IS WORKING"
        elif e["tasks"]["todo"]:
            e["status"] = "waiting"
            e["status_text"] = f"{e['tasks']['todo']} TASKS WAITING"
        else:
            e["status"] = "idle"
            e["status_text"] = "NO WORK LEFT - run a meeting"
        e["busy_agents"] = working
        data.append(e)

    order = {"running": 0, "stalled": 1, "waiting": 2, "idle": 3, "paused": 4}
    data.sort(key=lambda x: (order.get(x["status"], 9), x["name"].lower()))
    return data


def allowed(path):
    """Only serve files that belong to the agent team: the logs folder and each
    project's .agent-team folder. Symlinks and ".." are resolved first, so a
    link inside an allowed folder cannot point anywhere else."""
    if not path:
        return False
    real = os.path.realpath(path)
    if not os.path.isfile(real):
        return False
    roots = [os.path.realpath(LOGDIR)] + [
        os.path.realpath(os.path.join(p, ".agent-team")) for p, _ in all_projects()]
    for r in roots:
        try:
            if os.path.commonpath([real, r]) == r:
                return True
        except ValueError:
            continue
    return False


WEB_FILES = ("index.html", "login.html", "app.css", "app.js")


def web_dir_candidates():
    """Where the UI files may be: AGX_WEB_DIR, a source checkout's web/, the copy in the wheel."""
    out = []
    env = (os.environ.get("AGX_WEB_DIR") or "").strip()
    if env:
        out.append(os.path.abspath(os.path.expanduser(env)))
    out.append(os.path.join(BASE, "web"))
    try:
        import agx_env
        out.append(os.path.join(os.path.dirname(os.path.abspath(agx_env.__file__)), "web"))
    except Exception:
        pass
    return out


def find_web_dir():
    """The first candidate holding every UI file, or "" when none does."""
    for d in web_dir_candidates():
        if all(os.path.isfile(os.path.join(d, n)) for n in WEB_FILES):
            return d
    return ""


WEB = find_web_dir()
MEDIA = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp"}
API_POST = ("/v1/chat/completions", "/v1/images/generations", "/v1/images/edits")
STATIC = {"/app.css": "text/css; charset=utf-8",
          "/app.js": "application/javascript; charset=utf-8"}
WEB_MAX = 5_000_000                        # the page's own files are never cut short (read's default is 200k)


def missing_ui_message(text=False):
    """What to do when the UI files cannot be found: plain text for the log, HTML for the page."""
    looked = web_dir_candidates()
    files = ", ".join(WEB_FILES)
    # the name "agx" on PyPI is another product: nobody may be told to install that
    fix = ("Reinstall AGX from the file you installed it from (pip install --force-reinstall FILE.whl), re-run installers/YOUR-OS/install, "
           "run the dashboard from a source checkout, or set AGX_WEB_DIR to a folder holding " + files + ".")
    if text:
        return ("AGX dashboard: the web UI files were not found (" + files + "). Looked in: "
                + "; ".join(looked) + ". " + fix + " The API keeps working.")
    return ("<!doctype html><meta charset=utf-8><title>AGX: web UI files missing</title>"
            "<h2>AGX dashboard: web UI files missing</h2>"
            "<p>The dashboard is running (the API works), but it cannot find its web UI files: <code>"
            + html.escape(files) + "</code>.</p><p>Looked in:</p><ul>"
            + "".join(f"<li><code>{html.escape(d)}</code></li>" for d in looked)
            + "</ul><p>" + html.escape(fix) + "</p>")


def web_asset(name):
    """(text, ok) for a UI file: never an empty 200 when the files are missing."""
    if WEB:
        text = read(os.path.join(WEB, name), WEB_MAX)
        if text:
            return text, True
    return missing_ui_message(), False


def web_page(name):
    """A page from the UI files, or the missing-files explanation."""
    return web_asset(name)[0]


def ui_build():
    """A short name for the web app's files as they are now."""
    h = hashlib.sha256()
    for name in ("index.html", "app.js", "app.css"):
        h.update((read(os.path.join(WEB, name), WEB_MAX) if WEB else "").encode("utf-8", "surrogateescape"))
    return h.hexdigest()[:12]


BUILD = ui_build()                                 # of this run: an open page that has another one loads itself again


def filled(page):
    """The page with the token for its own requests, the version its opening shows and the name it greets."""
    from agx_env import VERSION
    return page.replace("__AGX_TOKEN__", TOKEN).replace("__AGX_VERSION__", VERSION).replace("__AGX_BUILD__", BUILD).replace("__AGX_WHO__", html.escape(who()))


def index_page():
    """web/index.html with the token filled in for the page's own requests.
    Read on every request so a UI edit shows up on reload."""
    return filled(web_page("index.html"))


def proj_by_name(name):
    # Search ALL registered projects, paused included. Pausing only tells the
    # timers to skip a project - it must never break a button the user pressed.
    for p, _active in all_projects():
        if os.path.basename(p) == name:
            return p
    return None


def alive(pid):
    from agx_env.core.locks import is_pid_alive

    try:
        return is_pid_alive(int(pid))
    except (TypeError, ValueError):
        return False


def _probe_memory_db():
    import sqlite3
    from agx_env.core.paths import state_dir

    db_path = os.path.join(state_dir(BASE), "memory_os.db")
    if not os.path.isfile(db_path):
        return {"status": "healthy", "detail": "uninitialized (will initialize cleanly on first write)"}
    try:
        conn = sqlite3.connect(db_path, timeout=2.0)
        try:
            conn.execute("SELECT 1").fetchone()
        finally:
            conn.close()
        return {"status": "healthy", "detail": "sqlite reachable"}
    except sqlite3.DatabaseError as exc:
        return {"status": "degraded", "detail": f"sqlite error: {exc}"}


def _summarize_provider_health(st_prov):
    st = st_prov if isinstance(st_prov, dict) else {}
    prov_list = st.get("providers") if isinstance(st.get("providers"), list) else []
    health_map = st.get("health") if isinstance(st.get("health"), dict) else {}

    ready_providers = [
        str(p.get("id")) for p in prov_list
        if isinstance(p, dict) and p.get("ready") and p.get("id")
    ]
    local_ready = [
        str(p.get("id")) for p in prov_list
        if isinstance(p, dict) and p.get("ready") and p.get("local") and p.get("id")
    ]
    cloud_ready = [
        str(p.get("id")) for p in prov_list
        if isinstance(p, dict) and p.get("ready") and not p.get("local") and p.get("id")
    ]
    open_circuits = sorted({
        *(str(p.get("id")) for p in prov_list if isinstance(p, dict) and p.get("circuit") == "open" and p.get("id")),
        *(str(k) for k, v in health_map.items() if isinstance(v, dict) and (v.get("circuit") == "open" or v.get("circuit_open"))),
    })
    usable_ready = [pid for pid in ready_providers if pid not in open_circuits]

    if not ready_providers:
        prov_status = "unavailable"
        prov_detail = "no local or cloud providers ready"
    elif open_circuits:
        prov_status = "degraded"
        prov_detail = f"open circuit(s): {', '.join(open_circuits)}"
    else:
        prov_status = "healthy"
        prov_detail = f"{len(ready_providers)} provider(s) ready"

    return {
        "status": prov_status,
        "detail": prov_detail,
        "ready_providers": ready_providers,
        "local_ready": local_ready,
        "cloud_ready": cloud_ready,
        "open_circuits": open_circuits,
        "usable_ready": usable_ready,
        "offline_mode": bool(st.get("offline_mode")),
    }


_LAST_PROV_SNAPSHOT = threading.local()


def _probe_providers():
    cached = getattr(_LAST_PROV_SNAPSHOT, "summary", None)
    if cached is not None:
        return {"status": cached["status"], "detail": cached["detail"], "ready": len(cached["ready_providers"])}
    import providers as _prov

    with _prov.dont_wait():
        st_prov = _prov.status()
    summary = _summarize_provider_health(st_prov)
    return {"status": summary["status"], "detail": summary["detail"], "ready": len(summary["ready_providers"])}


def _ensure_health_probes():
    from agx_env.core.lifecycle import LIFECYCLE

    with LIFECYCLE._lock:
        if "providers" not in LIFECYCLE._health_probes:
            LIFECYCLE._health_probes["providers"] = _probe_providers
        if "memory_db" not in LIFECYCLE._health_probes:
            LIFECYCLE._health_probes["memory_db"] = _probe_memory_db


def _dashboard_health():
    import providers as _prov
    from agx_env import VERSION
    from agx_env.core.lifecycle import LIFECYCLE

    _ensure_health_probes()
    with _prov.dont_wait():
        st_prov = _prov.status()
    summary = _summarize_provider_health(st_prov)
    _LAST_PROV_SNAPSHOT.summary = summary
    try:
        lc = LIFECYCLE.health_report()
    finally:
        _LAST_PROV_SNAPSHOT.summary = None

    subsystems = lc.get("subsystems") or {}
    if not summary["ready_providers"]:
        overall = "unavailable"
    elif summary["open_circuits"] or lc.get("status") != "healthy":
        overall = "degraded"
    else:
        overall = "healthy"

    return {
        "ok": overall == "healthy",
        "status": overall,
        "version": VERSION,
        "providers_ready": len(summary["ready_providers"]),
        "usable_providers": len(summary["usable_ready"]),
        "ready_providers": summary["ready_providers"],
        "local_ready": summary["local_ready"],
        "cloud_ready": summary["cloud_ready"],
        "open_circuits": summary["open_circuits"],
        "offline_mode": summary["offline_mode"],
        "degraded": overall == "degraded",
        "unavailable": overall == "unavailable",
        "shutting_down": bool(lc.get("shutting_down")),
        "subsystems": subsystems,
    }


def spawn(cmd):
    """Fire and forget, in its own process group so it can be killed cleanly."""
    from agx_env.platforms.process import popen_kwargs
    return subprocess.Popen(cmd, cwd=BASE,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            **popen_kwargs(hide_window=True, new_group=True))


def _bash_available():
    return sys.platform != "win32" and bool(shutil.which("bash"))


def _crew_script(name):
    """(path, error) for a crew shell script. They ship with a source checkout or the installers,
    not with the pip package."""
    path = os.path.join(BASE, "crew", name)
    if os.path.isfile(path):
        return path, ""
    return "", (f"{name} is not installed here: crew shell scripts come with a source checkout or "
                f"installers/<your OS>/install, not with the pip package.")


def _spawn_crew_script(script_name, *args):
    if not _bash_available():
        return False, f"Legacy shell script '{script_name}' requires Linux/WSL bash."
    script_path = os.path.join(BASE, "crew", script_name)
    if not os.path.isfile(script_path):
        return False, f"Script not found: {script_name}"
    spawn(["bash", script_path, *args])
    return True, ""


# ---- CTF solver: background jobs the CTF page starts and polls ----------
_CTF_JOBS = {}
_CTF_LOCK = threading.Lock()


def _ctf_log(jid, line):
    with _CTF_LOCK:
        j = _CTF_JOBS.get(jid)
        if not j:
            return
        for ln in (str(line).splitlines() or [""]):
            j["lines"].append(ln)
        if len(j["lines"]) > 800:
            j["lines"] = j["lines"][-800:]


def _ctf_new(kind, target=""):
    jid = f"{kind}-{int(time.time() * 1000)}"
    with _CTF_LOCK:
        for old in [k for k, v in _CTF_JOBS.items() if v["done"]][:-15]:   # keep the last few finished jobs
            _CTF_JOBS.pop(old, None)
        _CTF_JOBS[jid] = {"id": jid, "kind": kind, "target": target, "lines": [],
                          "flags": [], "done": False, "rc": None, "started": time.time()}
    return jid


def _ctf_finish(jid, rc=None):
    with _CTF_LOCK:
        j = _CTF_JOBS.get(jid)
        if j:
            j["done"], j["ended"] = True, time.time()
            if rc is not None:
                j["rc"] = rc


def _ctf_pull_job(jid, names):
    try:
        import ctf
        res = ctf.pull(names or None, verbose=lambda m: _ctf_log(jid, m))
        if any(ok for _, ok in res):
            ctf.ensure_alias(verbose=lambda m: _ctf_log(jid, m))
        _ctf_log(jid, "— " + (", ".join(("ok " if ok else "failed ") + n for n, ok in res) or "nothing to pull"))
    except Exception as e:
        _ctf_log(jid, f"error: {e}")
    finally:
        _ctf_finish(jid)


def _ctf_engine_job(jid, run, opts):
    """Work on one challenge until the flag is confirmed or the user presses Stop (see ctfagent)."""
    try:
        import ctfagent
        res = ctfagent.solve(run, verbose=lambda m: _ctf_log(jid, m), **opts)
        if res.get("flag"):
            with _CTF_LOCK:
                if jid in _CTF_JOBS:
                    _CTF_JOBS[jid]["flags"].append(res["flag"])
        _ctf_finish(jid, 0 if res.get("solved") else 2)
    except Exception as e:
        _ctf_log(jid, f"error: {e}")
        _ctf_finish(jid, 1)


def _ctf_start(run, opts):
    jid = _ctf_new("engine", run.bb.name)
    with _CTF_LOCK:
        _CTF_JOBS[jid].update(run=run, run_id=run.id)
    threading.Thread(target=_ctf_engine_job, args=(jid, run, opts), daemon=True).start()
    return {"ok": True, "job": jid, "run_id": run.id}


def _save_ctf_uploads(run_id, uploads):
    """Safely save base64-encoded uploaded files under ~/ctf_runs/<run_id>/uploads/."""
    import base64 as _b64
    import ctfengine
    if not uploads or not isinstance(uploads, list):
        return []
    safe_id = re.sub(r"[^A-Za-z0-9_.-]+", "_", run_id)[:48] or "challenge"
    up_dir = os.path.join(ctfengine.RUNS_ROOT, safe_id, "uploads")
    os.makedirs(up_dir, exist_ok=True)
    saved = []
    for item in uploads[:8]:
        if not isinstance(item, dict):
            continue
        raw_name = os.path.basename(str(item.get("name") or "file.bin"))
        clean_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", raw_name)[-80:]
        if not clean_name.strip("."):                     # "", "." and ".." are no names for a file
            clean_name = "file.bin"
        data_b64 = str(item.get("data_b64") or "")
        if not data_b64:
            continue
        if "," in data_b64 and data_b64.startswith("data:"):
            data_b64 = data_b64.split(",", 1)[1]
        if len(data_b64) > 28 * 1024 * 1024:   # ~20 MB decoded cap
            continue
        try:
            blob = _b64.b64decode(data_b64)
        except Exception:
            continue
        dst, n = os.path.join(up_dir, clean_name), 1
        while dst in saved:                               # two files with one name: both are part of the challenge
            n += 1
            dst = os.path.join(up_dir, f"{n}-{clean_name}")
        with open(dst, "wb") as fh:
            fh.write(blob)
        saved.append(dst)
    return saved


def do_action(body):
    act = body.get("action", "")
    name = body.get("project", "")
    proj = proj_by_name(name) if name else None

    if act == "ctf_overview":
        import ctf
        import browser
        with _CTF_LOCK:
            jobs = [{"id": j["id"], "kind": j["kind"], "target": j["target"],
                     "run_id": j.get("run_id", ""), "done": j["done"],
                     "flags": list(j["flags"])} for j in _CTF_JOBS.values()]
        engine = mcp = runs = None
        try:
            import ctfengine
            engine = ctfengine.capabilities()
            runs = ctfengine.list_runs(20)
        except Exception:
            engine = runs = None
        try:
            import mcpclient
            mcp = [{"id": r["id"], "title": r["title"], "category": r["category"],
                    "ready": r["runtime_ready"], "staged": r["staged"],
                    "requires": r["requires"], "installed": r["installed"]}
                   for r in mcpclient.catalog() if r["category"] in ("Security", "Browser")]
        except Exception:
            mcp = None
        return {"ok": True,
                "models": [{"name": n, "size_mb": m.get("size_mb"),
                            "tools": "tools" in (m.get("caps") or [])} for n, m in ctf.cyber_models()],
                "brain": ctf.brain(), "catalog": ctf.catalog(), "reports": ctf.reports(20),
                "runs": runs or [],
                "budget_mb": ctf.vram_budget_mb(), "browser_ready": browser.available() == "",
                "engine": engine, "mcp": mcp, "jobs": jobs}
    if act == "ctf_pull":
        import ctf
        if body.get("recommended"):
            names = ctf.recommended_pulls()[:2]        # a small working pack, not every multi-GB model
        else:
            names = [s for s in (body.get("names") or []) if isinstance(s, str) and s.strip()]
        jid = _ctf_new("pull")
        threading.Thread(target=_ctf_pull_job, args=(jid, names), daemon=True).start()
        return {"ok": True, "job": jid}
    if act == "ctf_engine_solve":
        import ctfagent
        import ctfengine
        target = (body.get("target") or "").strip()
        description = (body.get("description") or "").strip()
        category = (body.get("category") or "auto").strip().lower()
        flag_regex = (body.get("flag_regex") or "").strip()
        try:
            re.compile(ctfengine.normalize_flag_regex(flag_regex))
        except re.error as e:
            return {"ok": False, "msg": f"that flag format is not valid: {e}"}
        uploads = body.get("uploads") or []
        if not any([target, description, uploads]):
            return {"ok": False, "msg": "paste the challenge, give an address, or attach its files"}
        first = next((ln.strip() for ln in description.splitlines() if ln.strip()), "")
        name = ((body.get("name") or "").strip() or first or target or "challenge")[:70]
        slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", name)[:36].strip("_.") or "challenge"
        run_id = f"{slug}-{int(time.time() * 1000) % 100000000}"
        files = _save_ctf_uploads(run_id, uploads)
        if len(files) < len(uploads):
            return {"ok": False, "msg": "a file could not be attached (8 files, 20 MB each at most)"}
        if target and os.path.isfile(os.path.expanduser(target)):
            files.append(os.path.expanduser(target))
            target = ""
        run = ctfengine.CTFRun(run_id, category=category, description=description, target=target,
                               flag_regex=flag_regex, files=files, name=name)
        return _ctf_start(run, {"local": bool(body.get("local"))})
    if act == "ctf_continue":
        import ctfagent
        rid = (body.get("run_id") or "").strip()
        with _CTF_LOCK:
            if any(j.get("run_id") == rid and not j["done"] for j in _CTF_JOBS.values()):
                return {"ok": False, "msg": "it is still working on this one"}
        got = ctfagent.reopen(rid, (body.get("wrong") or ""))
        if not got:
            return {"ok": False, "msg": "that run cannot be continued: its challenge was not kept"}
        return _ctf_start(*got)
    if act == "ctf_job_ctrl":
        op = (body.get("op") or "").strip().lower()
        with _CTF_LOCK:
            j = _CTF_JOBS.get(body.get("id", ""))
            if not j:
                return {"ok": False, "msg": "no such job"}
            run = j.get("run")
            pid = j.get("pid")
        if run is not None:
            if op == "pause":
                run.pause()
                _ctf_log(j["id"], "[ctrl] paused by operator")
                return {"ok": True, "msg": "paused"}
            if op == "resume":
                run.resume()
                _ctf_log(j["id"], "[ctrl] resumed by operator")
                return {"ok": True, "msg": "resumed"}
            if op == "stop":
                run.stop()
                _ctf_log(j["id"], "[ctrl] stop requested by operator")
                return {"ok": True, "msg": "stopping"}
            if op == "escalate":
                run.request_escalate()
                _ctf_log(j["id"], "[ctrl] escalation requested by operator")
                return {"ok": True, "msg": "escalation queued"}
            return {"ok": False, "msg": f"unknown op: {op}"}
        if pid and op == "stop":
            try:
                import signal
                os.kill(pid, signal.SIGTERM)
                _ctf_log(j["id"], "[ctrl] sent SIGTERM to solver subprocess")
                return {"ok": True, "msg": "stopping"}
            except Exception as e:
                return {"ok": False, "msg": str(e)}
        return {"ok": False, "msg": "control not supported for this job"}
    if act == "ctf_report":
        import ctfengine
        rid = (body.get("run_id") or "").strip()
        txt = ctfengine.read_report(rid)
        if txt is None:
            return {"ok": False, "msg": "report not found"}
        d = ctfengine._safe_run_dir(rid)
        return {"ok": True, "run_id": rid, "report": txt, "state": ctfengine.load_state(rid) or {},
                "can_continue": os.path.isfile(os.path.join(d, "challenge.json"))}
    if act == "ctf_job":
        import ctfengine
        with _CTF_LOCK:
            j = _CTF_JOBS.get(body.get("id", ""))
            if not j:
                return {"ok": False, "msg": "no such job"}
            rid = j.get("run_id", "")
            snap = {
                "ok": True, "id": j["id"], "kind": j["kind"], "target": j["target"],
                "run_id": rid, "done": j["done"], "rc": j["rc"], "seconds": int((j.get("ended") or time.time()) - j["started"]),
                "flags": list(j["flags"]), "lines": j["lines"][-400:],
            }
        if rid:
            st = ctfengine.load_state(rid)
            if st:
                st["mcp_tools"] = ctfengine.active_mcp_servers(st.get("category", "misc"))
                snap["state"] = st
        return snap

    # The chat, image and assistant actions live in workspace.py.
    if act.startswith("ws_") or act in ("chat_list", "chat_get", "chat_save", "chat_delete", "chat_search", "run_code",
                                        "assistant", "memory_edit"):
        # The Workspace tab: free-model chat, vision, keys, image generation.
        import workspace
        fn = workspace.ACTIONS.get(act)
        return fn(body) if fn else {"ok": False, "msg": f"unknown action: {act}"}

    if act in ("run_claude", "run_agy"):
        if not proj:
            return {"ok": False, "msg": "unknown project"}
        agent = "claude" if act == "run_claude" else "agy"
        ok_s, err_s = _spawn_crew_script("run.sh", agent, proj)
        return {"ok": True, "msg": f"{agent} started on {name}"} if ok_s else {"ok": False, "msg": err_s}

    if act == "meet":
        if not proj:
            return {"ok": False, "msg": "unknown project"}
        ok_s, err_s = _spawn_crew_script("meet.sh", proj)
        return {"ok": True, "msg": f"planning meeting started on {name} (~10-20 min)"} if ok_s else {"ok": False, "msg": err_s}

    if act == "team":
        ok_s, err_s = _spawn_crew_script("team.sh")
        return {"ok": True, "msg": "team round started on every project"} if ok_s else {"ok": False, "msg": err_s}

    if act == "cycle":
        ok_s, err_s = _spawn_crew_script("cycle.sh")
        return {"ok": True, "msg": "full cycle started: agents will hold a meeting "
                                   "where work has run out, then both get to work"} if ok_s else {"ok": False, "msg": err_s}

    if act == "graphify":
        if not proj:
            return {"ok": False, "msg": "unknown project"}
        ok_s, err_s = _spawn_crew_script("build-graph.sh", proj)
        return {"ok": True, "msg": f"rebuilding knowledge graph for {name}"} if ok_s else {"ok": False, "msg": err_s}

    if act == "stop":
        if not _bash_available():
            return {"ok": False, "msg": "Legacy stop.sh requires Linux/WSL bash; stop processes via Task Manager or agx down."}
        script, missing = _crew_script("stop.sh")
        if missing:
            return {"ok": False, "msg": missing}
        cmd = ["bash", script]
        if proj:
            cmd.append(proj)
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=60).stdout
        return {"ok": True, "msg": out.strip() or "nothing was running"}

    if act == "stop_all":
        if not _bash_available():
            return {"ok": False, "msg": "Legacy stop.sh requires Linux/WSL bash; stop processes via agx down."}
        script, missing = _crew_script("stop.sh")
        if missing:
            return {"ok": False, "msg": missing}
        out = subprocess.run(["bash", script, "--timers"],
                             capture_output=True, text=True, timeout=60).stdout
        return {"ok": True, "msg": out.strip() or "stopped"}

    if act == "save_plan":
        if not proj:
            return {"ok": False, "msg": "unknown project"}
        text = body.get("text", "")
        if len(text) > 100000:
            return {"ok": False, "msg": "plan too long"}
        with open(os.path.join(proj, ".agent-team", "PLAN.md"), "w",
                  encoding="utf-8") as f:
            f.write(text)
        return {"ok": True, "msg": "plan saved - agents use it on their next run"}

    if act == "chat":
        # Ask an agent a question about a project and wait for the answer.
        # Read-only by design: no permission bypass, so it cannot change the repo.
        agent = body.get("agent", "claude")
        msg = (body.get("text") or "").strip()
        if not msg:
            return {"ok": False, "msg": "empty question"}
        if agent not in ("claude", "agy"):
            return {"ok": False, "msg": "unknown agent"}
        cwd = proj or BASE
        mem = os.path.join(cwd, ".agent-team")
        ctx = (f"You are answering a question about the project at {cwd}.\n"
               f"Its plan: {read(os.path.join(mem, 'PLAN.md'), 2500)}\n"
               f"Recent work: {read(os.path.join(mem, 'PROGRESS.md'), 2500)[-1800:]}\n"
               f"Backlog: {read(os.path.join(mem, 'backlog.md'), 2500)}\n\n"
               f"QUESTION: {msg}\n\n"
               "Answer briefly and concretely. Do NOT modify any files.")
        cmd = ([ "claude", "-p", ctx] if agent == "claude"
               else ["agy", "-p", ctx, "--print-timeout", "4m"])
        try:
            r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                               timeout=300)
            out = (r.stdout or r.stderr or "").strip()
            return {"ok": True, "msg": f"{agent} replied",
                    "reply": out[:12000] or "(empty reply)", "agent": agent}
        except subprocess.TimeoutExpired:
            return {"ok": False, "msg": f"{agent} timed out after 5 minutes"}
        except Exception as e:
            return {"ok": False, "msg": f"{agent} failed: {e}"}

    if act == "set_model":
        agent = body.get("agent", "")
        model = body.get("model", "")
        if agent not in ("claude", "agy"):
            return {"ok": False, "msg": "unknown agent"}
        valid = {m["id"] for m in discover_models()[agent]}
        if model and model not in valid:
            return {"ok": False, "msg": "unknown model"}
        save_settings({f"model_{agent}": model})
        return {"ok": True,
                "msg": f"{agent} will use {model or 'its default model'} from the next run"}

    if act == "set_note":
        save_settings({"session_note": (body.get("text") or "")[:4000]})
        return {"ok": True, "msg": "saved - this is here next time you open the dashboard"}

    if act == "commit":
        # Commit whatever the agents left uncommitted, with a message written
        # from the actual diff. No AI attribution anywhere.
        if not proj:
            return {"ok": False, "msg": "unknown project"}
        dirty = git(proj, "status", "--porcelain")
        if not dirty.strip():
            return {"ok": False, "msg": "nothing to commit - working tree is clean"}
        msg = (body.get("text") or "").strip()
        if not msg:
            stat = git(proj, "diff", "--stat", "HEAD")
            files = [l.split()[0] for l in dirty.splitlines() if len(l.split()) > 1][:12]
            q = ("Write ONE git commit subject line for these changes.\n"
                 "Rules: imperative mood, under 72 characters, describe the change "
                 "itself. Do NOT mention AI, Claude, agents, or tools. Do NOT add "
                 "a body, quotes, or trailers. Output ONLY the subject line.\n\n"
                 f"Files:\n{chr(10).join(files)}\n\nDiffstat:\n{stat[:3000]}")
            try:
                r = subprocess.run(["claude", "-p", q], cwd=proj,
                                   capture_output=True, text=True, timeout=180)
                msg = (r.stdout or "").strip().splitlines()[0].strip().strip('"')
            except Exception:
                msg = ""
        if not msg:
            msg = "Update project files"
        # Strip any attribution that slipped through.
        msg = re.sub(r"(?i)\b(co-authored-by|claude|anthropic|agy|antigravity|"
                     r"generated (with|by)|ai[- ]?assisted)\b.*", "", msg).strip()
        msg = msg.strip(" -:") or "Update project files"
        try:
            subprocess.run(["git", "-C", proj, "add", "-A"],
                           capture_output=True, timeout=60)
            r = subprocess.run(["git", "-C", proj, "commit", "-m", msg],
                               capture_output=True, text=True, timeout=90)
            if r.returncode == 0:
                return {"ok": True, "msg": f'committed: "{msg}"'}
            return {"ok": False,
                    "msg": (r.stderr or r.stdout or "commit failed").strip()[:200]}
        except Exception as e:
            return {"ok": False, "msg": f"commit failed: {e}"}

    if act == "scan":
        # Find git repos worth adding, under the usual places.
        roots = [os.path.expanduser("~/Projects"), os.path.expanduser("~")]
        known = {os.path.abspath(p) for p, _ in all_projects()}
        found = []
        seen = set()
        for root in roots:
            if not os.path.isdir(root):
                continue
            try:
                entries = sorted(os.listdir(root))
            except OSError:
                continue
            for d in entries:
                # Skip dotfolders and vendored tool clones - they are not the
                # user's projects and would flood the list.
                if d.startswith("."):
                    continue
                path = os.path.abspath(os.path.join(root, d))
                if path in seen or path in known or not os.path.isdir(path):
                    continue
                if not os.path.isdir(os.path.join(path, ".git")):
                    continue
                # A repo with no commits is usually a stray clone or a giant
                # data folder someone ran 'git init' in by accident.
                if (git(path, "rev-list", "--count", "HEAD") or "0") == "0":
                    continue
                seen.add(path)
                br = git(path, "rev-parse", "--abbrev-ref", "HEAD") or "?"
                n = git(path, "rev-list", "--count", "HEAD") or "0"
                rem = git(path, "remote", "get-url", "origin") or ""
                owner = ""
                m = re.search(r"github\.com[:/]([^/]+)/", rem)
                if m:
                    owner = m.group(1)
                # "Yours" = you own the remote, or it has no remote at all
                # (local-only work). Everything else is a clone of someone
                # else's repo and almost certainly not what you want the
                # agents touching.
                yours = (not rem) or (owner.lower() in MINE)
                found.append({"path": path, "name": os.path.basename(path),
                              "branch": br, "commits": n, "remote": rem,
                              "owner": owner, "yours": yours})
        found.sort(key=lambda x: (not x["yours"], x["name"].lower()))
        mine = sum(1 for f in found if f["yours"])
        return {"ok": True,
                "msg": f"{mine} of yours, {len(found) - mine} third-party clones",
                "found": found}

    if act == "add_project":
        path = (body.get("path") or "").strip()
        if not path:
            return {"ok": False, "msg": "no path given"}
        path = os.path.abspath(os.path.expanduser(path))
        if not os.path.isdir(path):
            return {"ok": False, "msg": f"not a folder: {path}"}
        if not os.path.isdir(os.path.join(path, ".git")):
            return {"ok": False, "msg": "not a git repo - run 'git init' there first"}
        if not _bash_available():
            return {"ok": False, "msg": "Adding projects via add-project.sh requires Linux/WSL bash."}
        script, missing = _crew_script("add-project.sh")
        if missing:
            return {"ok": False, "msg": missing}
        try:
            r = subprocess.run(["bash", script, path],
                               capture_output=True, text=True, timeout=90)
            ok = r.returncode == 0
            first = (r.stdout or r.stderr or "").strip().splitlines()
            msg = first[0] if first else ("added " + os.path.basename(path))
            if ok:
                # Set everything up straight away so the project is usable the
                # moment it appears: build its code graph in the background.
                _spawn_crew_script("build-graph.sh", path)
                msg += " — building its code graph now"
            return {"ok": ok, "msg": msg}
        except Exception as e:
            return {"ok": False, "msg": f"failed: {e}"}

    if act == "push":
        if not proj:
            return {"ok": False, "msg": "unknown project"}
        br = git(proj, "rev-parse", "--abbrev-ref", "HEAD")
        if not br or br == "HEAD":
            return {"ok": False, "msg": "detached HEAD - nothing to push"}
        rname, _ = pick_remote(proj)
        if not rname:
            return {"ok": False, "msg": "no remote configured"}
        try:
            r = subprocess.run(["git", "-C", proj, "push", "-u", rname, br],
                               capture_output=True, text=True, timeout=180)
            out = (r.stderr or r.stdout or "").strip().splitlines()
            tail = out[-1] if out else ""
            if r.returncode == 0:
                return {"ok": True, "msg": f"pushed {br} to origin. {tail}"}
            return {"ok": False, "msg": f"push failed: {tail}"}
        except subprocess.TimeoutExpired:
            return {"ok": False, "msg": "push timed out (auth prompt?)"}
        except Exception as e:
            return {"ok": False, "msg": f"push failed: {e}"}

    if act == "explain":
        # Read the recent logs for this project and have an agent explain what
        # actually happened. Nothing is written to disk - analysis only.
        if not proj:
            return {"ok": False, "msg": "unknown project"}
        pname = os.path.basename(proj)
        logs = sorted((f for f in os.listdir(LOGDIR) if f.startswith(pname + "-")),
                      reverse=True)[:6] if os.path.isdir(LOGDIR) else []
        blob = ""
        for f in logs:
            body = read(os.path.join(LOGDIR, f), 6000)
            blob += f"\n===== {f} =====\n{body[-4000:]}\n"
        mem = os.path.join(proj, ".agent-team")
        blob += "\n===== PROGRESS.md (tail) =====\n" + read(
            os.path.join(mem, "PROGRESS.md"), 60000)[-3000:]
        blob += "\n===== recent commits =====\n" + git(proj, "log", "--oneline", "-12")
        if not blob.strip():
            return {"ok": False, "msg": "no logs yet for this project"}
        q = ("You are reading the raw work logs of an autonomous agent team.\n"
             "Explain to the project owner, in plain language:\n"
             "1. What actually got DONE (real changes, with file names).\n"
             "2. What FAILED or was abandoned, and the likely reason.\n"
             "3. What the team should do next.\n"
             "Be specific and short. Use bullet points. Do not invent anything "
             "that is not in the logs. Do not write any files.\n\n" + blob[:60000])
        try:
            r = subprocess.run(["claude", "-p", q], cwd=proj, capture_output=True,
                               text=True, timeout=420)
            out = (r.stdout or r.stderr or "").strip()
            return {"ok": True, "msg": "log analysis ready",
                    "reply": out[:14000] or "(empty)", "agent": "claude"}
        except subprocess.TimeoutExpired:
            return {"ok": False, "msg": "analysis timed out"}
        except Exception as e:
            return {"ok": False, "msg": f"analysis failed: {e}"}

    if act == "run_both":
        if not proj:
            return {"ok": False, "msg": "unknown project"}
        if not _bash_available():
            return {"ok": False, "msg": "Legacy run.sh requires Linux/WSL bash."}
        for a in ("claude", "agy"):
            _spawn_crew_script("run.sh", a, proj)
        return {"ok": True, "msg": f"Claude and agy both started on {name} "
                                   "(they take turns on the project lock)"}

    if act == "add_task":
        if not proj:
            return {"ok": False, "msg": "unknown project"}
        t = body.get("text", "").strip().replace("\n", " ")
        if not t:
            return {"ok": False, "msg": "empty task"}
        with open(os.path.join(proj, ".agent-team", "backlog.md"), "a",
                  encoding="utf-8") as f:
            f.write(f"- [ ] {t}\n")
        return {"ok": True, "msg": "task added"}

    return {"ok": False, "msg": f"unknown action: {act}"}


def host_name(value):
    """'localhost:8765' -> 'localhost'; '[::1]:8765' -> '::1'."""
    value = (value or "").strip().lower()
    if value.startswith("["):
        return value[1:value.find("]")] if "]" in value else ""
    return value.rsplit(":", 1)[0] if value.count(":") == 1 else value


class H(http.server.BaseHTTPRequestHandler):
    def _deny(self, code, msg):
        body = json.dumps({"ok": False, "msg": msg}).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _redirect(self, where, cookie=None):
        self.send_response(303)
        self.send_header("Location", where)
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _token_ok(self):
        """The request carries the AGX token: X-AGX-Token, or a Bearer token
        as OpenAI clients send it."""
        given = self.headers.get("X-AGX-Token", "")
        auth = self.headers.get("Authorization", "")
        if not given and auth.lower().startswith("bearer "):
            given = auth[7:].strip()
        return bool(given) and hmac.compare_digest(given.encode(), TOKEN.encode())

    def _signed_in(self):
        try:
            c = SimpleCookie(self.headers.get("Cookie", ""))
        except Exception:
            return False
        v = c["agx_session"].value if "agx_session" in c else ""
        return hmac.compare_digest(v.encode(), SESSION.encode())

    def _gate(self, method):
        """Decide whether this request may go on; sets self.local.

        Local: no forwarding headers and Host is localhost or 127.0.0.1. Any
        other Host is refused, which stops DNS rebinding: a page on another
        site that points its name at 127.0.0.1 still sends its own name.

        Remote (forwarded by tailscale serve): remote access must be on, the
        name the browser used must be the tailnet host, and the browser must be
        signed in. Signed-out browsers are sent to /login."""
        raw_host = self.headers.get("Host") or ""
        raw_xfh = self.headers.get("X-Forwarded-Host") or ""
        if "@" in raw_host or "@" in raw_xfh or "@" in (self.headers.get("Origin") or ""):
            self._deny(403, "host not allowed")
            return False
        host = host_name(raw_host)
        forwarded = any(self.headers.get(h) for h in FORWARDED)
        self.local = not forwarded and host in LOCAL_HOSTS
        if self.local:
            return True
        hosts = tailnet_hosts()
        xfh = raw_xfh
        name = host_name(xfh.split(",")[0]) if xfh else host
        # If the proxy rewrote Host to the loopback address without saying
        # where the request was addressed, the request is still forwarded.
        if not hosts or not (name in hosts or (forwarded and not xfh and name in LOCAL_HOSTS)):
            self._deny(403, "host not allowed")
            return False
        path = urlparse(self.path).path
        # A script or the agx client on another machine carries the token
        # instead of the browser's sign-in cookie; both come from the token.
        if self._signed_in() or path in PUBLIC or self._token_ok():
            return True
        if method == "GET":
            self._redirect("/login")
        else:
            self._deny(401, "sign in first")
        return False

    def _origin_ok(self):
        origin = self.headers.get("Origin")
        allowed = LOCAL_HOSTS if self.local else tailnet_hosts()
        return not origin or host_name(urlparse(origin).netloc) in allowed

    _login_lock = threading.RLock()
    _login_fails = {}

    def _login(self):
        """POST /login: compare the token, then set the session cookie."""
        if not self._origin_ok():
            self._deny(403, "origin not allowed")
            return
        client_ip = (self.client_address[0] if self.client_address else "unknown")
        now = time.monotonic()
        with H._login_lock:
            hist = [t for t in H._login_fails.get(client_ip, []) if (now - t) < 60.0]
            H._login_fails[client_ip] = hist
            if len(hist) >= 10:
                self._deny(429, "too many login attempts; try again later")
                return
        try:
            n = int(self.headers.get("Content-Length", 0))
        except ValueError:
            n = -1
        if not 0 <= n <= 4096:
            self._deny(413, "body too large")
            return
        form = parse_qs(self.rfile.read(n).decode(errors="replace"))
        given = (form.get("token") or [""])[0].strip()
        if not hmac.compare_digest(given.encode(), TOKEN.encode()):
            with H._login_lock:
                H._login_fails.setdefault(client_ip, []).append(time.monotonic())
            time.sleep(0.5)                      # slow down guessing
            self._redirect("/login?e=1")
            return
        with H._login_lock:
            H._login_fails.pop(client_ip, None)
        secure = "; Secure" if self.headers.get("X-Forwarded-Proto", "") == "https" else ""
        self._redirect("/", f"agx_session={SESSION}; Path=/; Max-Age={SESSION_AGE}; "
                            f"HttpOnly; SameSite=Strict{secure}")

    def end_headers(self):
        """On every answer: no other site may show AGX inside its own page (an invisible frame could steer your
        clicks onto it), and a file is only ever what its type says it is."""
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Content-Security-Policy", "frame-ancestors 'self'")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def _send(self, body, ctype, code=200):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        # Never cache: the UI changes often and a stale page looks like
        # "nothing changed" even after a redeploy.
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self._gate("GET"):
            return
        u = urlparse(self.path)
        if u.path == "/login":
            if self.local or self._signed_in():
                self._redirect("/")
            else:
                page, ok = web_asset("login.html")
                self._send(page.encode(), "text/html; charset=utf-8", 200 if ok else 503)
        elif u.path == "/api":
            import browser
            from agx_env.platforms.system import chosen_name
            self._send(json.dumps({"projects": collect(), "models": discover_models(),
                                   "settings": settings(), "who": who(), "name": chosen_name(), "cycle": last_cycle(),
                                   "ext_connected": browser.ext_connected_local()}).encode(),
                       "application/json")
        elif u.path == "/api/hud":
            import hud
            self._send(json.dumps(hud.snapshot()).encode(), "application/json")
        elif u.path == "/api/voice/health":
            import workspace
            self._send(json.dumps(workspace.voice_health({})).encode(), "application/json")
        elif u.path == "/api/voice/models":
            import workspace
            self._send(json.dumps(workspace.voice_models({})).encode(), "application/json")
        elif u.path == "/api/voice/session":
            import workspace
            sid = (parse_qs(u.query).get("session_id") or [""])[0]
            self._send(json.dumps(workspace.voice_session({"op": "state", "session_id": sid})).encode(), "application/json")
        elif u.path == "/api/os":
            import workspace
            self._send(json.dumps(workspace.os_overview({})).encode(), "application/json")
        elif u.path == "/api/health":
            return self._json(_dashboard_health())
        elif u.path == "/api/ctf/report":
            import ctfengine
            rid = (parse_qs(u.query).get("id") or [""])[0].strip()
            txt = ctfengine.read_report(rid)
            if txt is None:
                return self._send(b"report not found", "text/plain; charset=utf-8", 404)
            safe_fn = re.sub(r"[^A-Za-z0-9_.-]+", "_", rid) or "ctf"
            self.send_response(200)
            self.send_header("Content-Type", "text/markdown; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="{safe_fn}-report.md"')
            self.send_header("Cache-Control", "no-store")
            body_b = txt.encode("utf-8")
            self.send_header("Content-Length", str(len(body_b)))
            self.end_headers()
            self.wfile.write(body_b)
            return
        elif u.path == "/api/os/stream":
            import queue
            import security
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            q = security.subscribe_os_events()
            try:
                init = json.dumps({"events": security.recent_os_events(limit=30)})
                self.wfile.write(f"event: snapshot\ndata: {init}\n\n".encode())
                self.wfile.flush()
                idle_ticks = 0
                while not _SHUTDOWN.is_set():
                    try:
                        ev = q.get(timeout=2.0)
                        idle_ticks = 0
                        payload = json.dumps(ev, ensure_ascii=False)
                        self.wfile.write(f"event: os\ndata: {payload}\n\n".encode())
                        self.wfile.flush()
                    except queue.Empty:
                        idle_ticks += 1
                        if idle_ticks >= 7:
                            idle_ticks = 0
                            self.wfile.write(b": keepalive\n\n")
                            self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                security.unsubscribe_os_events(q)
        elif u.path == "/graph":
            # Serve a project's graphify visualisation so the GRAPH button has
            # somewhere to lead. Without this the graph is built and never seen.
            name = (parse_qs(u.query).get("p") or [""])[0]
            proj = proj_by_name(name)
            f = os.path.join(proj, "graphify-out", "graph.html") if proj else ""
            if f and os.path.exists(f):
                page = read(f, 40_000_000)
                # graphify pulls vis-network from unpkg, which VS Code's built-in
                # browser blocks via CSP - the canvas then renders blank. Point it
                # at our local copy so the graph works offline and in any viewer.
                page = re.sub(r'https://unpkg\.com/vis-network[^"\']*',
                              '/vendor/vis-network.min.js', page)
                self._send(page.encode(), "text/html; charset=utf-8")
            else:
                self._send(
                    b"<body style='background:#0b0e14;color:#e8ecf5;font-family:monospace;"
                    b"padding:40px'><h2>No graph yet for this project</h2>"
                    b"<p>Press GRAPH on the project card to build one, then reopen this.</p>"
                    b"<p>Projects with no parseable code (QML, config-only repos) "
                    b"cannot produce a useful graph.</p></body>",
                    "text/html; charset=utf-8")
        elif u.path.startswith("/vendor/"):
            f = os.path.join(BASE, "vendor", os.path.basename(u.path))
            if os.path.exists(f):
                self._send(read(f, 20_000_000).encode(),
                           "application/javascript; charset=utf-8")
            else:
                self._send(b"// not found", "application/javascript")
        elif u.path == "/report":
            name = (parse_qs(u.query).get("p") or [""])[0]
            proj = proj_by_name(name)
            f = os.path.join(proj, "graphify-out", "GRAPH_REPORT.md") if proj else ""
            self._send((read(f) if f and os.path.exists(f)
                        else "No graph report yet - press GRAPH first.").encode(),
                       "text/plain; charset=utf-8")
        elif u.path in STATIC:
            body, ok = web_asset(u.path[1:])
            self._send(body.encode(), STATIC[u.path] if ok else "text/html; charset=utf-8", 200 if ok else 503)
        elif u.path.startswith("/fonts/") and u.path in PUBLIC:
            try:
                with open(os.path.join(WEB or "", "fonts", os.path.basename(u.path)), "rb") as fh:
                    body = fh.read()
            except OSError:                        # the page falls back to the system's typefaces
                self._send(b"not found", "text/plain", 404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "font/woff2")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
            self.end_headers()
            self.wfile.write(body)
        elif u.path.startswith("/media/"):
            import images
            f = images.path_for(u.path[len("/media/"):])
            if not f:
                self._send(b"not found", "text/plain", 404)
                return
            with open(f, "rb") as fh:
                body = fh.read()
            self.send_response(200)
            self.send_header("Content-Type", MEDIA.get(f.rsplit(".", 1)[-1], "application/octet-stream"))
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "private, max-age=31536000, immutable")
            self.end_headers()
            self.wfile.write(body)
        elif u.path == "/shot.png":                # the Computer page's latest desktop screenshot
            import workspace
            if os.path.exists(workspace.SHOT):
                with open(workspace.SHOT, "rb") as fh:
                    self._send(fh.read(), "image/png")
            else:
                self._send(b"no screenshot yet", "text/plain", 404)
        elif u.path == "/art.jpg":                 # the playing track's cover, when the player keeps it on disk
            import workspace
            try:
                f = workspace.art_image()
            except Exception:                      # not a picture: the card shows no cover
                f = None
            if not f:
                self._send(b"no cover", "text/plain", 404)
                return
            with open(f, "rb") as fh:
                body = fh.read()
            self.send_response(200)                # ?v=<track> in the address, so it may be kept
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "private, max-age=86400")
            self.end_headers()
            self.wfile.write(body)
        elif u.path == "/api/wall":                # waits until the desktop's wallpaper changes; a page from before an update hears of it at once
            import workspace
            q = parse_qs(u.query)
            other = q.get("b", [BUILD])[0] != BUILD
            self._json({**(workspace.wall_state() if other else workspace.wall_next(q.get("k", [""])[0])), "build": BUILD})
        elif u.path == "/wall.jpg":                # the desktop's wallpaper, behind the glass look
            import workspace
            try:
                f = workspace.wall_image()
            except Exception:                      # an odd file: the page falls back to black
                f = None
            if not f:
                self._send(b"no wallpaper", "text/plain", 404)
                return
            with open(f, "rb") as fh:
                body = fh.read()
            self.send_response(200)                # the address carries ?v=<wallpaper>, so it may be kept
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "private, max-age=604800")
            self.end_headers()
            self.wfile.write(body)
        elif u.path == "/wall.webm":               # the same wallpaper moving, when the desktop's does
            import workspace
            f = workspace.wall_video()
            if not f:
                self._send(b"this wallpaper does not move", "text/plain", 404)
                return
            with open(f, "rb") as fh:
                body = fh.read()
            self.send_response(200)
            self.send_header("Content-Type", "video/webm")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "private, max-age=604800")
            self.end_headers()
            self.wfile.write(body)
        elif u.path == "/ext/token":
            origin = (self.headers.get("Origin") or "").strip()
            import browser
            ext_origin = origin in {f"chrome-extension://{i}" for i in browser.ext_ids()}      # AGX's own extension and no other
            if not self.local or not (self._signed_in() or self._token_ok() or ext_origin):
                self._deny(403, "authentication or extension origin required for /ext/token")
                return
            self._json({"ok": True, "token": TOKEN})
        elif u.path in ("/ext/next", "/ext/status"):
            if not self._token_ok():
                self._deny(403, "missing or wrong X-AGX-Token")
                return
            import browser
            if u.path == "/ext/status":
                self._json({"ok": True, "connected": browser.ext_connected_local()})
            else:
                wait = (parse_qs(u.query).get("wait") or ["0"])[0]
                self._json(dict(browser.ext_next(wait=wait), build=browser.ext_build()))
        elif u.path.startswith("/v1/"):
            self._api_get(u.path)
        elif u.path == "/file":
            p = (parse_qs(u.query).get("p") or [""])[0]
            if allowed(p):
                self._send(read(os.path.realpath(p)).encode(), "text/plain; charset=utf-8")
            else:
                self._send(b"not allowed", "text/plain; charset=utf-8", 403)
        else:
            page, ok = web_asset("index.html")
            self._send(filled(page).encode(), "text/html; charset=utf-8",
                       200 if ok else 503)

    def do_POST(self):
        if not self._gate("POST"):
            return
        path = urlparse(self.path).path
        if path == "/login":
            self._login()
            return
        if path not in ("/action", "/stream", "/api/voice/stream", "/rc", "/ext/result", "/ext/run") and path not in API_POST:
            self._send(b"not found", "text/plain", 404)
            return
        # A custom header cannot be sent cross-site without a CORS preflight,
        # which this server never answers, so a page on another site cannot
        # forge this request even before the token is compared.
        if not self._token_ok():
            if path in API_POST:
                self._json({"error": {"message": "send the AGX token as 'Authorization: Bearer <token>'",
                                      "type": "invalid_api_key"}}, 401)
            else:
                self._deny(403, "missing or wrong X-AGX-Token")
            return
        if path != "/ext/result" and not self._origin_ok():
            self._deny(403, "origin not allowed")
            return
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            self._deny(415, "send application/json")
            return
        try:
            n = int(self.headers.get("Content-Length", 0))
        except ValueError:
            n = -1
        if not 0 <= n <= MAX_BODY:
            self._deny(413, "body too large")
            return
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("body must be a JSON object")
        except Exception as e:
            self._deny(400, f"bad request: {e}")
            return
        if path == "/ext/result":
            import browser
            self._json(browser.ext_result(body.get("id", ""), body.get("result") or {}))
            return
        if path == "/ext/run":
            import browser
            act = body.pop("action", "")
            self._json(browser.ext_act(act, **body))
            return
        if path == "/stream":
            self._stream_chat(body)
            return
        if path == "/api/voice/stream":
            self._stream_voice(body)
            return
        if path == "/rc":                          # remote control: agx sessions steered from a phone
            import rc
            try:
                self._json(rc.handle(body))
            except (BrokenPipeError, ConnectionResetError):
                pass
            return
        if path in API_POST:
            self._api_post(path, body)
            return
        try:
            res = do_action(body)
        except Exception as e:
            res = {"ok": False, "msg": f"error: {e}"}
        self._send(json.dumps(res).encode(), "application/json")

    def _write_ndjson_stream(self, gen, err_label="stream failed"):
        """Write newline-delimited JSON chunks safely and close generator on disconnect."""
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        try:
            for piece in gen:
                if _SHUTDOWN.is_set():
                    break
                self.wfile.write((json.dumps(piece) + "\n").encode())
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass                              # client closed tab or navigated away
        except Exception as e:
            try:
                self.wfile.write((json.dumps({"error": f"{err_label}: {e}"}) + "\n").encode())
                self.wfile.flush()
            except OSError:
                pass
        finally:
            close_fn = getattr(gen, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except Exception:
                    pass

    def _stream_chat(self, body):
        """Stream a Workspace reply as newline-delimited JSON, one piece per line."""
        import workspace
        gen = workspace.compare_stream(body) if body.get("compare") else workspace.chat_stream(body)
        self._write_ndjson_stream(gen, err_label="stream failed")

    def _stream_voice(self, body):
        """Stream an AGX 3.1 incremental conversational voice turn as NDJSON."""
        import workspace
        self._write_ndjson_stream(workspace.voice_stream(body), err_label="voice stream failed")

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _base(self):
        """The address this client used, for absolute image URLs."""
        proto = self.headers.get("X-Forwarded-Proto", "http").split(",")[0].strip() or "http"
        host = (self.headers.get("X-Forwarded-Host") or self.headers.get("Host")
                or f"127.0.0.1:{PORT}").split(",")[0].strip()
        return f"{proto}://{host}"

    def _api_get(self, path):
        """GET /v1/*: the OpenAI-compatible API (see api.py). Needs the token."""
        import api, images
        if not self._token_ok():
            self._json({"error": {"message": "send the AGX token as 'Authorization: Bearer <token>'",
                                  "type": "invalid_api_key"}}, 401)
            return
        try:
            if path == "/v1/models":
                self._json(api.models())
            elif path == "/v1/health":
                self._json(api.health())
            elif path == "/v1/images":
                self._json({"object": "list", "data": images.gallery(200)})
            else:
                self._json({"error": {"message": f"no route {path}", "type": "not_found"}}, 404)
        except Exception as e:
            self._json({"error": {"message": f"AGX failed: {e}", "type": "server_error"}}, 500)

    def _api_post(self, path, body):
        import api
        try:
            if path == "/v1/chat/completions" and body.get("stream"):
                gen = api.stream(body)
                first = next(gen)             # validation errors surface before the 200
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Accel-Buffering", "no")
                self.end_headers()
                try:
                    for piece in _chain(first, gen):
                        self.wfile.write(piece.encode())
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    gen.close()
                return
            if path == "/v1/chat/completions":
                self._json(api.completion(body))
            elif path == "/v1/images/generations":
                self._json(api.generations(body, self._base()))
            elif path == "/v1/images/edits":
                self._json(api.edits(body, self._base()))
        except api.ApiError as e:
            self._json(e.body(), e.code)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            try:
                self._json({"error": {"message": f"AGX failed: {e}", "type": "server_error"}}, 500)
            except OSError:
                pass

    def log_message(self, *a):
        pass


def _chain(first, rest):
    yield first
    yield from rest


if __name__ == "__main__":
    import errno
    import socket
    from agx_env.core.lifecycle import LIFECYCLE

    os.environ["AGX_DASHBOARD_SERVER"] = "1"
    # Threaded: an ASK or a commit message can take minutes, and the page's
    # refresh must keep working meanwhile.
    socketserver.ThreadingTCPServer.allow_reuse_address = (os.name != "nt")
    socketserver.ThreadingTCPServer.daemon_threads = True

    class Server(socketserver.ThreadingTCPServer):
        def server_bind(self):
            if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            super().server_bind()

        def handle_error(self, request, client_address):
            # a tab closed or reloaded mid-reply: nothing to report
            if isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError)):
                return
            super().handle_error(request, client_address)

    try:
        srv = Server(("127.0.0.1", PORT), H)
    except OSError as e:
        if getattr(e, "errno", None) in (errno.EADDRINUSE, 98, 10048):
            print(f"Dashboard already running -> http://localhost:{PORT}")
            print("Restart with:  agx restart")
            raise SystemExit(0)
        raise

    def _shutdown_srv():
        _SHUTDOWN.set()
        # srv.shutdown() blocks until serve_forever() returns. SIGTERM/SIGINT run this cleanup on
        # the very thread inside serve_forever(), so calling it inline waits forever (the dashboard
        # then ignores `systemctl stop`, `agx down` and Ctrl+C). Ask from a helper thread instead.
        threading.Thread(target=srv.shutdown, name="dashboard-shutdown", daemon=True).start()

    _ensure_health_probes()
    if not WEB:
        print(missing_ui_message(text=True), file=sys.stderr, flush=True)
    LIFECYCLE.register_cleanup("dashboard_server", _shutdown_srv)
    LIFECYCLE.install_signal_handlers()

    threading.Thread(target=discover_models, daemon=True).start()   # warm: the first page load should not wait 4 s
    try:                                         # routines run here: this service is always on
        import routines
        routines.start_scheduler()
    except Exception as e:
        print(f"routines are off: {e}")
    try:                                         # and the Telegram gateway, when a bot token is set
        import tgbot as telegram
        telegram.start_gateway()
    except Exception as e:
        print(f"telegram is off: {e}")
    try:                                         # and the WhatsApp gateway, when a device is linked
        import wabot
        wabot.start_gateway()
    except Exception as e:
        print(f"whatsapp is off: {e}")
    try:                                         # and watchers: act when files change
        import watchers
        watchers.start_watchers()
    except Exception as e:
        print(f"watchers are off: {e}")
    with srv as s:
        print(f"Agent Team dashboard -> http://localhost:{PORT}  (Ctrl+C to stop)")
        try:
            s.serve_forever(poll_interval=0.5)
        except KeyboardInterrupt:
            _SHUTDOWN.set()
            LIFECYCLE.shutdown()
            print("\nstopped")
        finally:
            _SHUTDOWN.set()
            LIFECYCLE.shutdown()
            try:
                import voice
                voice.stop_speaking()
                voice.unload_models(shutting_down=True)
            except Exception:
                pass

