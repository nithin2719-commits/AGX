"""What AGX's two phone gateways share (wabot.py for WhatsApp, tgbot.py for Telegram): how it writes to a phone, which part
of a reply is sent, and the plain words it acts on at once, without a model."""
import re
import time

NEW_CHAT_AFTER = 6 * 3600        # quiet this long, and the next message starts a new chat
PICTURES = ("browser", "computer", "draw")        # tools that hand over a picture
WAIT = 45                        # seconds a message may wait for a busy model: a good answer late beats a poor one now


# ------------------------------------------------------------------ how it writes
def brief(app, tools, switch):
    """The assistant's instructions on a phone. The usual ones are for work at a desk (files, tests, long Markdown answers);
    sent to a phone they make it slow to answer and long when it does."""
    import agent
    has = set(tools)
    lines = [
        f"You are AGX, the user's own assistant. You run on their Linux laptop, and they are texting you from their phone, on {app}.",
        "",
        "Write the way a sharp friend texts: the answer first, in one to four short lines. No preamble, headings, tables or "
        "\"let me know if\". Longer only when they ask for detail, or when the thing itself is long (code, steps, a list).",
        "They type fast: typos, slang, two languages in one sentence. Go by what they most likely mean, and answer in their "
        "language and tone. Ask back only when a wrong guess would do harm. Most messages need no tool: answer from what you know.",
        "",
        "When they want something done, do it now, with a tool. Not when it is for later, though (\"when I say go\", \"once I'm gone\"): do "
        "not do it yet. You wake up only when they text you or at a time that is set, so say which of the two it will be. Never ask \"shall I go ahead?\": whatever needs their yes is "
        "asked for you. Say it is done only when the tool said so; if it failed, try another way, then say in a few words what "
        "went wrong. Never say you cannot do something that one of your tools does:",
    ]
    for tool, line in (
        ("computer", "computer: their laptop. Lock it, volume, brightness, mute, music, battery and how it is doing, a screenshot, "
                     "open windows and apps, sleep, restart, shut down; the last three and locking also later, with after. It cannot "
                     "unlock the screen: that takes their password, at the laptop."),
        ("run_command", "run_command: anything else on the laptop, in their home folder. One plain command at a time, nothing that waits for "
                        "a keyboard (so no sudo), nothing destructive they did not ask for. Say what came out, not how you ran it."),
        ("draw", "draw: any picture they ask for."),
        ("web_search", "web_search, read_url: anything recent, or that you are not sure of. Give a link when it helps."),
        ("browser", "To look something up use web_search, not the browser. " + agent.BROWSER_RULES),
        ("remind", "remind: reminders; say when it is set for."),
        ("remember", "remember: lasting facts they tell you about themselves."),
        ("search_chats", "search_chats: when they mean something from an earlier conversation."),
    ):
        if tool in has:
            lines.append("- " + line)
    if "run_command" not in has:
        lines.append(f"Running commands on the laptop from here is switched off. If they want that, tell them how to switch it on: {switch}.")
    if has & set(PICTURES):
        lines.append("Pictures reach them by themselves: do not describe them or link to them.")
    if "use_skill" in has and agent.skills():
        lines.append("use_skill gives you instructions for special jobs: " + ", ".join(agent.skills()) + ".")
    known = agent.memory()[-30:]
    if known:
        lines.append("What you know about them:\n" + "\n".join(f"- {m}" for m in known))
    if not has:                                                  # a photo: it goes to a model without agent.run, which adds the clock
        lines.append(f"It is {time.strftime('%A %d %B %Y, %H:%M')}.")
    return "\n".join(lines)


def now(tools):
    """How the laptop is at this moment: agent.run puts it in front of the newest message, beside the clock."""
    if "computer" not in tools:
        return []
    from agx_env.platforms import session
    try:
        later = session.planned()
        return (["The laptop's screen is locked right now, so nothing can be opened, typed or clicked on it."] if session.screen_locked() else []) + [
            f"Set for later on the laptop: {', '.join(later)} (the computer tool's cancel takes it back)." if later else
            "Nothing is set for later on the laptop: no shutdown, restart, sleep or lock."]
    except Exception:
        return []


