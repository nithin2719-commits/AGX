"""Reference notes for the CTF solver: one full-text index over the technique collections on this computer.

A model that has to remember a payload guesses; one that can look it up uses the right one. The index reads Markdown from
the folders in SOURCES (whichever exist), section by section, into a small SQLite file in the cache folder, and rebuilds it
when a folder changes. Put your own notes or write-ups in ~/.local/share/agx/ctf-notes and they are searched too.

  python ctfnotes.py jinja2 filter bypass      search from the shell
  python ctfnotes.py --get                     download HackTricks and CTF Wiki (text only, about 40 MB)
"""
import os
import re
import sqlite3
import subprocess
import sys
import threading

DATA = os.path.join(os.path.expanduser(os.environ.get("XDG_DATA_HOME") or "~/.local/share"), "agx")
DB = os.path.join(os.path.expanduser(os.environ.get("XDG_CACHE_HOME") or "~/.cache"), "agx", "ctf-notes.db")
# (name, folders, weight): the heavier collections are written for solving, the light one is long and general
SOURCES = [
    ("your notes", [os.path.join(DATA, "ctf-notes")], 1.5),
    ("PayloadsAllTheThings", ["/usr/share/payloadsallthethings", os.path.join(DATA, "ctf-refs/PayloadsAllTheThings")], 1.3),
    ("HackTricks", [os.path.join(DATA, "ctf-refs/hacktricks/src")], 1.2),
    ("CTF Wiki", [os.path.join(DATA, "ctf-refs/ctf-wiki/docs/en")], 1.2),
    ("skills", ["~/.claude/skills-src/anthropic-cybersec/skills"], 0.7),
]
GET = {"hacktricks": ("https://github.com/HackTricks-wiki/hacktricks", ["/src/**/*.md"]),
       "ctf-wiki": ("https://github.com/ctf-wiki/ctf-wiki", ["/docs/en/**/*.md"]),
       "PayloadsAllTheThings": ("https://github.com/swisskyrepo/PayloadsAllTheThings", ["/**/*.md"])}
PIECE = 2600                 # characters of one stored piece; long sections become several
_LOCK = threading.Lock()
_STOP = set("a an and are as at be by can do does for from get got has have how i if in into is it its me my no not of on or our "
            "so that the their them then there this to use using via was we what when where which who why will with without you your "
            "ctf challenge flag exploit attack technique example".split())


def folders():
    """[(name, folder, weight)] that are on this computer."""
    out = []
    for name, places, weight in SOURCES:
        hit = next((os.path.expanduser(p) for p in places if os.path.isdir(os.path.expanduser(p))), None)
        if hit:
            out.append((name, hit, weight))
    return out


def _files(folder):
    for d, dirs, names in os.walk(folder, followlinks=True):
        dirs[:] = [x for x in dirs if not x.startswith(".") and x not in ("node_modules", "images")]
        for n in names:
            if n.lower().endswith((".md", ".markdown", ".txt")) and not re.match(r"(?i)(license|changelog|contributing|summary|code_of)", n):
                yield os.path.join(d, n)


def _stamp():
    parts = ["4"]                                          # the way pieces are cut: raise it to rebuild
    for name, folder, _ in folders():
        n, newest = 0, 0
        for d, dirs, names in os.walk(folder, followlinks=True):
            dirs[:] = [x for x in dirs if not x.startswith(".")]
            n += len(names)
            newest = max(newest, int(os.stat(d).st_mtime))
        parts.append(f"{name}|{folder}|{n}|{newest}")
    return "\n".join(parts)


def pieces(text, top):
    """[(title, text)]: a Markdown file cut at its headings; the title carries the headings above it."""
    text = re.sub(r"\{\{#?(?:include|ref|endref|tab|tabs|endtab|endtabs)[^}]*\}\}|<!--.*?-->", "", text, flags=re.S)
    parts, trail, buf, fence = [], [], [], False         # parts: (headings, text)

    def flush():
        body = "\n".join(buf).strip()
        buf.clear()
        if len(body) < 40:
            return
        names = [t for _, t in trail if t and t.lower() not in top.lower()]
        last = parts[-1] if parts else None
        if last and len(last[1]) + len(body) < PIECE * 0.8 and last[0][:1] == names[:1]:     # short neighbours stay together
            new = [t for t in names if t not in last[0]]
            parts[-1] = (last[0] + new, last[1] + "\n\n" + (f"#### {' / '.join(new)}\n" if new else "") + body)
        else:
            parts.append((names, body))
    for line in text.split("\n"):
        if line.lstrip().startswith("```"):
            fence = not fence
        m = None if fence else re.match(r"(#{1,5})\s+(.*)", line)
        if m:
            flush()
            level = len(m.group(1))
            trail = [(n, t) for n, t in trail if n < level]
            trail.append((level, re.sub(r"[*`\[\]]|\(http[^)]*\)|\{#[^}]*\}", "", m.group(2)).strip(" #")))
        else:
            buf.append(line)
    flush()
    out = []
    for names, body in parts:
        title = " / ".join([top] + names)[:400]
        while body:
            cut = len(body)
            if cut > PIECE * 1.3:
                cut = next((i for i in (body.rfind("\n\n", 600, PIECE), body.rfind("\n", 600, PIECE)) if i > 0), PIECE)
            out.append((title, body[:cut].strip()))
            body = body[cut:].strip()
    return out


