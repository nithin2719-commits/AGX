#!/usr/bin/env python3
"""The pictures of the web app in the README and the guides, taken again in one go.

    python scripts/shots.py [NAME ...] [--out DIR] [--pictures DIR] [--desktop]

NAME is home, chat, ctf, computer, images, keys, voice, phone or opening; without one, all of them. Everything on them is
made up (a laptop called N4G1, its chats, its readings): a dashboard of its own with a throwaway home folder, whose
answers about this computer, the weather and the crew are replaced before the page sees them. The wallpaper is painted
here, or it is yours with --desktop: then the pictures have the look AGX has on this desktop, its colours too. Two things are real: the chat was had with this app, and the flag is found while the picture is taken.

It needs what the browser tests need (Playwright and Chromium) and Pillow. `images` shows the pictures in --pictures:
a folder with NAME.jpg or .png and NAME.json (what AGX keeps next to a picture it drew)."""
import argparse
import base64
import io
import json
import os
import shutil
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tests"), os.path.join(ROOT, "src")]

NOW = time.mktime((2026, 12, 23, 20, 22, 26, 0, 0, -1))      # the evening of the chat below, whenever the pictures are taken
CLOCK = """const off = %d - Date.now(), D = Date;
window.Date = class extends D { constructor(...a) { if (a.length) super(...a); else super(D.now() + off); } static now() { return D.now() + off; } };""" % (NOW * 1000)
# the terminal's blue, as chosen under Models & keys
BLUE = """localStorage.setItem('agx.look', JSON.stringify({bg: 'glass', accent: 'term', v: 3,
  vars: {'--acc': '#4f8cff', '--acc-2': '#3d74e6', '--acc-3': '#8ab6ff', '--acc-ink': '#000', '--tint': '#0a1430'}}))"""
GB = 10 ** 9
COMPUTER = {"ok": True, "host": "N4G1", "os": "Arch Linux", "desktop": "Hyprland", "uptime": 273900, "load": ["1.20", "1.04", "0.91"],
            "cpu": 15, "cores": 16, "mem": {"used": int(9.6 * GB), "total": int(33.4 * GB)},
            "disk": {"used": 412 * GB, "total": 1000 * GB, "free": 588 * GB}, "battery": {"pct": 82, "status": "Discharging", "watts": 9.1, "minutes": 312},
            "temp": 47, "volume": {"pct": 42, "muted": False}, "brightness": 64, "media": None, "wifi": {"ssid": "home", "signal": 78},
            "procs": [{"name": n, "cpu": c, "mem": m} for n, c, m in (("firefox", 6, 4.1), ("python", 3, 1.2), ("kitty", 1, 0.4), ("pipewire", 1, 0.1))],
            "shot": None}
WEATHER = {"ok": True, "temp": 19, "feels": 18, "code": 113, "desc": "Clear", "place": "Lisbon", "high": 21, "low": 13, "humidity": 62, "wind": 11,
           "sunrise": "07:51 AM", "sunset": "05:19 PM"}
SPACE = {"ok": True, "busy": False, "at": int(NOW), "disk": COMPUTER["disk"],
         "items": [{"key": "journal", "label": "System logs", "tool": "journald", "path": "/var/log/journal", "bytes": 881 * 10 ** 6, "saves": 681 * 10 ** 6,
                    "cmd": "sudo journalctl --vacuum-size=200M"},
                   {"key": "pip", "label": "Python downloads", "tool": "pip", "path": "~/.cache/pip", "bytes": 512 * 10 ** 6},
                   {"key": "npm", "label": "Node downloads", "tool": "npm", "path": "~/.npm", "bytes": 334 * 10 ** 6}],
         "big": [{"name": "Videos", "bytes": 96 * GB}, {"name": "Projects", "bytes": 41 * GB}, {"name": "Downloads", "bytes": 18 * GB}]}
REPO = {"active": True, "agents": {}, "commits": [], "progress": [], "tasks": {"done": 0, "todo": 0, "doing": 0}, "next_task": "", "plan": "", "talks": [], "logs": [],
        "work": {"claude": 0, "agy": 0, "failed": 0, "total": 0},
        "gh": {"connected": False, "url": "", "branch": "main", "remote_name": "", "web": "", "ahead": 0, "behind": 0, "upstream": "", "dirty": 0}}
CHATS = (("web1", "TLS in three steps", "web", 12 * 60), ("cli1", "Fix the login redirect", "cli", 2 * 3600), ("tg1", "Plan a week of dinners", "telegram", 9 * 3600),
         ("web2", "Convert the report to PDF", "web", 26 * 3600), ("web3", "Postgres or SQLite for one user", "web", 50 * 3600))
