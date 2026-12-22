"""The CTF solver in the terminal: what you paste after /ctf becomes a challenge, a card shows the solvers while they
work, and the flag ends it. ctfagent does the solving; this is only what you type and what you see."""
import os
import re
import sys
import threading
import time

from rich.console import Group
from rich.padding import Padding
from rich.table import Table
from rich.text import Text

import agxui
from agxui import BLUE_HI, DIM, FG, FG2, MUTE

OK, WARN, BAD = "#4ade80", "#fbbf24", "#f87171"

# ------------------------------------------------------------------ what was typed
# "/ctf runs" and the like are commands. Everything else after /ctf is a challenge.
COMMAND = re.compile(r"(?:auto(?:[ \t]+(?:status|https?://\S+)(?:[ \t]+--.*)?)?|runs|unload|engine|setup(?:[ \t]+--check)?|notes(?:[ \t]+get)?|models(?:[ \t]+pull\b.*)?|report[ \t]+\S+|daybreak\b.*"
                     r"|again(?:[ \t]+(?!-)[\w.-]+)?(?:[ \t]+--wrong[ \t]+.+)?)")
_VALUE = r"""("[^"\n]*"|'[^'\n]*'|\S+)"""
_NAMES = r"(cat|format|name|model|solvers|desc|note)"
HEAD = re.compile(rf"(?:--(local)(?=\s|$)|--{_NAMES}(?:\s+|=){_VALUE})")
TAIL = re.compile(rf"(?:^|(?<=\s))(?:--(local)|--{_NAMES}(?:\s+|=){_VALUE})\s*$")
_START = r"(?:file://)?(?:~|\.{1,2})?/"
PATH = re.compile(rf"""(?<![^\s"'(])(?:"({_START}[^"\n]+)"|'({_START}[^'\n]+)'|({_START}(?:\\.|[^\s"'\\,;)])+))""")
ADDRESS = re.compile(r"(?:https?://\S+|[\w.-]+:\d{2,5})")


def _real(path):
    """The file a dropped or typed path means, or None."""
    p = re.sub(r"^file://", "", path)
    for p in (p, re.sub(r"\\(.)", r"\1", p), p.rstrip(".")):
        p = os.path.abspath(os.path.expanduser(p))
        if os.path.isfile(p):
            return p
    return None


def _yours_to_send(path):
    """True for a file that a sentence may attach just by naming it. "The key is in ~/.ssh/id_rsa" or "read /etc/passwd"
    is about the challenge's computer, so hidden and system files are never picked up from a description."""
    p = os.path.realpath(path)
    roots = [os.path.realpath(os.path.expanduser("~")), os.path.realpath(os.getcwd()), "/tmp", "/mnt", "/media", "/run/media"]
    if os.name == "nt":
        roots = roots[:2]
    root = next((r for r in roots if p.startswith(r.rstrip(os.sep) + os.sep)), None)
    return bool(root) and not any(part.startswith(".") for part in p[len(root):].split(os.sep) if part)


def read(text):
    """(options, files, description) from what was typed or pasted after /ctf. A pasted challenge is full of apostrophes
    and line breaks, so it is not read as a shell line: only options at its two ends and the paths of files come out,
    and the rest is the description, word for word."""
    opts, files, text = {}, [], text.strip()
    while True:
        m = HEAD.match(text) or TAIL.search(text)
        if not m:
            break
        if m.group(1):
            opts["local"] = True
        else:
            opts.setdefault(m.group(2), m.group(3)[1:-1] if m.group(3)[0] in "\"'" and len(m.group(3)) > 1 else m.group(3))
        text = (text[:m.start()] + text[m.end():]).strip()
    words = text.split()
    if words and len(words) <= 12 and all(_real(w) or ADDRESS.fullmatch(w) for w in words):     # only files and an address
        return opts, [_real(w) for w in words if not ADDRESS.fullmatch(w)], " ".join(w for w in words if ADDRESS.fullmatch(w))

    def take(m):
        p = _real(m.group(1) or m.group(2) or m.group(3))
        if not p or not (_yours_to_send(p) or m.group(0) == text):
            return m.group(0)
        if p not in files:
            files.append(p)
        return ""
    text = PATH.sub(take, text)
    return opts, files, re.sub(r"[ \t]{2,}", " ", text).strip()


