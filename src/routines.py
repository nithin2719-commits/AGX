#!/usr/bin/env python3
"""Routines: work AGX's assistant does on its own, on a schedule.

A routine is a prompt and a schedule written the way you would say it:

  every day at 8am · weekdays at 9:30 · every monday at 18:00
  every 2 hours · hourly · every evening · on the 1st at 10am · manual
  once: tomorrow at 7pm · in 2 hours · next friday at 17:00 · on 25 december at 9am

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

A reminder is a routine that only says its text when it is due: on the desktop,
and on the phone while Telegram or WhatsApp is connected. No model is asked.
"""
import calendar
import datetime as dt
import json, os, re, shutil, subprocess, threading, time

import agent
import providers

ROUTINES = os.path.join(providers.STATE, "routines")
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MIN_MINUTES = 15            # free tiers are shared: not more often than this
REMIND_MINUTES = 5          # a reminder asks no model, but should not nag either
_NEW = threading.Event()    # a routine was added here: the scheduler looks again at once
KEEP_RUNS = 60              # reports kept per routine
STALE_LOCK = 2 * 3600       # a run lock older than this was left by a crash
STEPS = 14                  # tool rounds: more than a chat, as nobody is there to say "go on"
NAMED = {"morning": "08:00", "noon": "12:00", "afternoon": "15:00", "evening": "18:00", "tonight": "21:00", "night": "21:00",
         "midnight": "00:00"}
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]
LAST = -1                   # the day of a monthly schedule that runs on the last one
NUMBERS = {w: str(n) for n, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)} | {
    "fifteen": "15", "twenty": "20", "thirty": "30", "forty": "40", "forty-five": "45", "fifty": "50", "sixty": "60", "ninety": "90"}
UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}
_CLOCK = r"\d{1,2}(?:[:.]\d{2})? ?(?:am|pm)?"
_MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
_WEEKDAY = r"(mon|tue|wed|thu|fri|sat|sun)(?:day|s|sday|nesday|rsday|urday)?"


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


def _hour(text, part):
    """A time of day; in the afternoon, evening or at night 7 means 19:00."""
    at = _time(text)
    h = int(at[:2])
    late = {"afternoon": 1, "evening": 1, "night": 6, "tonight": 6}.get(part)
    return f"{h + 12:02d}{at[2:]}" if late and late <= h < 12 and not re.search("am|pm", text) else at


def _one_date(t, today):
    """The date a text names ("tomorrow", "next friday", "25 dec", "2026-12-25") and what kind of name it is, or None."""
    for words, days in (("day after tomorrow", 2), ("tomorrow", 1), ("today", 0), ("", None)):
        if words and re.search(rf"\b{words}\b", t):
            return today + dt.timedelta(days=days), "day"
    m = re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", t)
    if m:
        return dt.date(*map(int, m.groups())), "date"
    m = re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?(?: of)? {_MONTH}(?:,? (\d{{4}}))?\b", t)
    d, mon, year = m.groups() if m else (None,) * 3
    if not m:
        m = re.search(rf"\b{_MONTH} (\d{{1,2}})(?:st|nd|rd|th)?(?:,? (\d{{4}}))?\b", t)
        mon, d, year = m.groups() if m else (None,) * 3
    if m:
        month = next(i for i, name in enumerate(MONTHS, 1) if name.startswith(mon))
        if year:
            return dt.date(int(year), month, int(d)), "date"
        for y in range(today.year, today.year + 9):       # 29 february is there every fourth year
            try:
                day = dt.date(y, month, int(d))
            except ValueError:
                continue
            if day >= today:
                return day, "year"
        raise ValueError(f"{MONTHS[month - 1]} has no day {d}")
    return None