def _db(rebuild=True):
    """The index, built when it is missing or older than the folders. None when there is nothing to index."""
    if not folders():
        return None
    with _LOCK:
        os.makedirs(os.path.dirname(DB), exist_ok=True)
        try:
            con = sqlite3.connect(DB, timeout=20)
            old = con.execute("select v from about where k='stamp'").fetchone()
        except sqlite3.DatabaseError:
            old, con = None, None
        now = _stamp() if rebuild or not old else old[0]
        if con and old and old[0] == now:
            return con
        if con:
            con.close()
        tmp = f"{DB}.{os.getpid()}.tmp"
        if os.path.exists(tmp):
            os.remove(tmp)
        new = sqlite3.connect(tmp)
        new.execute("create virtual table notes using fts5(title, body, source unindexed, weight unindexed, tokenize='porter unicode61')")
        new.execute("create table about(k primary key, v)")
        for name, folder, weight in folders():
            for path in _files(folder):
                try:
                    with open(path, encoding="utf-8", errors="replace") as fh:
                        text = fh.read(600_000)
                except OSError:
                    continue
                rel = os.path.relpath(path, folder)
                top = " / ".join(re.sub(r"[-_]+", " ", x) for x in re.sub(r"(?i)(/readme|/skill|/index|)\.\w+$", "", rel).split(os.sep)[-3:])
                new.executemany("insert into notes values(?,?,?,?)", [(t, b, name, weight) for t, b in pieces(text, top)])
        new.execute("insert into about values('stamp',?)", (now,))
        new.commit()
        new.close()
        os.replace(tmp, DB)
        return sqlite3.connect(DB, timeout=20)


def search(query, n=3):
    """The best pieces for a question: [{source, title, text}]."""
    words = [w for w in dict.fromkeys(re.findall(r"[a-z0-9]{2,}", query.lower())) if w not in _STOP][:16]
    if not words:
        return []
    con = _db()
    if con is None:
        return []
    try:
        rows = con.execute("select title, body, source, weight, bm25(notes, 7.0, 1.0) from notes where notes match ? order by 5 limit 120",
                           (" OR ".join(f'"{w}"' for w in words),)).fetchall()
    finally:
        con.close()

    def score(r):                                          # how well it fits, and how much of the question it covers
        title, text = r[0].lower(), (r[0] + " " + r[1]).lower()
        stems = [w[:-1] if w.endswith("s") and len(w) > 4 else w for w in words]
        cover = sum(w in text for w in stems) / len(stems) + 0.6 * sum(w in title for w in stems) / len(stems)
        return -r[4] * r[3] * (0.3 + cover) * (1.15 if "```" in r[1] else 1)
    best, seen = [], set()
    for r in sorted(rows, key=score, reverse=True):
        if r[1][:200] not in seen:
            seen.add(r[1][:200])
            best.append({"source": r[2], "title": r[0], "text": r[1]})
        if len(best) == n:
            break
    return best


def answer(query):
    """What the solver reads: the three best pieces, and the titles of a few more."""
    hits = search(query, 9)
    if not hits:
        return "nothing about that in the local notes; try other words, or web_search"
    out = [f"### {h['title']}  ({h['source']})\n{h['text'][:PIECE]}" for h in hits[:3]]
    if hits[3:]:
        out.append("More, by title (look one up by its words):\n" + "\n".join(f"- {h['title'][:140]}" for h in hits[3:]))
    return "\n\n".join(out)


def ready():
    return bool(folders())


def get(names=None, say=print):
    """Download the public collections that are missing: only their Markdown, one commit deep."""
    root = os.path.join(DATA, "ctf-refs")
    os.makedirs(root, exist_ok=True)
    have = {name for name, _, _ in folders()}
    for name, (url, keep) in GET.items():
        if names and name not in names or name in have:
            continue
        dst = os.path.join(root, name)
        if os.path.isdir(os.path.join(dst, ".git")):
            say(f"{name}: updating")
            subprocess.run(["git", "-C", dst, "pull", "-q", "--depth", "1"], check=False, timeout=600)
            continue
        say(f"{name}: downloading {url}")
        r = subprocess.run(["git", "clone", "-q", "--depth", "1", "--filter=blob:none", "--no-checkout", url, dst], timeout=900)
        if r.returncode == 0:
            subprocess.run(["git", "-C", dst, "sparse-checkout", "set", "--no-cone", *keep], check=True, timeout=60)
            r = subprocess.run(["git", "-C", dst, "checkout", "-q"], timeout=900)
        say(f"{name}: {'ready' if r.returncode == 0 else 'failed'}")
    return folders()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--get"]:
        for name_, folder_, _ in get(sys.argv[2:]):
            print(f"  {name_}: {folder_}")
    else:
        print(answer(" ".join(sys.argv[1:])))