def guide(con):
    """`/ctf` alone: how it is used."""
    say = lambda t: con.print(Padding(Text.from_markup(t), (0, 2, 0, 2)))
    con.print()
    say("Paste the challenge after [acc]/ctf[/acc] and press enter: the description, its link or host:port, and the paths of its files.")
    con.print()
    say("[fg]/ctf Cookie shop. Can you get the admin's cookie? http://host:1337[/fg]")
    say("[fg]/ctf Baby RSA, crypto. ~/Downloads/baby_rsa.zip[/fg]")
    con.print()
    rows = Table.grid(padding=(0, 2))
    rows.add_column(style="fg2", no_wrap=True), rows.add_column(style="mute")
    for k, v in (("esc", "stops it; without that it works until it has the flag"), ("/ctf again", "goes on with the last one"),
                 ('/ctf again --wrong "flag{...}"', "when the platform refuses a flag"), ("/ctf runs", "lists what you have tried"),
                 ("agx ctf auto <address>", "the autopilot: works through a whole CTFd event"),
                 ("--local", "uses only models on this computer; without it the text and files go to your cloud models")):
        rows.add_row(Text(k), v)
    con.print(Padding(rows, (0, 2, 1, 2)))


# ------------------------------------------------------------------ what you see
STATE = re.compile(r"  \[((?:exit (-?\d+)|killed after \d+s|exited with \S+|running)(?:, ([\d.]+)s)?)\]$", re.S)


