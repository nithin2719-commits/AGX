#!/usr/bin/env python3
"""Watchers: work AGX does on its own when something changes on your machine.

A watcher points at a folder and a prompt. When files appear or change there,
the assistant reads them and does the task - summarise the new PDF, tell you
what changed, pull the action items out of a screenshot - and sends a desktop
notification with what it found. The dashboard service, always running, polls
the folders; nothing happens while it is off, and only future changes fire (the
files already there when you add a watcher are the starting point).

Like routines, nobody is there to say yes, so a watcher is read-only: it reads
the changed files and the web, remembers, searches your past chats and uses
skills, but never writes files or runs commands. Its result is a report in
state/watchers/<name>/runs/, a note on its project, and a notification.
"""
import fcntl, glob as globmod, json, os, re, shutil, subprocess, threading, time

import agent
import providers

WATCHERS = os.path.join(providers.STATE, "watchers")
EVENTS = ("new", "change", "any")           # a file appears / an existing file changes / either
SETTLE = 6                                  # seconds a file must sit unchanged before it counts (skip half-written files)
COOLDOWN = 45                               # seconds between runs of one watcher (free tiers are shared)
MAX_FILES = 4000                            # a watched folder is scanned up to here
MAX_BATCH = 12                              # files handed to one run
KEEP_RUNS = 60
STALE_LOCK = 2 * 3600
STEPS = 12
SKIP = {".git", "node_modules", "__pycache__", ".venv", "venv", ".cache", ".Trash-1000"}
PART = (".part", ".crdownload", ".tmp", ".download", ".partial")   # still downloading


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:40]


# ------------------------------------------------------------------ the store
def _dir(s):
    return os.path.join(WATCHERS, s)


def get(name):
    s = slug(name)
    try:
        with open(os.path.join(_dir(s), "watcher.json"), encoding="utf-8") as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return None
    return {**rec, "slug": s, "dir": _dir(s), "files": os.path.join(_dir(s), "files")}