def _span(t):
    """"2 hours", "1h 30m", "an hour and a half" -> a length of time, or None."""
    t = re.sub(r"\bhalf an? hour\b", "30 minutes", re.sub(r"\b(an?|1) (hour|day|week|minute) and a half\b", r"1.5 \2", t))
    total, rest = 0, re.sub(r"\band\b|,", " ", t)
    for n, unit in re.findall(r"(\d+(?:\.\d+)?|\ban?) ?(s|secs?|seconds?|m|mins?|minutes?|h|hrs?|hours?|d|days?|w|weeks?)(?![a-z])", rest):
        total += (1 if n[0] == "a" else float(n)) * UNITS[unit[0]]
    left = re.sub(r"(\d+(?:\.\d+)?|\ban?) ?(s|secs?|seconds?|m|mins?|minutes?|h|hrs?|hours?|d|days?|w|weeks?)(?![a-z])", "", rest)
    return dt.timedelta(seconds=total) if total and not left.strip() else None


def _once(t, now, only):
    """The one moment a text names, or None when it names none. `only`: a bare weekday or time means the next one too,
    and a bare hour the next one people are up at ("at 5" is 17:00)."""
    if re.match(r"\d{4}-\d\d-\d\d[t ]\d\d:\d\d", t):                    # the way programs write it
        try:
            when = dt.datetime.fromisoformat(re.sub(r"\.\d+", "", t).replace("z", "+00:00").replace("t", " "))
        except ValueError:
            return None
        when = when.astimezone().replace(tzinfo=None) if when.tzinfo else when
        if when <= now:
            raise ValueError(f"{_stamp(when, now)} has already passed")
        return when
    m = re.fullmatch(rf"(?:(?:in|after) (.+?)|(.+?) (?:from now|later))(?: at ({_CLOCK}))?", t)
    span = _span(m.group(1) or m.group(2)) if m else dt.timedelta(days=7) if t == "next week" else None
    if span:
        if m and m.group(3):
            return dt.datetime.combine((now + span).date(), dt.time(*map(int, _time(m.group(3)).split(":"))))
        return now + span
    part = next((k for k in NAMED if re.search(rf"\b{k}\b", t)), None)
    m = re.search(rf"\bat ({_CLOCK})(?= |$)", t) or re.search(r"(?<![\d-])(\d{1,2}(?:[:.]\d{2})? ?(?:am|pm)|\d{1,2}[:.]\d{2})(?= |$)", t)
    at = _hour(m.group(1), part) if m else NAMED.get(part)
    rest = (t[:m.start()] + " " + t[m.end():]) if m else t
    named = _one_date(rest, now.date())
    if not named and re.search(r"\btonight\b|\bthis (morning|afternoon|evening|night)\b", rest):
        named = now.date(), "day"
    if not named:
        w = re.search(rf"\b{_WEEKDAY}\b", rest)
        if w and (only or re.search(rf"\b(next|this|coming) {_WEEKDAY}\b", rest)):
            ahead = ([d[:3] for d in DAYS].index(w.group(1)) - now.weekday()) % 7
            named = now.date() + dt.timedelta(days=ahead or 7 * bool(re.search(r"\bnext\b", rest))), "weekday"
        elif only and re.search(r"\bthe (\d{1,2})(st|nd|rd|th)\b", rest):
            nxt = next_run({"kind": "monthly", "day": int(re.search(r"\bthe (\d{1,2})", rest).group(1)), "time": at or "09:00"}, now.timestamp())
            return dt.datetime.fromtimestamp(nxt)
        elif only and at and not re.sub(r"\b(at|in|on|the|this|morning|noon|afternoon|evening|night|midnight)\b|[ ,]", "", rest):
            named = now.date(), "weekday"
        else:
            return None
    day, kind = named
    if kind == "day" and day == now.date() and not at:
        raise ValueError("say when today, like 'today at 5pm'")
    times = [at or "09:00"]
    if only and m and not part and re.fullmatch(r"\d{1,2}", m.group(1)) and 1 <= int(m.group(1)) <= 12:
        times = [f"{h:02d}:00" for h in (int(at[:2]) % 12, int(at[:2]) % 12 + 12) if h >= 7]
    times = [dt.datetime.combine(day, dt.time(*map(int, x.split(":")))) for x in times]
    when = next((x for x in times if x > now), times[0])
    if when <= now:
        if kind == "weekday":
            when += dt.timedelta(days=7 if re.search(rf"\b{_WEEKDAY}\b", rest) else 1)
        elif kind == "year":
            when = when.replace(year=when.year + 1)
        else:
            raise ValueError(f"{_stamp(when, now)} has already passed")
    return when