class Board:
    """What the solvers are doing, from the lines ctfagent logs. card() draws it."""
    KEEP = 400

    def __init__(self, run):
        self.run, self.t0, self.t1, self.rev = run, time.time(), None, 0
        self.rows, self.now, self.models = [], {}, {}      # rows: (lane, mark, colour, text, note, style)
        self.lock, self.out = threading.Lock(), None
        self.said = lambda row: None                       # told about each new row

    # -- what happened
    def event(self, line):
        line, row = str(line), None
        m = re.match(r"([A-D]|quick) (?:([·:*]) )?(.*)$", line, re.S)
        lane, kind, text = m.groups() if m else ("", None, line)
        if lane == "quick":                                # the program that tries the standard attacks, beside the models
            lane = "Q"
        if kind == ":":
            row = (lane, " ", FG2, text, "", FG2)
            self.now[lane] = text
        elif kind == "*":
            row = (lane, "★", BLUE_HI, text, "", FG)
        elif kind == "·":
            st = STATE.search(text)
            if text.startswith("model "):
                self.models[lane] = text[6:].rsplit(" (", 1)[0].split("/")[-1]
                self.now[lane] = "reading the challenge" if not self.rows else "taking over"
            elif st:
                cmd, took = " ".join(text[:st.start()].split()), agxui.secs(st.group(3)) if st.group(3) else ""
                code = st.group(2)
                good = code == "0" or st.group(1).startswith("running")
                note = " · ".join(b for b in ("" if code == "0" else st.group(1).split(",")[0], took) if b)
                row = (lane, "✓" if good else "!", OK if good else WARN, cmd, note, MUTE)
                self.now[lane] = "reading what came back"
            elif " resting " in text:
                self.now[lane] = "its model is busy, taking another"
            elif text.startswith("every model is busy"):
                self.now[lane] = "every model is busy, waiting"
            else:
                row = (lane, "·", DIM, text, "", MUTE)
                self.now[lane] = text
        elif lane and text.startswith("flag refused: "):
            row = (lane, "!", WARN, "not the flag: " + text[14:], "", WARN)
        elif lane and text.startswith("possible flag, not proven: "):
            row = (lane, "?", WARN, "maybe the flag: " + text[27:], "", WARN)
        elif lane and text.startswith("flag confirmed: "):
            pass                                           # the end of the card says it
        elif not text.startswith("working on it with"):
            row = ("", "·", DIM, text, "", MUTE)
        with self.lock:
            if row:
                self.rows = (self.rows + [row])[-self.KEEP:]
            self.rev += 1
        if row:
            self.said(row)

    def end(self, out):
        with self.lock:
            self.out, self.t1, self.rev = out or {}, time.time(), self.rev + 1

    # -- how it looks
    def version(self):
        """Changes whenever card() would draw something else: on every event, and each second while it works."""
        return self.rev, None if self.t1 else int(time.time() - self.t0)

    def clock(self):
        s = int((self.t1 or time.time()) - self.t0)
        return f"{s // 3600}:{s // 60 % 60:02}:{s % 60:02}" if s >= 3600 else f"{s // 60}:{s % 60:02}"

    @staticmethod
    def colour(lane):
        return {"A": agxui.EDGE[0], "B": agxui.EDGE[1], "C": BLUE_HI, "D": "#c084fc", "Q": OK}.get(lane, DIM)

    def steps(self):
        n = self.run.bb.steps
        return f"{n} command{'s' if n != 1 else ''}"

    def _log(self, rows, full):
        g = Table.grid(padding=(0, 1), expand=True)
        g.add_column(width=1), g.add_column(width=1), g.add_column(ratio=1), g.add_column(justify="right", no_wrap=True)
        for lane, mark, col, text, note, style in rows:
            body = Text(" ".join(text.split()) if not full else text.strip(), style=style,
                        no_wrap=not full, overflow="fold" if full else "ellipsis")
            g.add_row(Text(lane, style=f"bold {self.colour(lane)}"), Text(mark, style=col), body, Text(note, style=DIM))
        return g

    def card(self, width, full=False, hint=""):
        with self.lock:
            rows, out = list(self.rows), self.out
        bb = self.run.bb
        name = " ".join((bb.name or bb.challenge_id).split())
        title = Text.assemble(("⚑ ", f"bold {OK if out and out.get('flag') else BLUE_HI}"), (name, FG))
        if out is None:
            body = []
            lanes = Table.grid(padding=(0, 1), expand=True)
            lanes.add_column(width=1), lanes.add_column(no_wrap=True, max_width=30, overflow="ellipsis"), lanes.add_column(ratio=1)
            for lane in sorted(self.models):
                lanes.add_row(Text(lane, style=f"bold {self.colour(lane)}"), Text(self.models[lane], style=MUTE),
                              Text(" ".join(self.now.get(lane, "").split()), style=FG2, no_wrap=True, overflow="ellipsis"))
            if self.models:
                body.append(lanes)
            shown = rows if full else rows[-9:]
            if shown:
                body += [Text("")] * bool(body) + [self._log(shown, full)]
            if not body:
                body = [Text("taking a first look at it", style=FG2)]
            return agxui.Frame(Group(*body), title, Text(f"{bb.category} · {self.steps()} · {self.clock()}", style=DIM), width=width, lit=1.0)
        flag = out.get("flag") or ""
        body = []
        if flag:
            body.append(Text(flag, style=f"bold {OK}", overflow="fold"))
            if bb.how:
                body.append(Text(" ".join(bb.how.split()), style=FG2))
        else:
            body.append(Text("Stopped before a flag was found." if self.run._stop_ev.is_set() else "No flag yet.", style=FG2))
            if bb.possible:
                body.append(Text("Possible, but not proven: " + ", ".join(bb.possible), style=WARN))
        if full and rows:
            body += [Text(""), self._log(rows, True)]
        foot = "solved" if flag else "not solved"
        if rows and not full and hint:
            body.append(Text(hint, style=DIM))
        took = "in a moment" if self.t1 - self.t0 < 3 and flag else self.clock()
        note = " · ".join(b for b in (foot, self.steps() if bb.steps else "", took) if b)
        return agxui.Frame(Group(*body), title, Text(note, style=OK if flag else WARN),
                           width=width, lit=1.0 if flag else 0.35)


