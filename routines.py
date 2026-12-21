#!/usr/bin/env python3
"""Routines: work AGX's assistant does on its own, on a schedule.

A routine is a prompt and a schedule written the way you would say it:

  every day at 8am · weekdays at 9:30 · every monday at 18:00
  every 2 hours · hourly · every evening · manual

The dashboard service, which is always running, starts each routine when it
is due (and once on start-up for a run missed while the machine was off);
`agx routine run <name>` runs one now. The assistant gets its usual tools -
web search, reading pages and files, the code sandbox, memory, skills - but
nobody is there to say yes, so:

  - files are written only in the routine's own folder, or its project's
  - code runs only in the sandbox (no network, no home folder)
  - shell commands are never run

Every run is saved as a Markdown report in state/routines/<name>/runs/, a
routine tied to a project adds a note to it, and a desktop notification says
it is done.
"""
import datetime as dt
import json, os, re, shutil, subprocess, threading, time

import agent
import providers

ROUTINES = os.path.join(providers.STATE, "routines")
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MIN_MINUTES = 15            # free tiers are shared: not more often than this
KEEP_RUNS = 60              # reports kept per routine
STALE_LOCK = 2 * 3600       # a run lock older than this was left by a crash
STEPS = 14                  # tool rounds: more than a chat, as nobody is there to say "go on"
NAMED = {"morning": "08:00", "noon": "12:00", "afternoon": "15:00", "evening": "18:00", "night": "21:00"}


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:40]


# ------------------------------------------------------------------ schedules
def _time(text):
    m = re.fullmatch(r"(\d{1,2})(?:[:.](\d{2}))? ?(am|pm)?", text.strip())
    if not m:
        raise ValueError(f"{text!r} is not a time (try 8am, 08:30 or 18:00)")
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if ap == "pm" and h < 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    if not (0 <= h < 24 and 0 <= mi < 60):
        raise ValueError(f"{text!r} is not a time of day")
    return f"{h:02d}:{mi:02d}"


def _days(text):
    """'weekdays' / 'mon, wed and fri' / 'every day' -> sorted weekday numbers."""
    t = re.sub(r"\b(every|each|on|weekly|the)\b", " ", text)
    t = re.sub(r"\s+", " ", t).strip()
    if t in ("", "day", "daily", "everyday", "days", "day of the week"):
        return list(range(7))
    if t in ("weekday", "weekdays", "working day", "working days"):
        return [0, 1, 2, 3, 4]
    if t in ("weekend", "weekends"):
        return [5, 6]
    out = []
    for word in re.split(r"[ ,/&]+|\band\b", t):
        word = word.strip()
        if not word:
            continue
        hit = [i for i, d in enumerate(DAYS) if word.rstrip("s").startswith(d[:3]) and d.startswith(word.rstrip("s")[:3])]
        if not hit:
            raise ValueError(f"{word!r} is not a day")
        out += hit
    return sorted(set(out))


def parse_schedule(text):
    """A schedule in words -> {"kind": "manual" | "every" | "daily", ...}.
    Raises ValueError with an example when it cannot read it."""
    t = re.sub(r"\s+", " ", (text or "").strip().lower())
    if t in ("", "manual", "manually", "never", "on demand", "none"):
        return {"kind": "manual"}
    if t in ("hourly", "every hour", "each hour"):
        return {"kind": "every", "minutes": 60}
    m = re.fullmatch(r"(?:every|each) (\d+) ?(m|mins?|minutes?|h|hrs?|hours?)", t)
    if m:
        n = int(m.group(1)) * (60 if m.group(2).startswith("h") else 1)
        if n < MIN_MINUTES:
            raise ValueError(f"routines run at most every {MIN_MINUTES} minutes (the free tiers are shared)")
        return {"kind": "every", "minutes": n}
    at = None
    m = re.search(r"(?:\bat )?(\d{1,2}(?:[:.]\d{2})? ?(?:am|pm)?)$", t)
    if m and re.search(r"\d", m.group(1)):
        at = _time(m.group(1))
        t = t[:m.start()].strip()
    named = next((k for k in NAMED if re.search(rf"\b{k}s?\b", t)), None)
    if named:
        at = at or NAMED[named]
        t = re.sub(rf"\b{named}s?\b", " ", t)
    try:
        days = _days(t)
    except ValueError:
        raise ValueError(f"could not read {text!r}; try 'every day at 8am', 'weekdays at 9:30', "
                         "'every friday at 18:00', 'every 2 hours' or 'manual'")
    return {"kind": "daily", "time": at or "09:00", "days": days}