def answer(pieces):
    """A reply that was written in pieces, between tool calls, as one message. The last piece is the answer; one before it is
    mostly "let me check that", and only kept when it is more than a line or two."""
    pieces = [p.strip() for p in pieces if p.strip()]
    return "\n\n".join(p for i, p in enumerate(pieces) if i == len(pieces) - 1 or len(p) > 280 or "```" in p)


def did(used):
    """The line under an answer: the commands that ran on the computer. What was looked up needs no mention. `used` is what
    agent.run said when each tool was done."""
    ran = []
    for t in used:
        if t["name"] == "run_command" and "exit" in (t.get("result") or {}):
            ran.append(f"ran `{str(t['args'].get('command'))[:60]}`" + (f" (exit {t['result']['exit']})" if t["result"]["exit"] else ""))
        elif t["name"] == "crew_run":
            ran.append(t["summary"])
    return "\n\n_" + " · ".join(ran[:4]) + ("…" if len(ran) > 4 else "") + "_" if ran else ""


def keep_quick(record, keep, text, said):
    """Plain words are done without a model, but belong to the chat: "cancel that" a minute later is about them."""
    c, said = record(), said.replace("*", "")
    c["log"] += [{"role": "user", "content": text, "kind": "text", "at": time.strftime("%H:%M")},
                 {"role": "assistant", "content": said, "kind": "text", "tools": [f"computer: {said}"]}]
    keep(c)


# What a model says it did. Without a tool call it did nothing at all.
_CLAIM = re.compile(r"\b(?:(?:un)?(?:locked|muted|paused)|opened|launched|closed|restarted|installed|deleted|removed|saved|created|moved|"
                    r"scheduled|cancell?ed|turned (?:\w+ ){0,3}(?:on|off|up|down)|(?:is|been|now) set|set (?:to|for|at|the|your|a)|"
                    r"shut(?:ting)? down|playing|sent|done)\b", re.I)
_QUESTION = re.compile(r"(?:is|are|was|were|did|do|does|has|have|what|whats|what's|why|how|when|where|which|who)\b", re.I)


def run(msgs, **kw):
    """agent.run for someone on their phone. A busy model is waited for rather than swapped for the small one on this computer,
    and when they asked for something and a short answer says it was done ("Got it, cancelled.") although no tool ran, it is sent
    back once."""
    import agent
    kw.setdefault("ctx", {})["now"] = now(kw.get("tools") or ())
    request = not _QUESTION.match(str(msgs[-1]["content"]).strip())
    for tries in (1, 2):
        said, tools = "", False
        for kind, val in agent.run(msgs, plain=True, wait=WAIT, **kw):
            if kind == "delta":
                said += val
            elif kind == "tool":
                tools = True
            if kind != "done":
                yield kind, val
        if tools or not request or len(said) > 200 or not _CLAIM.search(said):
            break
        if tries == 2:
            yield "note", "No tool ran for this answer, so nothing on the laptop was changed."
            break
        msgs = msgs + [{"role": "assistant", "content": said}, {"role": "user", "content": (
            "(A check, not from me: no tool ran for that answer, so nothing was done and nothing was looked up. If it says that something "
            "is done or set, do it now with a tool, or say plainly that it is not. If it was right without one, send it again.)")}]
        yield "again", ""
    yield "done", ""


def fresh(chat):
    """Whether a saved chat is still the one going on. A message days later is about something new, and old turns only confuse."""
    return bool(chat) and time.time() - (chat.get("at") or 0) / 1000 < NEW_CHAT_AFTER