def work(agx, run, opts, s=None, asked=""):
    """Solve it and show it. esc (or Ctrl+C) stops it; the run stays, so `again` can go on."""
    import ctfagent
    ui, con, out = agx.TUI, agx.con, {}
    board = Board(run)
    if ui is not None:
        ui.stop_ev.clear()
        ui.add_live(board)
        ui.status = agxui.Shimmer(verbs=["Solving", "Probing", "Testing an idea", "Decoding", "Reasoning"], hint="esc to stop",
                                  detail=lambda: "no step limit")
    else:
        con.print(f"\n  [acc]⚑[/acc] {_esc(run.bb.name or run.id)}  [dim]{run.bb.category} · Ctrl+C stops it[/dim]\n")

        def said(row):
            lane, mark, col, text, note, style = row
            t = Text.assemble("  ", (lane or " ", f"bold {board.colour(lane)}"), " ", (mark, col), " ",
                              (" ".join(text.split())[:300], style), (f"  {note}" if note else "", DIM))
            con.print(t, soft_wrap=False)
        board.said = said
    job = threading.Thread(target=lambda: _solve(ctfagent, run, board, opts, out), daemon=True)
    job.start()
    try:
        while job.is_alive():
            job.join(0.2)
            if ui is not None and ui.stop_ev.is_set() and not run._stop_ev.is_set():
                run.stop()
    except KeyboardInterrupt:
        run.stop()
        job.join(20)
    if out.get("error"):
        board.event(out["error"])
    board.end(out)
    if ui is None:
        con.print()
        con.print(board.card(agxui.cols() - 1))
    flag = out.get("flag") or ""
    report = os.path.join(run.dir, "report.md").replace(os.path.expanduser("~"), "~", 1)
    if flag:
        con.print("  " + ("[fg2]/copy[/fg2] [dim]copies the flag ·[/dim] " if ui else "") + "[dim]refused by the platform?[/dim] "
                  f"[fg2]{'/' if ui else 'agx '}ctf again --wrong \"{_esc(flag)}\"[/fg2]")
    else:
        con.print(f"  [dim]go on with it:[/dim] [fg2]{'/' if ui else 'agx '}ctf again {run.id}[/fg2]")
    con.print(Padding(Text("how it went: " + report, style="dim"), (0, 0, 0, 2)))
    if s is not None:                                      # part of the chat: /copy takes the flag, and you can ask about it
        said_ = f"The flag is `{flag}`." + (f"\n\n{run.bb.how}" if run.bb.how else "") if flag else "No flag yet." + (
            f" Possible, not proven: {', '.join(run.bb.possible)}." if run.bb.possible else "")
        s["log"] += [{"role": "user", "content": asked or run.description or run.bb.name, "kind": "text", "at": time.strftime("%H:%M")},
                     {"role": "assistant", "content": said_ + f"\n\nReport: {report}", "kind": "text", "model": "", "copy": flag,
                      "at": time.strftime("%H:%M")}]
        agx.save_chat(s)
    if board.t1 - board.t0 > 45:
        _tell("Flag found" if flag else "No flag yet", f"{run.bb.name}\n{flag}" if flag else run.bb.name)
    return out


STORY = """The lighthouse keeper wrote down every ship that passed in the night. Most of them never knew that he was there, and
that suited him well. On the last page of the book there was a single line that did not look like the others. He had
written it slowly, in better ink, and then locked the book in the drawer under the lamp. It said: """