def parse_schedule(text, once=False, now=None, least=MIN_MINUTES):
    """A schedule in words -> {"kind": "manual" | "every" | "daily" | "monthly" | "once", ...}. `once`: "friday at 5pm"
    and "at 7pm" mean the next one and not every one, as in a reminder. Raises ValueError with an example when it cannot
    read it."""
    t = re.sub(r"\s+", " ", (text or "").strip().lower().replace("a.m.", "am").replace("p.m.", "pm").replace("o'clock", ""))
    t = re.sub(r"[.!]+$", "", t).strip()
    if t in ("", "manual", "manually", "never", "on demand", "none"):
        return {"kind": "manual"}
    if t in ("hourly", "every hour", "each hour"):
        return {"kind": "every", "minutes": 60}
    m = re.fullmatch(r"(?:every|each) (\d+) ?(m|mins?|minutes?|h|hrs?|hours?)", t)
    if m:
        n = int(m.group(1)) * (60 if m.group(2).startswith("h") else 1)
        if n < least:
            raise ValueError(f"routines run at most every {least} minutes" + (" (the free tiers are shared)" if least == MIN_MINUTES else ""))
        return {"kind": "every", "minutes": n}
    now = now or dt.datetime.now()
    t = re.sub(rf"\b({'|'.join(sorted(NUMBERS, key=len, reverse=True))})\b(?![- ]time)", lambda w: NUMBERS[w.group(1)], t)
    m = re.match(r"(?:just )?(?:once|one[- ]time)\b[ ,:]*", t)
    t, once = (t[m.end():], True) if m else (t, once)
    help_ = (f"could not read {text!r}; try 'every day at 8am', 'weekdays at 9:30', 'every friday at 18:00', 'every 2 hours', "
             "'on the 1st at 10am', 'tomorrow at 7pm', 'in 2 hours' or 'manual'")
    again = re.search(r"\b(every|each|daily|everyday|weekly|monthly|weekdays?|weekends?|(?:mon|tues|wednes|thurs|fri|satur|sun)days)\b", t)
    if not again:
        try:
            when = _once(t, now, once)
        except ValueError as e:
            raise ValueError(str(e) if "passed" in str(e) or "today" in str(e) or "no day" in str(e) else help_)
        if when:
            return {"kind": "once", "at": round(when.timestamp())}
    at = None
    m = re.search(rf"(?:\bat )?({_CLOCK})$", t)
    clock = m.group(1) if m and not re.search(r"\bthe \d{1,2}$", t) else None
    if clock:
        t = t[:m.start()].strip()
    named = next((k for k in NAMED if re.search(rf"\b{k}s?\b", t)), None)
    if clock:
        at = _hour(clock, named)
    if named:
        at = at or NAMED[named]
        t = re.sub(rf"\b(?:in the )?{named}s?\b", " ", t)
    t = re.sub(r"\s+", " ", t).strip(" ,")
    m = re.fullmatch(r"(?:monthly|(?:every|each) month)?(?: ?on)?(?: ?the)? ?(?:(last)(?: day)?|(\d{1,2})(?:st|nd|rd|th)?)?(?: day)?"
                     r"(?: of (?:the|every|each) month)?", t)
    if m and (m.group(1) or m.group(2) or "month" in t):
        day = LAST if m.group(1) else int(m.group(2) or 1)
        if not (day == LAST or 1 <= day <= 31):
            raise ValueError(f"no month has a day {day}")
        return {"kind": "monthly", "day": day, "time": at or "09:00"}
    try:
        days = _days(t)
    except ValueError:
        raise ValueError(help_)
    return {"kind": "daily", "time": at or "09:00", "days": days}