# ------------------------------------------------------------------ plain words, done at once
_LEAD = re.compile(r"^(?:(?:hey|hi|yo|ok|okay|so|and|now|just|please|pls|plz|agx|bro+|bruh|dude|machi|machan|dei|can you|could you|will you)\s+)+")
_TAIL = re.compile(r"(?:\s+(?:please|pls|plz|now|right now|asap|fast|quick|quickly|for me|agx|bro+|bruh|dude|man|machi|machan|da|thanks|thank you|thx))+$")
_PC = r"(?: (?:(?:the|my|this) )?(?:pc|laptop|computer|system|machine|desktop|lap))?"
_SONG = r"(?: (?:it|this|(?:(?:the|this) )?(?:music|song|track|video)))?"
_SOUND = r"(?: (?:it|(?:(?:the|my) )?(?:sound|volume|audio|music)))?"
WORDS = [(re.compile(p), do, say) for p, do, say in (
    (rf"(?:(?:run|use|do|start|turn on) )?(?:hypr ?)?lock(?: ?screen)?(?: it| down| (?:the |my )?screen)?{_PC}", {"op": "lock"}, "🔒 Locked."),
    (rf"(?:shut ?down|shut it down|power ?off|switch off|turn off)(?: it)?{_PC}", {"op": "poweroff"}, "⏻ Shutting down. Bye!"),
    (rf"(?:restart|reboot)(?: it)?{_PC}", {"op": "reboot"}, "↻ Restarting…"),
    (rf"(?:sleep|suspend)(?: it)?{_PC}|put (?:it|(?:the |my )?(?:pc|laptop|computer)) to sleep", {"op": "sleep"}, "☾ Going to sleep."),
    (rf"mute{_SOUND}{_PC}|(?:sound|volume) off", {"op": "mute", "value": 1}, "🔇 Muted."),
    (rf"unmute{_SOUND}{_PC}|(?:sound|volume) on", {"op": "mute", "value": 0}, "🔊 Sound is on."),
    (rf"pause{_SONG}|stop (?:the )?(?:music|song|video)", {"op": "pause"}, "⏸ Paused."),
    (rf"(?:play|resume|unpause){_SONG}", {"op": "resume"}, "▶ Playing."),
    (r"play ?pause", {"op": "play"}, "⏯ Play/pause."),
    (rf"(?:next|skip){_SONG}(?: one)?", {"op": "next"}, "⏭ Next."),
    (rf"(?:prev|previous){_SONG}(?: one)?", {"op": "prev"}, "⏮ Previous."),
    (r"(?:cancel|stop|abort|call off|forget|dont|do not)(?: (?:the|that|my))? (?:planned )?(?:shut ?down|restart|reboot|power ?off|sleep|lock|timer)",
     {"op": "cancel"}, ""),
    (r"status|health|system|sys|stats", {"op": "card"}, ""),
    (r"bat|charge", {"op": "read", "what": "battery"}, ""),
    (r"wi ?fi|internet", {"op": "read", "what": "wifi"}, ""),
    (r"(?:(?:whats |what is |show )?(?:my |the )?)?ip(?: address)?", {"op": "ip"}, ""),
)]
POWER = {"sleep": "☾", "reboot": "↻", "poweroff": "⏻"}
BYE = {do["op"]: say for _, do, say in WORDS if do["op"] in POWER}
_WHEN = re.compile(r"(.*?) ?\b(?:in|after) (?:about |another )?(half an hour|half hour|an hour|a minute|(\d{1,4}) ?"
                   r"(m|mins?|minutes?|h|hrs?|hours?)?)(?: from now)?\b ?(.*)")