def demo(agx):
    """`agx demo`: makes a challenge with a new flag and key, and solves it. No key, no model and no internet are used."""
    import secrets
    import shutil
    import tempfile

    import ctfagent
    import ctfengine
    con, tmp = agx.con, tempfile.mkdtemp(prefix="agx-demo-")
    flag, key = f"flag{{{secrets.token_hex(2)}_no_model_needed}}", secrets.token_bytes(secrets.choice((5, 6, 7, 8, 9)))
    text = (STORY + flag).encode()
    path = os.path.join(tmp, "locked.txt")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(bytes(b ^ key[i % len(key)] for i, b in enumerate(text)).hex())
    con.print("\n  [acc]⚑[/acc] A challenge, made just now: a text was scrambled with a secret key of unknown length.")
    con.print(f"    [dim]{open(path, encoding='utf-8').read()[:72]}…[/dim]")
    con.print("    [mute]AGX gets only the scrambled text. It uses no model for this and no internet.[/mute]\n")
    t0, said = time.time(), []

    def say(t):
        said.append(str(t))
        con.print(f"    [dim]{_esc(' '.join(str(t).split())[:150])}[/dim]")
    try:
        run = ctfengine.CTFRun("demo", category="crypto", name="agx demo", description="A text was encrypted. Find the flag in it.",
                               files=[path], flag_regex="", run_dir=os.path.join(tmp, "run"))
        run.ingest()
        solve = ctfagent.Solve(run, local=True, lanes=1, verbose=say)
        solve.quick()
        good = solve.flag == flag
    except Exception as e:
        con.print(f"  [bad]the demo could not run: {_esc(e)}[/bad]")
        good = False
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if good:
        con.print(f"\n  [ok]⚑ {solve.flag}[/ok]  [dim]in {time.time() - t0:.1f} seconds[/dim]")
        con.print("\n  [mute]Next: a free key ([/mute][fg]agx key nvidia[/fg][mute]) for challenges that need thinking, then[/mute] "
                  "[fg]agx ctf \"the challenge text\" file[/fg]\n")
        return 0
    if any("bwrap: " in t for t in said) and any(map(os.path.exists, ("/.dockerenv", "/run/.containerenv"))):
        con.print("  [warn]This container may not start the solver's sandbox. Start it with[/warn]\n"
                  "    podman run --security-opt seccomp=unconfined --security-opt unmask=ALL ...\n"
                  "    docker run --security-opt seccomp=unconfined --security-opt systempaths=unconfined ...", highlight=False)
    elif not shutil.which("bwrap"):
        con.print("  [warn]it needs bubblewrap for its sandbox: install the package named bubblewrap[/warn]")
    else:
        con.print("  [warn]no flag this time. `agx diagnose` shows what is missing.[/warn]")
    return 1


AUTO = """agx ctf auto <address of a CTFd event> [--submit | --no-submit] [--until 07:00 | 3h] [--minutes N] [--only names] [--skip names] [--local]
agx ctf auto status          how the events went"""