def describe(sched):
    if not sched or sched.get("kind") == "manual":
        return "manual"
    if sched["kind"] == "every":
        n = sched["minutes"]
        if n % 60 == 0:
            return "hourly" if n == 60 else f"every {n // 60} hours"
        return f"every {n} minutes"
    days = sched.get("days") or list(range(7))
    when = ("every day" if len(days) == 7 else "weekdays" if days == [0, 1, 2, 3, 4]
            else "weekends" if days == [5, 6] else f"every {DAYS[days[0]].title()}" if len(days) == 1
            else ", ".join(DAYS[d][:3].title() for d in days))
    return f"{when} at {sched['time']}"


def next_run(sched, after=None, last=None):
    """The next time (epoch seconds) a schedule is due after `after`, or None."""
    after = time.time() if after is None else after
    if not sched or sched.get("kind") == "manual":
        return None
    if sched["kind"] == "every":
        base = last if last else after
        nxt = base + sched["minutes"] * 60
        return nxt if nxt > after else after + sched["minutes"] * 60
    h, mi = map(int, sched["time"].split(":"))
    start = dt.datetime.fromtimestamp(after)
    for d in range(0, 8):
        day = start.date() + dt.timedelta(days=d)
        if day.weekday() not in (sched.get("days") or range(7)):
            continue
        cand = dt.datetime.combine(day, dt.time(h, mi))
        if cand.timestamp() > after:
            return cand.timestamp()
    return None


# ------------------------------------------------------------------ the store
def _dir(s):
    return os.path.join(ROUTINES, s)


def get(name):
    s = slug(name)
    try:
        with open(os.path.join(_dir(s), "routine.json"), encoding="utf-8") as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return None
    return {**rec, "slug": s, "dir": _dir(s), "files": os.path.join(_dir(s), "files")}