def quick(text):
    """What a message asks for when all of it is one well-known action: {"op": ..., "say": ...}, or None. A sentence that only
    mentions one ("lock it after the download") is for the assistant."""
    low = re.sub(r"[^a-z0-9%\s]+", " ", re.sub(r"['\u2019]", "", str(text or "").lower()))
    low = re.sub(r"\s+", " ", low).strip()
    bare = _TAIL.sub("", _LEAD.sub("", low)).strip()
    m = _WHEN.fullmatch(bare)
    if m:                                               # "shutdown in 10 mins", "in half an hour restart"
        after = (int(m[3]) * (60 if (m[4] or "m")[0] == "h" else 1) if m[3] else 30 if "half" in m[2] else 60 if "hour" in m[2] else 1)
        q = quick(f"{m[1]} {m[5]}") if 0 < after <= 1440 else None
        return dict(q, after=after) if q and (q["op"] in POWER or q["op"] == "lock") else None
    if bare in ("cancel", "cancel it", "cancel that"):
        from agx_env.platforms.session import planned
        return {"op": "cancel", "say": ""} if planned() else None
    for pat, do, say in WORDS:
        if pat.fullmatch(bare):
            return dict(do, say=say)
    m = re.fullmatch(r"(?:go to|switch to|open|show|change to)?(?: the| my)? ?(?:work ?space|ws) (\d{1,2})|(?:go to|switch to|open|show)(?: the| my)? (first|second|third|fourth|fifth) work ?space", bare)
    if m:
        n = m[1] or str(["first", "second", "third", "fourth", "fifth"].index(m[2]) + 1)
        return {"op": "workspace", "to": n, "say": f"🖥 On workspace {n}."}
    m = re.fullmatch(r"(?:open|launch|start)(?: up)? ([a-z0-9 ]{2,30})", bare)
    if m and len(m[1].split()) <= 3:
        import agent
        if agent.app_command(m[1], listed=True):
            return {"op": "launch", "to": m[1], "say": f"👍 Opened {m[1]}."}
    from agx_env.interfaces.voice_runtime import match_fast_path          # the wider set spoken commands use
    hit = match_fast_path(bare)
    if not hit or hit["intent"] not in ("computer", "facts", "time", "date"):
        return None
    if hit["intent"] == "facts":
        return {"op": "read", "what": hit["args"]["what"], "say": ""}
    if hit["intent"] != "computer":
        return {"op": "say", "say": hit["reply"]}
    do = dict(hit["args"], op=hit["args"]["action"])
    do.pop("action")
    if "step" in do:
        up = do["step"] > 0
        do["say"] = {"volume": "🔊 Louder." if up else "🔉 Quieter.", "brightness": "☀️ Brighter." if up else "🌙 Dimmer."}[do["op"]]
    elif do["op"] in ("volume", "brightness"):
        do["say"] = ("🔊 Volume" if do["op"] == "volume" else "☀️ Brightness") + f" {do['value']}%."
    else:
        do.update({"lock": {"say": "🔒 Locked."}, "next": {"say": "⏭ Next."}, "previous": {"op": "prev", "say": "⏮ Previous."},
                   "pause": {"say": "⏸ Paused."}, "play": {"op": "resume", "say": "▶ Playing."},
                   "unmute": {"op": "mute", "value": 0, "say": "🔊 Sound is on."}}[do["op"]])
    return do


def act(q, actor, approve=None):
    """Do what quick() found, except turning the computer off, which each gateway asks about first. What to answer, or None
    when a model should take the message after all."""
    import workspace
    op = q["op"]
    if op == "say":
        return q["say"]
    if op == "read":
        return workspace._facts_answer(q["what"], workspace.voice_facts(max_age=20, wait=3.0))
    if op == "ip":
        import agent
        r = agent.run_command("ip -brief -4 addr show up", timeout=10)
        rows = [line.split() for line in (r.get("stdout") or "").splitlines()]
        rows = [f"{w[0]}: {w[2].split('/')[0]}" for w in rows if len(w) > 2 and w[0] != "lo"]
        return "🌐 " + "\n🌐 ".join(rows) if rows else "Not connected to any network."
    if op in ("launch", "workspace"):
        import agent
        r = agent.run_tool("computer", {"action": "launch" if op == "launch" else "switch_workspace", "text": q["to"]}, approve=approve, ctx={"actor": actor})
        return q["say"] if r.get("ok") else "Okay, didn't open it." if "not approve" in str(r.get("error")) else f"⚠️ That didn't work: {r.get('error') or 'the desktop did not answer'}"
    r = workspace.computer_do({k: v for k, v in dict(q, _actor=actor).items() if k not in ("say", "what")})
    if r.get("ok"):
        if q.get("after"):
            return planned_text("🔒", r)
        return f"👌 {r.get('msg')}." if op == "cancel" else "🔒 Already locked." if "Already" in str(r.get("msg")) else q["say"]
    why = r.get("msg") or "no reason given"
    return "Nothing is playing." if "No players" in why else f"⚠️ That didn't work: {why}"


def planned_text(sign, r):
    return f"{sign} {r.get('msg')}. Say *cancel* to stop it."


