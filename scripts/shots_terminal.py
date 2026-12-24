#!/usr/bin/env python3
"""The pictures of the terminal in the README: a real session, recorded in a hidden tmux and drawn cell by cell.

    python scripts/shots_terminal.py [--out DIR] [--wallpaper FILE] [--config config.env] [--state DIR]

It writes terminal.webp (the recording), tui-home.webp and tui-commands.webp. The session is real: AGX starts, a model
writes and runs a program, the CTF solver finds a flag. The chats in the list and the readings at the
top are made up, and the home folder is a throwaway one. Colours and font are those of a kitty window; --wallpaper is what shines through its glass.

--config holds the keys the model is asked with (they are never shown), --state a folder with model lists already
fetched, so the start is as quick as on a computer in daily use. Needs tmux, Pillow and fontTools."""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COLS, ROWS = 110, 36
SIZE, CW, CH, PAD = 18, 11, 24, 14
BG, FG, OPACITY = (0, 0, 0), (230, 230, 234), 0.82
BASE = [tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) for h in
        "1e1e2e ff0000 a6e3a1 f9e2af 89b4fa cba6f7 94e2d5 bac2de 585b70 f38ba8 a6e3a1 f9e2af 89b4fa cba6f7 94e2d5 a6adc8".split()]
CHATS = (("TLS in three steps", "web", 18 * 60), ("Fix the login redirect in mailflow", "cli", 3 * 3600), ("Plan a week of dinners", "telegram", 26 * 3600),
         ("Convert the report to PDF", "web", 30 * 3600), ("Postgres or SQLite for one user", "web", 50 * 3600))
# this computer's battery, processor and song are nobody's business: made-up ones, then AGX as it is
START = f"""import sys; sys.path.insert(0, {os.path.join(ROOT, "src")!r})
import itertools, workspace
cpu = itertools.cycle((9, 14, 22, 17, 12, 26, 15))
workspace._battery = lambda: {{"pct": 82, "status": "Discharging"}}
workspace._cpu_pct = lambda *a: next(cpu)
workspace._media = lambda *a: None
import agx; sys.argv = ["agx"]; agx.main()"""
SGR = re.compile(r"(\x1b\[[0-9;:]*m)")


def plain(s):
    return SGR.sub("", s)


# ------------------------------------------------------------------ recording
def record(tmp, config, state):
    home, st = os.path.join(tmp, "home"), os.path.join(tmp, "state")
    os.makedirs(home + "/primes")
    os.makedirs(st + "/chats")
    for i, (title, source, ago) in enumerate(CHATS):
        log = [{"role": "user", "content": title, "kind": "text"}, {"role": "assistant", "content": "ok", "kind": "text"}]
        with open(f"{st}/chats/chat-{i}.json", "w", encoding="utf-8") as f:
            json.dump({"id": f"chat-{i}", "title": title, "source": source, "at": int((time.time() - ago) * 1000), "log": log}, f)
    for f in os.listdir(state) if state else ():
        if f.startswith("models-") or f == "opencode-models.json":
            shutil.copy(os.path.join(state, f), st)
    note, key = b"The guard's note: the door code is flag{x0r_1bdd16b3} and nobody must know. " * 2, bytes((0x7a, 0xb4, 0xc4, 0xb7))
    with open(home + "/note.enc", "w", encoding="utf-8") as f:
        f.write(bytes(c ^ key[i % 4] for i, c in enumerate(note)).hex())
    sock = f"agxshots{os.getpid()}"

    def tm(*a):
        return subprocess.run(["tmux", "-L", sock, *a], capture_output=True, text=True).stdout
    env = dict(HOME=home, COLORTERM="truecolor", TERM="tmux-256color", AGX_NAME="N4G1", AGX_STATE_DIR=st, AGX_WHATSAPP="0", AGX_TELEGRAM="0", AGX_ROUTINES="0",
               AGX_CONFIG_FILE=config or os.path.join(tmp, "config.env"))
    subprocess.run(["tmux", "-L", sock, "-f", "/dev/null", "new-session", "-d", "-x", str(COLS), "-y", str(ROWS), "-c", home + "/primes",
                    "env", *(f"{k}={v}" for k, v in env.items()), sys.executable, "-c", START], check=True)
    tm("set", "-g", "status", "off")
    frames, t0 = [], time.time()

    def grab(seconds, until=None):
        end = time.time() + seconds
        while time.time() < end:
            a, c = time.time(), tm("capture-pane", "-e", "-p", "-N")
            if not frames or frames[-1][1] != c:
                frames.append((time.time() - t0, c))
            if until and until in plain(c):
                return True
            time.sleep(max(0, 0.07 - (time.time() - a)))
        return False

    def say(text):
        for ch in text:
            tm("send-keys", "-l", ch)
            grab(0.03)
        grab(0.3)
        tm("send-keys", "Enter")
    try:
        grab(6)
        home_frame = frames[-1][1]
        tm("send-keys", "-l", "/")
        time.sleep(1.2)
        menu = tm("capture-pane", "-e", "-p", "-N")
        tm("send-keys", "BSpace")
        time.sleep(0.6)
        say("write primes.py: every prime below 60 on one line. then run it")
        print("answered:", grab(75, " tools"))
        grab(2)
        say("/ctf The guard's note. He can't keep a secret, so it's repeated. ~/note.enc")
        print("solved:", grab(25, "how it went"))
        grab(1)
    finally:
        tm("kill-server")
    return frames, home_frame, menu