def _save(rec):
    keep = {k: rec[k] for k in ("name", "schedule", "prompt", "project", "enabled", "created", "next_run",
                                "last_run", "last_status", "last_report", "runs") if k in rec}
    os.makedirs(os.path.join(_dir(rec["slug"]), "runs"), exist_ok=True)
    tmp = os.path.join(_dir(rec["slug"]), "routine.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(keep, f, indent=1)
    os.replace(tmp, os.path.join(_dir(rec["slug"]), "routine.json"))


def add(name, schedule, prompt, project=None):
    """Create a routine (or replace one with the same name)."""
    s = slug(name)
    if not s:
        raise ValueError("a routine needs a name with letters or digits")
    prompt = (prompt or "").strip()
    if not prompt:
        raise ValueError("say what the routine should do")
    sched = parse_schedule(schedule)
    if project and not agent.get_project(project):
        raise ValueError(f"there is no project called {project!r} (agx projects lists them)")
    old = get(s) or {}
    rec = {"slug": s, "name": name.strip()[:60], "schedule": sched, "prompt": prompt[:4000],
           "project": agent._pslug(project) if project else None, "enabled": True,
           "created": old.get("created") or time.time(), "runs": old.get("runs", 0),
           "last_run": old.get("last_run"), "last_status": old.get("last_status"),
           "last_report": old.get("last_report")}
    rec["next_run"] = next_run(sched)
    os.makedirs(os.path.join(_dir(s), "files"), exist_ok=True)
    _save(rec)
    return get(s)


def list_all():
    out = []
    if os.path.isdir(ROUTINES):
        for s in os.listdir(ROUTINES):
            rec = get(s)
            if rec:
                out.append(rec)
    return sorted(out, key=lambda r: (not r.get("enabled", True), r.get("next_run") or 9e18, r["slug"]))


TEMPLATES = [
    {"id": "ai-trend-brief", "name": "AI & Agent Radar", "schedule": "every day at 8am",
     "about": "New agent, MCP and local-model tools from Hacker News, GitHub and arXiv, with links.",
     "prompt": "Use trend_watch with keywords=['agent','mcp','llm','localai','ollama'] across sources=['hn','github','arxiv-ai']. Summarize top new tools and releases with links."},
    {"id": "cve-ctf-watch", "name": "Security & CVE Digest", "schedule": "every day at 9am",
     "about": "The last day's serious CVEs, and what people say about Linux, Chrome and OpenSSL.",
     "prompt": "Use trend_watch with keywords=['cve','exploit','linux','kernel','chrome','openssl'] across sources=['hn'] and web_search for critical CVEs published in the last 24 hours."},
    {"id": "github-radar", "name": "GitHub Trending Radar", "schedule": "weekdays at 18:00",
     "about": "Open-source projects people are starring in voice, Hyprland, Python and MCP.",
     "prompt": "Use trend_watch with keywords=['voice','hyprland','python','mcp'] and sources=['github']. Highlight notable open-source projects."},
]


def templates():
    """Curated TrendRadar & research starter routine presets."""
    return [dict(t) for t in TEMPLATES]


def set_enabled(name, on):
    rec = get(name)
    if not rec:
        return False
    rec["enabled"] = bool(on)
    rec["next_run"] = next_run(rec["schedule"], last=rec.get("last_run")) if on else None
    _save(rec)
    return True


def remove(name):
    rec = get(name)
    if not rec:
        return False
    shutil.rmtree(rec["dir"])
    return True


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


# ------------------------------------------------------------------ running
def _lock(rec):
    """Claim the routine for one run, across processes (agx and the
    dashboard). Returns the lock path, or None if it is already running."""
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


def _finish(rec, text, steps, error, model, t0, stopped):
    now = time.time()
    stamp = time.strftime("%Y-%m-%d-%H%M%S", time.localtime(now))
    prov, _, m = (model or "").partition("/")
    model = f"{m.rsplit('/', 1)[-1]} via {prov}" if m else model
    status = "stopped" if stopped else "error" if error and not text else "ok" if text.strip() else "empty"
    lines = [f"# {rec['name']}", "",
             f"{time.strftime('%A %d %B %Y, %H:%M', time.localtime(t0))} · {describe(rec['schedule'])} · "
             f"{model or 'no model'} · {now - t0:.0f} s · {len(steps)} tool{'s' if len(steps) != 1 else ''} · {status}", ""]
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
    fresh = get(rec["slug"]) or rec                       # it may have been edited meanwhile
    fresh.update({"last_run": now, "last_status": status, "last_report": path, "runs": fresh.get("runs", 0) + 1})
    fresh["next_run"] = next_run(fresh["schedule"], after=now, last=now) if fresh.get("enabled", True) else None
    _save(fresh)
    first = next((l.strip("#*- ").strip() for l in text.splitlines() if l.strip()), "") or error or status
    if rec.get("project") and agent.get_project(rec["project"]):
        agent.add_project_note(rec["project"], f"routine {rec['name']} ran ({status}): {first[:200]}")
    _notify(f"AGX · {rec['name']}", first)
    return path


def approver(rec):
    """What a routine may do with nobody watching: write in its own folder,
    never run shell commands, and click or type in the browser only when your
    phone says yes (Telegram buttons, while the dashboard runs the bot)."""
    sites = set()

    def approve(kind, args):
        if kind in ("run_command", "computer"):     # nobody is watching the desktop
            return False
        if kind != "browser":
            return True
        if args.get("site") in sites:
            return True
        try:
            import tgbot
            ans = tgbot.ask_owner(f"⏰ Routine “{rec['name']}”\n" + tgbot.browser_question(args))
        except Exception:
            ans = ""
        if ans == "a":
            sites.add(args.get("site"))
        return ans in ("y", "a")
    return approve


def stream(name):
    """Run a routine now. Yields the assistant's events, like agent.run, and
    saves the report when it ends (also when it is stopped)."""
    rec = get(name)
    if not rec:
        yield "error", f"no routine called {name!r} (agx routines lists them)"
        return
    lock = _lock(rec)
    if not lock:
        yield "error", f"{rec['name']} is already running"
        return
    project = rec.get("project") if rec.get("project") and agent.get_project(rec["project"]) else None
    os.makedirs(rec["files"], exist_ok=True)
    where = "the project's folder" if project else "this routine's own folder"
    prompt = (f"{rec['prompt']}\n\n(This is your routine \"{rec['name']}\" ({describe(rec['schedule'])}), "
              f"running on {time.strftime('%A %d %B %Y at %H:%M')} with nobody watching. Do the work with "
              f"your tools; files you write go in {where}. End with a short report of what you found or did.)")
    t0, text, steps, error, model, stopped = time.time(), "", [], "", "", True
    try:
        tools = [t for t in agent.UNATTENDED if t != "project_note" or project]   # no shell commands, ever
        for kind, val in agent.run([{"role": "user", "content": prompt}], tools=tools,
                                   approve=approver(rec),
                                   cwd=None if project else rec["files"], project=project, max_steps=STEPS):
            if kind == "delta":
                text += val
            elif kind == "model":
                model = val
            elif kind == "tool_done":
                steps.append(val["summary"])
            elif kind == "error":
                error = val
            yield kind, val
        stopped = False
    finally:
        try:
            _finish(rec, text, steps, error, model, t0, stopped)
        finally:
            try:
                os.remove(lock)
            except OSError:
                pass


def run_now(name, *, idempotency_key=None):
    """Run a routine to the end under IdempotentJobRunner lock/receipt control and return its report path."""
    from agx_env.automation.job_runner import IdempotentJobRunner

    def _exec():
        for _ in stream(name):
            pass
        rec = get(name)
        return rec.get("last_report") if rec else None

    res = IdempotentJobRunner().run_once(f"routine:{name}", str(idempotency_key or ""), _exec)
    if res.get("replayed"):
        rec = get(name)
        return rec.get("last_report") if rec else None
    return res.get("result")


def due(now=None):
    now = time.time() if now is None else now
    return [r for r in list_all() if r.get("enabled", True) and r.get("next_run") and r["next_run"] <= now
            and not running(r["slug"])]


def scheduler(every=30):
    """Start due routines forever; the dashboard service runs this. Only one
    scheduler runs at a time across Linux and Windows."""
    from agx_env.core.locks import FileLock

    os.makedirs(ROUTINES, exist_ok=True)
    lock = FileLock(os.path.join(ROUTINES, ".scheduler.lock"), timeout=0.05)
    if not lock.acquire():
        return
    try:
        while True:
            try:
                for r in due():
                    idem_key = f"routine:{r['slug']}:{int(r.get('next_run') or 0)}"
                    threading.Thread(
                        target=run_now,
                        args=(r["slug"],),
                        kwargs={"idempotency_key": idem_key},
                        daemon=True,
                    ).start()
            except Exception:
                pass                                    # one bad routine never stops the others
            time.sleep(every)
    finally:
        lock.release()


def start_scheduler():
    if os.environ.get("AGX_ROUTINES", "1") != "0":
        threading.Thread(target=scheduler, daemon=True, name="routines").start()