def plain_power(cmd):
    """What quick() would say, for a shell command that only locks the screen or turns the computer off ("shutdown +10"), else
    None. These go through the computer's own controls: as a command, a lock screen dies with the command, and power is
    refused outright."""
    from agx_env.core.security import lock_command
    low = (cmd or "").lower()
    words = [w for w in low.split() if w not in ("sudo", "systemctl", "loginctl", "now", "-h", "-p", "+0", "-i")]
    if words == ["shutdown", "-c"]:
        return {"op": "cancel", "say": ""}
    m = re.fullmatch(r"\+?(\d{1,4})", words[-1]) if words[:1] == ["shutdown"] else None
    if m:
        words.pop()
    op = ("poweroff" if words in (["shutdown"], ["poweroff"], ["halt"]) else "reboot" if words in (["reboot"], ["shutdown", "-r"]) else
          "sleep" if words in (["suspend"], ["hibernate"], ["hybrid-sleep"], ["sleep"]) else
          "lock" if "unlock" not in low and len(low.split()) <= 3 and lock_command(low) not in ("", "pkill", "killall") else "")
    return {"op": op, "say": "🔒 Locked.", **({"after": int(m[1])} if m else {})} if op else None


# ------------------------------------------------------------------ said the same way on both
def power_question(args):
    from agx_env.platforms.session import power_question as words
    return f"{POWER.get(args.get('action'), '')} *{words(args)}*".strip()


def said_to_open(args, said):
    """True when a program or site about to be opened is one they named themselves, and nothing more than its name."""
    text = str(args.get("text") or "")
    if not str(args.get("action")).startswith("launch") or not re.fullmatch(r"[\w./:+ -]{1,60}", text):
        return False
    import agent
    return bool(agent.app_command(text, listed=True)) and any(len(w) > 2 and w in text.lower() for w in re.findall(r"[a-z0-9]+", str(said).lower()))


def desktop_question(args):
    """What is asked before something is opened, typed or clicked on the desktop. All of it is shown."""
    from agx_env.platforms import desktop_guard
    text = str(args.get("text") or "")
    if str(args.get("action")).startswith("launch") and re.fullmatch(r"[\w./:+ -]{1,60}", text):
        return f"Open *{text}* on your laptop?"
    return f"{desktop_guard.question(args)}\n```{args['shown']}```"


def browser_ok(args, said, sites, ask, auto=False):
    """May AGX take this step in the browser? `said` is what they wrote, `sites` the ones they said always for. With auto-run on
    nothing is asked but what they did not ask for: a payment, or sending or deleting on its own account."""
    import browser
    ahead = browser.goes_ahead(args, said)
    if ahead and (auto or args.get("site", "") in sites):
        return True
    ans = ask(browser_question(args))
    if ans == "a" and not args.get("weighty"):
        sites.add(args.get("site", ""))
    return ans in ("y", "a")


def browser_question(args):
    verb = {"click": "click", "type": "type into", "select": "choose in", "check": "tick", "press": "press a key on",
            "hover": "point at"}.get(args.get("action"), args.get("action", "use"))
    q = f"🌐 May I {verb} {args.get('element') or 'the page'} on {args.get('site') or 'this site'}?"
    said = args.get("text") if args.get("action") == "type" else args.get("option") or args.get("key")
    if args.get("typed"):
        q += "\n" + "\n".join("• " + t for t in args["typed"])
    return q + (f"\n\n“{said}”" + (" ⏎" if args.get("submit") else "") if said else "")


def routines_text():
    import routines as R
    recs = R.list_all()
    if not recs:
        return 'No routines yet. Add one in the web app or with agx routine add name "every day at 8am" "what to do".'
    lines = []
    for r in recs:
        when = ("off" if not r.get("enabled", True) else
                time.strftime("next %a %H:%M", time.localtime(r["next_run"])) if r.get("next_run") else "on demand")
        lines.append(f"• *{r['name']}* · {R.describe(r['schedule'])} · {when}"
                     + (f" · last {r['last_status']}" if r.get("last_status") else ""))
    return "\n".join(lines) + "\n\n/run <name> runs one now."