# a real one, had with this app on 23 December 2026 (the moon was full on the 24th)
MOON = [
    {"role": "user", "kind": "text", "content": "write moon.py: tonight's moon phase from the date alone, no libraries. then run it and tell me what it says"},
    {"role": "assistant", "kind": "text", "model": "nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b",
     "tools": [{"name": "run_code", "label": "ran python · exit 0 · 0.04 s"},
               {"name": "run_command", "label": "ran `pwd && ls -la` · exit 0 · 0.01 s"},
               {"name": "run_command", "label": "ran `cat > moon.py << 'EOF'` · exit 0 · 0.1 s"}],
     "content": "I'll write `moon.py` using Conway's algorithm (pure integer/float arithmetic — no external libraries, just the date), then run it for tonight (2026-12-23).\n"
                "Done. `moon.py` is written and runs with no external libraries — just `datetime` and Conway's moon-phase algorithm (Julian day conversion + days since the reference new moon of 6 Jan 2000, mapped to one of eight phases).\n"
                "\n"
                "**What it says:**\n"
                "\n"
                "```\n"
                "Date: 2026-12-23\n"
                "Moon phase: Full Moon\n"
                "Lunar age: 14.31 days\n"
                "```\n"
                "\n"
                "Tonight (23 December 2026) the moon is a **Full Moon**, about 14.3 days into its cycle."}]


def wallpaper(path):
    """Soft red and blue light on black: a wallpaper that is nobody's."""
    from PIL import Image, ImageDraw, ImageFilter
    im = Image.new("RGB", (960, 540), (6, 8, 14))
    d = ImageDraw.Draw(im)
    for box, colour in (((560, -160, 1120, 260), (150, 24, 58)), ((-180, 40, 260, 420), (18, 62, 128)), ((620, 330, 1060, 720), (112, 20, 60)),
                        ((180, 400, 560, 660), (14, 40, 96)), ((330, -140, 600, 90), (24, 74, 140))):
        d.ellipse(box, fill=colour)
    im = im.filter(ImageFilter.GaussianBlur(70)).resize((1920, 1080), Image.LANCZOS)
    im.save(path, "PNG")