# ------------------------------------------------------------------ drawing
def font_files():
    def match(pattern):
        return subprocess.run(["fc-match", "-f", "%{file}", pattern], capture_output=True, text=True).stdout
    names = ("monospace", "JetBrainsMono Nerd Font", "Noto Sans Symbols 2", "Noto Sans Symbols", "DejaVu Sans", "Noto Sans Math")
    for bold in (False, True):
        yield bold, [f for f in dict.fromkeys(match(n + (":bold" if bold else "")) for n in names) if f.endswith((".ttf", ".otf"))]


class Pen:
    """Draws one screen as a terminal does: letters from the font, or the first other font that has them; lines and blocks to the cell's edge."""
    # up, right, down, left: 1 a line, 2 a double one
    ARMS = {"─": "0101", "│": "1010", "┌": "0110", "┐": "0011", "└": "1100", "┘": "1001", "├": "1110", "┤": "1011", "┬": "0111", "┴": "1101", "┼": "1111",
            "╴": "0001", "╶": "0100", "╵": "1000", "╷": "0010", "⎿": "1100", "═": "0202", "║": "2020", "╔": "0220", "╗": "0022", "╚": "2200", "╝": "2002"}
    ROUND = {"╭": (1, 1), "╮": (-1, 1), "╯": (-1, -1), "╰": (1, -1)}
    BLOCKS = {"█": (0, 0, 1, 1), "▀": (0, 0, 1, .5), "▄": (0, .5, 1, 1), "▌": (0, 0, .5, 1), "▐": (.5, 0, 1, 1),
              "▁": (0, .875, 1, 1), "▂": (0, .75, 1, 1), "▃": (0, .625, 1, 1), "▅": (0, .375, 1, 1), "▆": (0, .25, 1, 1), "▇": (0, .125, 1, 1)}

    def __init__(self, wallpaper=None):
        self.fonts = {bold: [(ImageFont.truetype(f, SIZE), set(TTFont(f, fontNumber=0).getBestCmap())) for f in files] for bold, files in font_files()}
        size = (COLS * CW + 2 * PAD, ROWS * CH + 2 * PAD)
        self.paper = Image.new("RGB", size, BG)
        if wallpaper:
            with Image.open(wallpaper) as im:
                im = im.convert("RGB")
                k = max(size[0] / im.width, size[1] / im.height)
                im = im.resize((round(im.width * k) + 1, round(im.height * k) + 1)).filter(ImageFilter.GaussianBlur(14)).crop((0, 0, *size))
            self.paper = Image.blend(im, self.paper, OPACITY)

    def font(self, ch, bold):
        for f, has in self.fonts[bold]:
            if ord(ch) in has:
                return f
        return self.fonts[bold][0][0]

    @staticmethod
    def colour(n):
        if n < 16:
            return BASE[n]
        if n < 232:
            n -= 16
            return tuple(0 if v == 0 else 55 + 40 * v for v in (n // 36, n // 6 % 6, n % 6))
        return (8 + 10 * (n - 232),) * 3

    def cell(self, d, ch, x, y, fg, bold):
        mx, my = x + CW // 2, y + CH // 2
        if ch in self.BLOCKS:
            a, b, c, e = self.BLOCKS[ch]
            d.rectangle((x + round(a * CW), y + round(b * CH), x + round(c * CW) - 1, y + round(e * CH) - 1), fill=fg)
        elif ch in self.ARMS:
            up, right, down, left = map(int, self.ARMS[ch])
            for n, ends in ((up, (mx, y, mx, my)), (down, (mx, my, mx, y + CH - 1)), (left, (x, my, mx, my)), (right, (mx, my, x + CW - 1, my))):
                for off in {0: (), 1: (0,), 2: (-2, 2)}[n]:
                    dx, dy = (off, 0) if ends[0] == ends[2] else (0, off)
                    # the two lines of a double corner reach past the middle, so that they meet
                    grow = 2 if n == 2 and ch not in "═║" else 0
                    a = [ends[0] + dx, ends[1] + dy, ends[2] + dx, ends[3] + dy]
                    if grow:
                        i = {(mx, y): 3, (x, my): 2}.get(ends[:2])
                        outer = 1 if (off > 0) == (("0220", "0022", "2200", "2002").index(self.ARMS[ch]) in ((2, 3) if dx == 0 else (1, 3))) else -1
                        if i is not None:
                            a[i] += outer * 2
                        else:
                            a[1 if dx or ends[0] == ends[2] else 0] -= outer * 2
                    d.line(a, fill=fg)
        elif ch in self.ROUND:
            sx, sy = self.ROUND[ch]
            r = CW // 2
            d.line((mx, my + sy * r, mx, y + CH - 1 if sy > 0 else y), fill=fg)
            box = (mx, my, mx + 2 * r, my + 2 * r)
            box = (box[0] - (2 * r if sx < 0 else 0), box[1] - (2 * r if sy < 0 else 0), box[2] - (2 * r if sx < 0 else 0), box[3] - (2 * r if sy < 0 else 0))
            d.arc(box, *{(1, 1): (180, 270), (-1, 1): (270, 360), (-1, -1): (0, 90), (1, -1): (90, 180)}[(sx, sy)], fill=fg)
        elif ch.strip():
            f = self.font(ch, bold)
            first = f is self.fonts[bold][0][0]
            w = f.getlength(ch)
            d.text((x if first else x + max(0, (CW - w) / 2), y + 18), ch, font=f, fill=fg, anchor="ls")

    def draw(self, text):
        im = self.paper.copy()
        d = ImageDraw.Draw(im)
        for y, line in enumerate(text.split("\n")[:ROWS]):
            x, st = 0, {}
            for part in SGR.split(line):
                if part.startswith("\x1b["):
                    self.style(st, [int(v or 0) for v in re.split("[;:]", part[2:-1])])
                    continue
                for ch in part:
                    fg, bg = st.get("fg") or FG, st.get("bg")
                    if st.get("rev"):
                        fg, bg = bg or BG, fg
                    if st.get("dim"):
                        fg = tuple(c * 2 // 3 for c in fg)
                    px, py = PAD + x * CW, PAD + y * CH
                    if bg:
                        d.rectangle((px, py, px + CW - 1, py + CH - 1), fill=bg)
                    self.cell(d, ch, px, py, fg, bool(st.get("bold")))
                    if st.get("under"):
                        d.line((px, py + 21, px + CW - 1, py + 21), fill=fg)
                    x += 1
        return im

    def style(self, st, codes):
        i = 0
        while i < len(codes):
            v = codes[i]
            if v == 0:
                st.clear()
            elif v in (1, 2, 4, 7):
                st[{1: "bold", 2: "dim", 4: "under", 7: "rev"}[v]] = True
            elif v in (22, 24, 27):
                for k in {22: ("bold", "dim"), 24: ("under",), 27: ("rev",)}[v]:
                    st.pop(k, None)
            elif v in (38, 48):
                rgb = codes[i + 1] == 2
                st["fg" if v == 38 else "bg"] = tuple(codes[i + 2:i + 5]) if rgb else self.colour(codes[i + 2])
                i += 4 if rgb else 2
            elif v in (39, 49):
                st.pop("fg" if v == 39 else "bg", None)
            elif 30 <= v < 38 or 90 <= v < 98:
                st["fg"] = BASE[v - 30 if v < 90 else v - 82]
            elif 40 <= v < 48:
                st["bg"] = BASE[v - 40]
            i += 1


def film(frames, pen, out):
    """The recording as an animation. While AGX waits for the model only its clock moves: of that, every fourth picture for a moment."""
    frames = [f for f in frames if plain(f[1]).strip()]
    pics, show, waited, carry, last = [], [], 0, 0, None
    for i, (t, c) in enumerate(frames):
        key = re.sub(r"\S+…|\d+(\.\d+)? ?s\b|[^\w\s]", "", plain(c))
        same, last = key == last, key
        end = i + 1 == len(frames)
        ms = 3500 if end else (frames[i + 1][0] - t) * 1000
        if same and t > 8:
            waited += 1
            if waited % 4 and not end:
                continue
            ms = 3500 if end else 70
        carry += ms if end else min(ms, 900)
        if carry < 95 and not end:
            continue
        pics.append(pen.draw(c))
        show.append(max(30, int(carry)))
        carry = 0
    f = os.path.join(out, "terminal.webp")
    pics[0].save(f, save_all=True, append_images=pics[1:], duration=show, loop=0, quality=50, method=4)
    print(f"{f}  {pics[0].size[0]}x{pics[0].size[1]}  {len(pics)} frames, {sum(show) / 1000:.1f} s, {os.path.getsize(f) // 1024} KB")


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--out", default=os.path.join(ROOT, "docs", "assets", "shots"))
    for name in ("wallpaper", "config", "state"):
        p.add_argument("--" + name, default="")
    a = p.parse_args()
    with tempfile.TemporaryDirectory(prefix="agx-shots-") as tmp:
        frames, home, menu = record(tmp, a.config, a.state)
    pen = Pen(a.wallpaper)
    for name, screen in (("tui-home", home), ("tui-commands", menu)):
        pen.draw(screen).save(os.path.join(a.out, name + ".webp"), quality=90, method=6)
    film(frames, pen, a.out)


if __name__ == "__main__":
    main()