def _stamp(when, now=None):
    now = now or dt.datetime.now()
    return f"{when:%a} {when.day} {when:%b}{'' if when.year == now.year else f' {when.year}'} at {when:%H:%M}"


def describe(sched):
    if not sched or sched.get("kind") == "manual":
        return "manual"
    if sched["kind"] == "every":
        n = sched["minutes"]
        if n % 60 == 0:
            return "hourly" if n == 60 else f"every {n // 60} hours"
        return f"every {n} minutes"
    if sched["kind"] == "once":
        return f"once, {_stamp(dt.datetime.fromtimestamp(sched['at']))}"
    if sched["kind"] == "monthly":
        n = sched["day"]
        th = "last day" if n == LAST else f"{n}{'th' if 10 < n < 14 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"
        return f"every month on the {th} at {sched['time']}"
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
    if sched["kind"] == "once":
        return sched["at"] if sched["at"] > after else None
    h, mi = map(int, sched["time"].split(":"))
    start = dt.datetime.fromtimestamp(after)
    if sched["kind"] == "monthly":
        for n in range(3):
            y, mo = divmod(start.year * 12 + start.month - 1 + n, 12)
            end = calendar.monthrange(y, mo + 1)[1]            # a month without a 31st: its last day
            cand = dt.datetime(y, mo + 1, end if sched["day"] == LAST else min(sched["day"], end), h, mi)
            if cand.timestamp() > after:
                return cand.timestamp()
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
    keep = {k: rec[k] for k in ("name", "schedule", "prompt", "say", "project", "enabled", "created", "next_run",
                                "last_run", "last_status", "last_report", "runs") if k in rec}
    os.makedirs(os.path.join(_dir(rec["slug"]), "runs"), exist_ok=True)
    tmp = os.path.join(_dir(rec["slug"]), "routine.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(keep, f, indent=1)
    os.replace(tmp, os.path.join(_dir(rec["slug"]), "routine.json"))


def add(name, schedule, prompt, project=None, say=None, key=None):
    """Create a routine, or replace the one with the same name (or `key`, its slug). say: a reminder, whose prompt is only said."""
    s = slug(key or name)
    if not s:
        raise ValueError("a routine needs a name with letters or digits")
    prompt = (prompt or "").strip()
    if not prompt:
        raise ValueError("say what the routine should do")
    old = get(s) or {}
    say = bool(old.get("say")) if say is None else bool(say)
    if old and (schedule or "").strip() == describe(old["schedule"]):
        sched = old["schedule"]                               # an edit that left the time as it was
    else:
        sched = parse_schedule(schedule, once=say, least=REMIND_MINUTES if say else MIN_MINUTES)
    if project and not agent.get_project(project):
        raise ValueError(f"there is no project called {project!r} (agx projects lists them)")
    rec = {"slug": s, "name": name.strip()[:60], "schedule": sched, "prompt": prompt[:4000], "say": say,
           "project": agent._pslug(project) if project else None, "enabled": True,
           "created": old.get("created") or time.time(), "runs": old.get("runs", 0),
           "last_run": old.get("last_run"), "last_status": old.get("last_status"),
           "last_report": old.get("last_report")}
    rec["next_run"] = next_run(sched)
    rec["enabled"] = bool(rec["next_run"]) or sched["kind"] != "once"
    os.makedirs(os.path.join(_dir(s), "files"), exist_ok=True)
    _save(rec)
    _NEW.set()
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
    rec["next_run"] = next_run(rec["schedule"], last=rec.get("last_run")) if on else None
    if on and rec["schedule"]["kind"] == "once" and not rec["next_run"]:
        raise ValueError("its time has passed; edit it to give it a new one")
    rec["enabled"] = bool(on)
    _save(rec)
    return True


def remove(name):
    rec = get(name)
    if not rec:
        return False
    shutil.rmtree(rec["dir"], ignore_errors=True)
    return not os.path.exists(rec["dir"])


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


def _notify(title, body, stay=False):
    if shutil.which("notify-send"):
        try:
            subprocess.Popen(["notify-send", "-a", "AGX", *(["-t", "0"] if stay else []), title, body[:200]],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass


# ------------------------------------------------------------------ reminders
def remind(text, when):
    """Set a reminder; returns its record. Two with the same words and time are one."""
    text = re.sub(r"\s+", " ", text or "").strip()
    if not text:
        raise ValueError("say what to be reminded of")
    if (when or "").strip().lower() in ("", "manual", "never", "none"):
        raise ValueError("say when: 'in 20 minutes', 'tomorrow at 7pm', 'every day at 9'")
    base = slug(text) or "reminder"
    key = next(k for k in [base] + [f"{base[:36]}-{i}" for i in range(2, 999)]
               if not get(k) or get(k).get("say") and get(k)["prompt"] == text)
    return add(text, when, text, say=True, key=key)


def reminders():
    return [r for r in list_all() if r.get("say")]


def _say(rec):
    """Say a reminder that is due, everywhere the user may be, and set its next time. A one-time one is then gone."""
    now, due_at, text = time.time(), rec.get("next_run") or 0, rec["prompt"]
    if due_at and now - due_at > 600:                  # the computer was off or asleep
        text += f" (it was due {_stamp(dt.datetime.fromtimestamp(due_at))})"
    _notify("Reminder", text, stay=True)
    for name in ("wabot", "tgbot"):                    # to one phone app: whichever is connected (they run in the dashboard)
        try:
            if __import__(name).notify_owner(f"\u23f0 {text}"):
                break
        except Exception:
            pass
    try:
        import voice
        voice.notify_spoken(f"Reminder: {text}")       # only when spoken notifications are switched on
    except Exception:
        pass
    fresh = get(rec["slug"])
    if fresh and fresh["schedule"]["kind"] == "once" and now >= fresh["schedule"]["at"]:
        remove(rec["slug"])
    elif fresh:
        fresh.update({"last_run": now, "last_status": "ok", "runs": fresh.get("runs", 0) + 1})
        fresh["next_run"] = next_run(fresh["schedule"], after=now, last=now) if fresh.get("enabled", True) else None
        _save(fresh)
    return text


def scheduler_running():
    """True when some AGX on this computer starts routines (the dashboard does)."""
    from agx_env.core.locks import FileLock
    os.makedirs(ROUTINES, exist_ok=True)
    lock = FileLock(os.path.join(ROUTINES, ".scheduler.lock"), timeout=0.05)
    if lock.acquire():
        lock.release()
        return False
    return True


# ------------------------------------------------------------------ a run's report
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
    if fresh["schedule"].get("kind") == "once" and now >= fresh["schedule"]["at"]:
        fresh["enabled"] = False                          # that was it; the report stays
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
        if args.get("site") in sites and not args.get("weighty"):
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
    if rec.get("say"):
        try:
            yield "delta", _say(rec)
            yield "done", ""
        finally:
            try:
                os.remove(lock)
            except OSError:
                pass                                      # a one-time reminder took its folder with it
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
    lock = FileLock(os.path.join(ROUTINES, ".scheduler.lock"), timeout=1)      # longer than scheduler_running() holds it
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
                soon = min((r["next_run"] for r in list_all() if r.get("enabled", True) and (r.get("next_run") or 0) > time.time()), default=0)
            except Exception:
                soon = 0                                # one bad routine never stops the others
            _NEW.wait(min(every, max(.2, soon - time.time())) if soon else every)
            _NEW.clear()
    finally:
        lock.release()


def start_scheduler():
    if os.environ.get("AGX_ROUTINES", "1") != "0":
        threading.Thread(target=scheduler, daemon=True, name="routines").start()