def note():
    """A small challenge: a sentence with its flag, XORed with a short key again and again."""
    text = b"Guard's note, night shift. The gate code is flag{repeat_after_me}. Do not write it down anywhere, and do not tell the new one."
    key = b"\x5a\xc3\x19\x7e"
    return bytes(b ^ key[i % len(key)] for i, b in enumerate(text)).hex().encode()


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("names", nargs="*", metavar="NAME")
    p.add_argument("--out", default=os.path.join(ROOT, "docs", "assets", "shots"))
    p.add_argument("--pictures", default="")
    p.add_argument("--desktop", action="store_true", help="this desktop's own wallpaper and colours")
    a = p.parse_args()
    import webharness as H
    from PIL import Image
    if H.NO_BROWSER:
        sys.exit("this needs Playwright and Chromium, as the browser tests do")
    want = a.names or ["home", "chat", "ctf", "computer", "images", "keys", "voice", "phone", "opening"]

    class Shots(H.DashboardCase):
        DASHBOARD_ENV = {"AGX_NAME": "N4G1", "NVIDIA_API_KEY": "made-up", "GROQ_API_KEY": "made-up", "OLLAMA_HOST": "127.0.0.1:9"}      # offline: nothing is ever sent

        @classmethod
        def prepare(cls, state):
            hyde = os.path.join(cls.tmp, "home", ".cache", "hyde")
            os.makedirs(hyde)
            if a.desktop:                                                # what AGX itself would show behind its glass
                import workspace
                shutil.copy(workspace.wallpaper_path(), os.path.join(hyde, "wall.set"))
                if os.path.exists(os.path.join(workspace.HYDE_CACHE, "wall.dcol")):
                    shutil.copy(os.path.join(workspace.HYDE_CACHE, "wall.dcol"), hyde)
            else:
                wallpaper(os.path.join(hyde, "wall.set"))
            os.makedirs(state + "/chats")
            for cid, title, source, ago in CHATS:
                log = [{"role": "user", "content": title}, {"role": "assistant", "content": "Done."}]
                with open(f"{state}/chats/{cid}.json", "w", encoding="utf-8") as f:
                    json.dump({"id": cid, "title": title, "source": source, "at": int((NOW - ago) * 1000), "log": log}, f)
            if "chat" in want:
                with open(f"{state}/chats/moon.json", "w", encoding="utf-8") as f:
                    json.dump({"id": "moon", "title": "Tonight's moon phase in Python", "source": "web", "at": int(NOW * 1000) - 60000, "log": MOON}, f)
            if a.pictures:
                os.makedirs(state + "/images")
                names = sorted(f for f in os.listdir(a.pictures) if f.endswith(".json"))
                for i, n in enumerate(names):
                    with open(os.path.join(a.pictures, n), encoding="utf-8") as f:
                        meta = json.load(f)
                    pic = next(x for x in os.listdir(a.pictures) if x.startswith(n[:-5] + ".") and not x.endswith(".json"))
                    stem = os.path.splitext(meta["file"])[0]
                    shutil.copy(os.path.join(a.pictures, pic), f"{state}/images/{meta['file']}")
                    with open(f"{state}/images/{stem}.json", "w", encoding="utf-8") as f:
                        json.dump(meta, f)

        fresh_install = []                                               # contexts that show AGX before any key was added

        def made_up(self, ctx):
            """The page's questions about this computer get the made-up answers; everything else goes to the dashboard."""
            def action(route):
                try:
                    body = json.loads(route.request.post_data or "{}")
                except ValueError:
                    body = {}
                answer = {"ws_computer": dict(COMPUTER, procs=[]) if body.get("lite") else COMPUTER, "ws_weather": WEATHER, "ws_space": SPACE}.get(body.get("action"))
                if body.get("action") == "ws_phone":                     # whose disk and whose phone these are is nobody's business either
                    answer = dict(route.fetch().json(), disk={"free": COMPUTER["disk"]["free"], "pct": 41})
                    answer["whatsapp"] = dict(answer.get("whatsapp") or {}, deps=True, linked=True, state="online")
                if body.get("action") == "ws_state":                     # offline nothing can answer; the header shows the model of the chat
                    answer = route.fetch().json()
                    prov, _, model = MOON[1]["model"].partition("/")
                    answer.setdefault("tiers", {})["big"] = dict(answer.get("tiers", {}).get("big") or {}, provider=prov, model=model)
                    if ctx in self.fresh_install:
                        for row in answer.get("providers") or []:
                            row["has_key"] = False
                route.fulfill(json=answer) if answer else route.continue_()

            def crew(route):
                d = route.fetch().json()
                d.update(who="N4G1", projects=[dict(REPO, name=n, path="/home/n4g1/" + n) for n in ("atlas-notes", "mailflow")])
                route.fulfill(json=d)
            ctx.route("**/action", action)
            ctx.route("**/api", crew)

        def fresh(self, w=1440, h=810, scale=1.25, still=True):
            ctx = self.browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=scale, reduced_motion="reduce" if still else "no-preference")
            self.addCleanup(ctx.close)
            self.made_up(ctx)
            pg = ctx.new_page()
            pg.add_init_script(CLOCK)
            if not a.desktop:
                pg.add_init_script(BLUE)
            pg.on("pageerror", lambda e: self.fail(f"error on the page: {e}"))
            return pg

        def ready(self, pg, path=""):
            self.opened(pg, path)
            pg.wait_for_timeout(1400)

        def save(self, pg, name, quality=86):
            im = Image.open(io.BytesIO(pg.screenshot())).convert("RGB")
            f = os.path.join(a.out, name + ".webp")
            im.save(f, quality=quality, method=6)
            print(f"{f}  {im.size[0]}x{im.size[1]}  {os.path.getsize(f) // 1024} KB")

        def runTest(self):
            os.makedirs(a.out, exist_ok=True)
            for name in want:
                getattr(self, "take_" + name)()

        def take_home(self):
            pg = self.fresh()
            self.ready(pg)
            pg.wait_for_selector("#gauges:not([hidden]) .st")
            self.save(pg, "home")

        def take_phone(self):
            pg = self.fresh(390, 844, 2)
            self.ready(pg)
            pg.wait_for_selector("#gauges:not([hidden]) .st")
            self.save(pg, "phone")

        def take_chat(self):
            pg = self.fresh()
            self.ready(pg, "#/c/moon")
            pg.wait_for_selector("#wslog .wmsg.ai")
            pg.wait_for_timeout(500)
            self.save(pg, "chat")

        def take_computer(self):
            pg = self.fresh()
            self.ready(pg, "#/computer")
            pg.wait_for_selector("#spbody .sp-list")
            self.save(pg, "computer")

        def take_images(self):
            if not a.pictures:
                return print("images: left out, no --pictures given")
            n = sum(f.endswith(".json") for f in os.listdir(a.pictures))
            pg = self.fresh(h=810 if n > 4 else 470)
            self.ready(pg, "#/images")
            pg.wait_for_function("n => { const i = [...document.querySelectorAll('#view-images img')]; return i.length >= n && i.every(x => x.complete && x.naturalWidth); }", arg=n)
            self.save(pg, "images")

        def take_keys(self):
            """Where a key goes, as on the first day: no key yet, the first provider open."""
            pg = self.fresh()
            self.fresh_install.append(pg.context)
            self.ready(pg)
            pg.evaluate("DO.openKeys()")
            pg.wait_for_selector("details.prov[open] input[type=password]")
            pg.evaluate("document.querySelector('#keyspanel').scrollTop -= 14")      # the heading whole
            pg.wait_for_timeout(900)
            self.save(pg, "keys")

        def take_ctf(self):
            pg = self.fresh()
            self.ready(pg, "#/ctf")
            pg.fill("#ctfnote", "The guard's note. He can't keep a secret, so it's repeated.")
            pg.set_input_files("#ctffiles", {"name": "note.enc", "mimeType": "application/octet-stream", "buffer": note()})
            pg.click("#ctfgo")
            pg.wait_for_selector("#ctfflag code:text-is('flag{repeat_after_me}')", timeout=60000)
            pg.evaluate("document.querySelector('#ctfsetup').hidden = true")      # as on a computer where `agx ctf setup` was run
            pg.evaluate("document.querySelector('#h-ctfpast').closest('section').hidden = true")      # says when it really was
            pg.mouse.move(5, 5)
            pg.wait_for_function("() => getComputedStyle(document.querySelector('#toast')).display === 'none'", timeout=15000)
            pg.wait_for_timeout(600)
            self.save(pg, "ctf")

        def take_voice(self):
            pg = self.fresh(still=False)
            self.ready(pg)
            pg.evaluate("""() => { VOICE.live = true; VOICE.muted = VOICE.paused = false;
                _lvUI('LISTENING', 'AGX Voice', 'Listening…'); if (!document.querySelector('#livevoice').classList.contains('stage')) DO.liveStage(); }""")
            pg.wait_for_timeout(900)
            pg.evaluate("""() => { _lvUI('SPEAKING', 'AGX Voice', 'About 8 minutes and 20 seconds. So you see the sun as it was, not as it is.', 'how old is the sunlight I see');
                const bands = new Float32Array(72).map((_, i) => .75 * Math.exp(-i / 26) * (.55 + .45 * Math.sin(i * 1.7)));
                window.__v = setInterval(() => VSPHERE.level && VSPHERE.level(.5, bands), 40); }""")
            pg.wait_for_timeout(1800)
            self.save(pg, "voice")

        def take_opening(self):
            """The opening as a moving picture: the browser's own frames, each shown as long as it was on the screen."""
            pg = self.fresh(1200, 675, 1, still=False)
            cdp, frames = pg.context.new_cdp_session(pg), []

            def frame(e):
                frames.append((e["metadata"]["timestamp"], base64.b64decode(e["data"])))
                cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})
            cdp.on("Page.screencastFrame", frame)
            cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 92, "everyNthFrame": 1})
            self.opened(pg)
            pg.wait_for_timeout(2600)
            cdp.send("Page.stopScreencast")
            frames = [f for f in frames if f[1]]
            keep, last = [], -1.0
            for t, data in frames:                                       # at most 25 a second
                if t - last >= 0.039:
                    keep.append((t, data))
                    last = t
            while len(keep) > 1 and min(Image.open(io.BytesIO(keep[0][1])).convert("L").resize((8, 8)).getdata()) > 200:
                keep.pop(0)                                              # the empty white page before AGX is loaded
            pics = [Image.open(io.BytesIO(d)).convert("RGB") for _, d in keep]
            show = [max(20, round((keep[i + 1][0] - keep[i][0]) * 1000)) for i in range(len(keep) - 1)] + [2500]
            f = os.path.join(a.out, "opening.webp")
            pics[0].save(f, save_all=True, append_images=pics[1:], duration=show, loop=0, quality=68, method=4)
            print(f"{f}  {pics[0].size[0]}x{pics[0].size[1]}  {len(pics)} frames, {sum(show) / 1000:.1f} s, {os.path.getsize(f) // 1024} KB")

    bad = [n for n in want if not hasattr(Shots, "take_" + n)]
    if bad:
        sys.exit("no such picture: " + ", ".join(bad))
    r = H.unittest.TextTestRunner(verbosity=0).run(H.unittest.TestSuite([Shots()]))
    sys.exit(0 if r.wasSuccessful() else 1)


if __name__ == "__main__":
    main()