def auto(agx, words, remote=False):
    """`agx ctf auto`: the autopilot (ctfevent). Everything it needs to know is asked before it starts, nothing later."""
    import getpass

    import ctfevent
    con, val, flags, pos, i = agx.con, {}, set(), [], 0
    while i < len(words):
        w = words[i]
        if w in ("--until", "--minutes", "--only", "--skip", "--model", "--solvers") and i + 1 < len(words):
            val[w[2:]], i = words[i + 1], i + 2
        elif w in ("--submit", "--no-submit", "--local"):
            flags.add(w)
            i += 1
        elif w.startswith("--"):
            agx.die(f"unknown option: {w}\n{AUTO}")
        else:
            pos.append(w)
            i += 1
    if not pos:
        agx.die(AUTO)
    if pos == ["status"]:
        for e in ctfevent.events():
            con.print(f"\n  [acc]{_esc(e['host'])}[/acc]")
            g = Table.grid(padding=(0, 2))
            for c in sorted(e["challenges"].values(), key=lambda c: (c["status"] != "solved", c["category"], c["value"])):
                style = {"solved": "ok", "found": "warn"}.get(c["status"], "dim")
                note = {"solved": "solved", "found": "hand this in: " + c.get("flag", ""), "yours": "left to you after wrong flags"}.get(
                    c["status"], f"{c['rounds']} round{'s' if c['rounds'] != 1 else ''}, no flag" if c["rounds"] else "not tried")
                g.add_row(Text("  " + c["name"], style="fg"), Text(f"{c['category']} · {c['value']}", style="dim"), Text(note, style=style))
            con.print(g)
        return
    if remote:
        agx.die("agx ctf auto works in this computer's sandbox: run it on this computer")
    talks = agx.TUI is None and sys.stdin.isatty()
    try:
        end = ctfevent.until(val["until"]) if "until" in val else 0
        host = ctfevent.CTFd(pos[0], "").host
        token = os.environ.get("CTFD_TOKEN", "").strip() or ctfevent.token(host)
        if not token and talks:
            con.print(f"\n  [mute]An access token lets AGX read the challenges: on {_esc(host)} open Settings, Access Tokens, Generate.[/mute]")
            token = getpass.getpass("  token (hidden): ").strip()
        if not token:
            agx.die("no access token: set CTFD_TOKEN, or start this in a shell once and paste it there")
        site = ctfevent.CTFd(pos[0], token)
        n = len(site.challenges())                         # says at once when the address or the token is wrong
        ctfevent.token(host, token)
        known = ctfevent.load(host)
        send = "--submit" in flags or ("--no-submit" not in flags and bool(known.get("submit")))
        if talks and not known and not flags & {"--submit", "--no-submit"}:
            con.print("\n  [mute]May it hand in flags by itself? Only flags it has proof of, and it stops after "
                      f"{ctfevent.TRIES} wrong ones for a challenge.\n  Some events forbid automated solving: check the rules first.[/mute]")
            send = input("  hand in flags [y/N]: ").strip().lower() in ("y", "yes")
        names = lambda k: [w.strip() for w in val.get(k, "").split(",") if w.strip()]
        pilot = ctfevent.Autopilot(site, submit=send, only=names("only"), skip=names("skip"), local="--local" in flags, model=val.get("model", ""),
                                   minutes=int(val.get("minutes", 0)), lanes=int(val.get("solvers", 0)), say=lambda t: con.print(f"  [acc]⚑[/acc] {_esc(t)}"))
    except ValueError:
        agx.die("--minutes and --solvers take a number")
    except (ctfevent.EventError, EOFError, KeyboardInterrupt) as e:
        agx.die(str(e) or "stopped")

    def start(run, opts):
        out = work(agx, run, opts)
        if not out.get("flag") and run._stop_ev.is_set() and not pilot.late:
            pilot.over.set()                               # you pressed esc or Ctrl+C, not the clock
        return out
    pilot.start = start
    con.print(f"\n  [acc]⚑ autopilot[/acc] {_esc(host)} [dim]· {n} challenges · {'hands in flags' if send else 'shows flags, does not hand them in'}"
              f"{' · until ' + time.strftime('%H:%M', time.localtime(end)) if end else ''} · Ctrl+C stops it, the same command goes on[/dim]")
    try:
        pilot.go(end)
    except KeyboardInterrupt:
        pilot.stop()
    except ctfevent.EventError as e:
        con.print(f"  [warn]{_esc(e)}[/warn]")
    pilot.save()
    con.print(f"\n  [acc]⚑[/acc] {_esc(pilot.summary())}  [dim]agx ctf auto status[/dim]")


def _solve(ctfagent, run, board, opts, out):
    try:
        out.update(ctfagent.solve(run, verbose=board.event, **opts))
    except Exception as e:                                 # said on the card, not lost in a thread
        out["error"] = f"stopped by an error: {type(e).__name__}: {e}"


def _tell(title, body):
    """A desktop notification: a solve takes minutes, and you will be in another window."""
    try:
        from agx_env.platforms import desktop
        desktop.send_notification("AGX · " + title, body)
    except Exception:
        pass


def _esc(text):
    from rich.markup import escape
    return escape(str(text))