def _save(rec):
    keep = {k: rec[k] for k in ("name", "path", "pattern", "event", "prompt", "project", "enabled", "created",
                                "index", "seeded", "runs", "last_run", "last_status", "last_report") if k in rec}
    os.makedirs(os.path.join(_dir(rec["slug"]), "runs"), exist_ok=True)
    tmp = os.path.join(_dir(rec["slug"]), "watcher.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(keep, f, indent=1)
    os.replace(tmp, os.path.join(_dir(rec["slug"]), "watcher.json"))


def _norm_folder(path):
    """The watched folder as an absolute path inside the user's home, or raise."""
    p = os.path.realpath(os.path.expanduser((path or "").strip()))
    home = os.path.realpath(os.path.expanduser("~"))
    if not os.path.isdir(p):
        raise ValueError(f"no folder at {path!r}")
    if p != home and not p.startswith(home + os.sep):
        raise ValueError("a watcher can only watch a folder inside your home directory")
    if p == home:
        raise ValueError("watch a specific folder (e.g. ~/Downloads), not your whole home directory")
    return p


def _scan(path, pattern):
    """{relative path: mtime} for files matching the glob, newest first, capped."""
    out = {}
    pat = pattern or "*"
    recursive = "**" in pat
    for full in globmod.iglob(os.path.join(path, pat), recursive=recursive):
        if len(out) >= MAX_FILES:
            break
        rel = os.path.relpath(full, path)
        if any(part in SKIP or part.startswith(".") for part in rel.split(os.sep)[:-1]):
            continue
        if os.path.basename(rel).endswith(PART) or not os.path.isfile(full):
            continue
        try:
            out[rel] = os.path.getmtime(full)
        except OSError:
            pass
    return out


def add(name, path, prompt, event="new", pattern="*", project=None):
    """Create a watcher (or replace one with the same name). It starts from the
    folder's current contents, so only later changes fire."""
    s = slug(name)
    if not s:
        raise ValueError("a watcher needs a name with letters or digits")
    prompt = (prompt or "").strip()
    if not prompt:
        raise ValueError("say what the watcher should do when files change")
    if event not in EVENTS:
        raise ValueError(f"event must be one of {', '.join(EVENTS)}")
    folder = _norm_folder(path)
    if project and not agent.get_project(project):
        raise ValueError(f"there is no project called {project!r}")
    old = get(s) or {}
    rec = {"slug": s, "name": name.strip()[:60], "path": folder, "pattern": (pattern or "*").strip()[:100],
           "event": event, "prompt": prompt[:4000], "project": agent._pslug(project) if project else None,
           "enabled": True, "created": old.get("created") or time.time(), "runs": old.get("runs", 0),
           "index": _scan(folder, pattern), "seeded": True, "last_run": old.get("last_run"),
           "last_status": old.get("last_status"), "last_report": old.get("last_report")}
    os.makedirs(os.path.join(_dir(s), "files"), exist_ok=True)
    _save(rec)
    return get(s)


def list_all():
    out = []
    if os.path.isdir(WATCHERS):
        for s in os.listdir(WATCHERS):
            rec = get(s)
            if rec:
                out.append(rec)
    return sorted(out, key=lambda r: (not r.get("enabled", True), r["slug"]))


def set_enabled(name, on):
    rec = get(name)
    if not rec:
        return False
    rec["enabled"] = bool(on)
    if on:                                   # re-baseline so a pause does not cause a flood on resume
        rec["index"] = _scan(rec["path"], rec["pattern"])
    _save(rec)
    return True


def remove(name):
    rec = get(name)
    if not rec:
        return False
    shutil.rmtree(rec["dir"])
    return True


def describe(rec):
    where = rec["path"].replace(os.path.expanduser("~"), "~", 1)
    pat = f"/{rec['pattern']}" if rec.get("pattern") and rec["pattern"] != "*" else ""
    verb = {"new": "new files in", "change": "changes in", "any": "new or changed files in"}[rec.get("event", "new")]
    return f"{verb} {where}{pat}"


def reports(name, n=10):
    rec = get(name)
    if not rec:
        return []
    d = os.path.join(rec["dir"], "runs")
    try:
        files = sorted((f for f in os.listdir(d) if f.endswith(".md")), reverse=True)
    except OSError:
        return []
    return [os.path.join(d, f) for f in files[:n]]


# ------------------------------------------------------------------ firing
def changed(rec, now=None):
    """Files that have appeared or changed since the watcher last looked and
    have settled (stopped being written). Returns (list of rel paths, new index)."""
    now = now or time.time()
    index = _scan(rec["path"], rec["pattern"])
    old = rec.get("index") or {}
    event = rec.get("event", "new")
    hits = []
    for rel, mtime in list(index.items()):
        if now - mtime < SETTLE:                 # still being written: look again next poll
            if rel in old:
                index[rel] = old[rel]            # a pending change keeps its old baseline
            else:
                del index[rel]                   # a brand-new unsettled file: re-detect once it settles
            continue
        was = old.get(rel)
        if was is None and event in ("new", "any"):
            hits.append(rel)
        elif was is not None and mtime > was + 0.5 and event in ("change", "any"):
            hits.append(rel)
    hits.sort(key=lambda r: index.get(r, 0), reverse=True)
    return hits[:MAX_BATCH], index


def _lock(rec):
    p = os.path.join(rec["dir"], "running")
    try:
        if time.time() - os.path.getmtime(p) > STALE_LOCK:
            os.remove(p)
    except OSError:
        pass
    try:
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return None
    os.write(fd, str(os.getpid()).encode())
    os.close(fd)
    return p


def running(name):
    rec = get(name)
    return bool(rec) and os.path.exists(os.path.join(rec["dir"], "running"))


def _notify(title, body):
    if shutil.which("notify-send"):
        try:
            subprocess.Popen(["notify-send", "-a", "AGX", title, body[:200]],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass


def _finish(rec, files, text, steps, error, model, t0):
    now = time.time()
    stamp = time.strftime("%Y-%m-%d-%H%M%S", time.localtime(now))
    prov, _, m = (model or "").partition("/")
    model = f"{m.rsplit('/', 1)[-1]} via {prov}" if m else model
    status = "error" if error and not text.strip() else "ok" if text.strip() else "empty"
    lines = [f"# {rec['name']}", "",
             f"{time.strftime('%A %d %B %Y, %H:%M', time.localtime(t0))} · {describe(rec)} · "
             f"{model or 'no model'} · {now - t0:.0f} s · {status}", "",
             "## Files", ""] + [f"- {f}" for f in files] + [""]
    if steps:
        lines += ["## Steps", ""] + [f"- {s}" for s in steps] + [""]
    lines += ["## Result", "", text.strip() or f"_{error or 'no answer'}_", ""]
    path = os.path.join(rec["dir"], "runs", f"{stamp}.md")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    old = sorted(f for f in os.listdir(os.path.dirname(path)) if f.endswith(".md"))
    for f in old[:-KEEP_RUNS]:
        os.remove(os.path.join(os.path.dirname(path), f))
    fresh = get(rec["slug"]) or rec
    fresh.update({"last_run": now, "last_status": status, "last_report": path, "runs": fresh.get("runs", 0) + 1})
    _save(fresh)
    first = next((l.strip("#*- ").strip() for l in text.splitlines() if l.strip()), "") or error or status
    if rec.get("project") and agent.get_project(rec["project"]):
        agent.add_project_note(rec["project"], f"watcher {rec['name']} ({status}): {first[:200]}")
    _notify(f"AGX · {rec['name']}", first)
    return path


# Read-only tools, like a routine but it never writes files either; its job is
# to read what changed and report. project_note is added when tied to a project.
TOOLS = ("web_search", "read_url", "list_files", "read_file", "search_files", "find_files", "repo_map",
         "search_chats", "remember", "use_skill", "delegate", "todo")


def fire(rec, files):
    """Run the watcher's task on the changed files; save a report. Returns the
    report path, or None if it was already running."""
    lock = _lock(rec)
    if not lock:
        return None
    project = rec.get("project") if rec.get("project") and agent.get_project(rec["project"]) else None
    tools = TOOLS + (("project_note",) if project else ())
    listed = "\n".join(f"- {f}" for f in files)
    prompt = (f"{rec['prompt']}\n\nThese files just changed in {rec['path']} "
              f"(read them there with read_file):\n{listed}\n\n"
              f"(This is your watcher \"{rec['name']}\", running on {time.strftime('%A %d %B at %H:%M')} with "
              "nobody watching. Read the files and do the task; you cannot write files or run commands. End with "
              "a short report - it becomes a desktop notification, so put the key point first.)")
    t0, text, steps, error, model = time.time(), "", [], "", ""
    try:
        for kind, val in agent.run([{"role": "user", "content": prompt}], tools=tools,
                                   approve=lambda k, a: False, cwd=rec["path"],
                                   project=project, max_steps=STEPS):
            if kind == "delta":
                text += val
            elif kind == "model":
                model = val
            elif kind == "tool_done":
                steps.append(val["summary"])
            elif kind == "error":
                error = val
    finally:
        try:
            path = _finish(rec, files, text, steps, error, model, t0)
        finally:
            try:
                os.remove(lock)
            except OSError:
                pass
    return path


def poll_once(now=None):
    """Check every enabled watcher once; fire those with settled changes.
    Returns the names fired (used by tests and the scheduler)."""
    now = now or time.time()
    fired = []
    for rec in list_all():
        if not rec.get("enabled", True) or running(rec["slug"]):
            continue
        last = rec.get("last_run") or 0
        hits, index = changed(rec, now)
        rec["index"] = index                     # always advance the baseline, even with no hits
        _save(rec)
        if hits and now - last >= COOLDOWN:
            fired.append(rec["slug"])
            threading.Thread(target=fire, args=(get(rec["slug"]), hits), daemon=True).start()
    return fired


def watcher_loop(every=20):
    os.makedirs(WATCHERS, exist_ok=True)
    with open(os.path.join(WATCHERS, ".watcher.lock"), "w", encoding="utf-8") as held:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return
        while True:
            try:
                poll_once()
            except Exception:
                pass
            time.sleep(every)


def start_watchers():
    if os.environ.get("AGX_WATCHERS", "1") != "0":
        threading.Thread(target=watcher_loop, daemon=True, name="watchers").start()


if __name__ == "__main__":
    print(json.dumps([{"name": r["name"], "where": describe(r)} for r in list_all()], indent=1))
