"""The first look at a challenge's files, ready to read: `python -m ctfkit.look FILE ...` prints what each file is and what it
says. Text and source code are shown whole, programs decompiled, archives unpacked, network captures taken apart. What
is taken out of a file goes to /work/found, so a solver can go on from there. Runs in the sandbox, before the models start.

Everything here is best effort: a tool that is missing or too slow costs its own part of the report, not the rest."""
import concurrent.futures
import io
import json
import os
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
import tarfile
import threading
import time
import warnings
import zipfile

OUT = "found"
ROOM = 30_000               # characters of the whole report
SECONDS = 28                # for everything together
MOST = 200_000_000          # bytes taken out of archives, at most
START = time.time()
TAKEN = [0]
LOCK = threading.Lock()

SKIP = re.compile(r"(^|/)(node_modules|vendor|bower_components|\.git|\.svn|__pycache__|\.?venv|site-packages|dist-info|\.idea|\.vscode)(/|$)"
                  r"|(^|/)(package-lock\.json|yarn\.lock|pnpm-lock\.yaml|composer\.lock|poetry\.lock|Cargo\.lock|go\.sum|LICENSE[^/]*|\.DS_Store)$"
                  r"|\.min\.(js|css)$|\.(css|scss|svg|woff2?|ttf|eot|map|ico)$", re.I)
CODE = re.compile(r"\.(py|sage|js|mjs|cjs|ts|tsx|jsx|php|rb|go|rs|java|kt|cs|c|h|cc|cpp|hpp|pl|lua|sh|sol|vy|sql|html?|ejs|jinja2?|twig|tpl|erb|ya?ml|json|"
                  r"toml|ini|conf|cfg|env|xml|txt|md|asm|s|ps1|bat|circom|cairo|nim|zig|hs|ml|ex|erl|scala|clj|dart|swift|vue|svelte|gradle|cmake|ld)$"
                  r"|(^|/)(Dockerfile[^/]*|Makefile|Caddyfile|\.env[^/]*|\.htaccess|requirements\.txt|entrypoint[^/]*|run|start|init)$", re.I)
FIRST = re.compile(r"(^|/)(app|main|server|index|chall?(enge)?|source|bot|admin|flag|auth|route[sr]?|api|util|models?|config|views?|handler|contract|setup)s?[^/]*$", re.I)


def left():
    return SECONDS - (time.time() - START)


def sh(cmd, secs=10, most=2_000_000):
    """What a command prints; "" when it is missing, fails or is too slow. A list, never a shell line."""
    if not shutil.which(cmd[0]) or left() < 1:
        return ""
    try:
        r = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=min(secs, max(1, left())))
        return r.stdout[:most].decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return ""


def folder(*parts):
    """A folder of its own under /work/found."""
    name = "/".join(re.sub(r"[^\w.-]+", "_", p).strip(".") or "x" for p in parts)
    with LOCK:
        path, n = os.path.join(OUT, name), 1
        while os.path.exists(path):
            n += 1
            path = os.path.join(OUT, f"{name}_{n}")
        os.makedirs(path)
    return path


def save(path, data):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data if isinstance(data, bytes) else data.encode("utf-8", "replace"))
    return path


def readable(data):
    """Text a person can read: UTF-8, or nearly all of it plain characters."""
    part = data[:60_000]
    if not part or b"\0" in part:
        return False
    odd = sum(b < 32 and b not in b"\t\n\r\x0c\x1b" for b in part)
    if odd > len(part) * 0.02:
        return False
    try:
        part[:-4].decode("utf-8") if len(part) > 8 else part.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return sum(32 <= b < 127 or b in b"\t\n\r" for b in part) > len(part) * 0.9


def cut(text, room):
    """At most `room` characters: long lines lose their middle first, then the text does."""
    if len(text) > room:
        lines = []
        for ln in text.split("\n"):
            lines.append(ln if len(ln) <= 700 else f"{ln[:400]} [... {len(ln) - 500} more characters in this line ...] {ln[-100:]}")
        text = "\n".join(lines)
    if len(text) > room:
        head = text[:int(room * 0.75)].rsplit("\n", 1)[0]
        tail = text[-int(room * 0.2):].split("\n", 1)[-1]
        text = f"{head}\n[... {len(text) - len(head) - len(tail)} characters left out: read the file ...]\n{tail}"
    return text


WORTH = re.compile(r"flag|secret|passw|crypt|cipher|\baes|rijndael|\bkey|xor|base64|md5|sha\d|check|verif|valid|correct|wrong|admin|token|cookie|session|strcmp|memcmp"
                   r"|system\(|exec|eval|gets\(|scanf|strcpy|free\(|query|select .* from|render|template|sanitiz|innerHTML|upload|deserial|pickle|route|rand", re.I)


def gist(code, room):
    """The parts of a long source that matter most, in their own order: its beginning, and what deals with keys, checks, input and flags."""
    if len(code) <= room:
        return code
    blocks = re.split(r"\n[ \t]*\n", code)
    keep, used = set(), 0
    for i, b in enumerate(blocks):                        # the beginning
        if used + len(b) > room * 0.15:
            break
        keep.add(i)
        used += len(b) + 7
    for i in sorted(range(len(blocks)), key=lambda i: -len(set(m.lower() for m in WORTH.findall(blocks[i]))) / (len(blocks[i]) + 300)):
        part = min(len(blocks[i]), 2500)
        if i not in keep and used + part + 7 < room:
            keep.add(i)
            used += part + 7
    out, last = [], -1
    for i in sorted(keep):
        out += ["[...]"] if i > last + 1 else []
        out.append(cut(blocks[i], 2500) if i > 0 else blocks[i])
        last = i
    return "\n\n".join(out + (["[...] the rest is in the file"] if last < len(blocks) - 1 else []))


# ------------------------------------------------------------------ programs
RUNTIME = re.compile(r"^entry|^(sym|loc|fcn|method|class|int|section)?\.?(imp\.|_*(init|fini|start|libc_csu_\w+|do_global_\w+|dl_relocate_static_pie"
                     r"|x86\.get_pc_thunk\.\w+)$|(de)?register_tm_clones|frame_dummy)|\bstd::|__gnu_cxx|_GLOBAL__|\boperator_?(new|delete)")
NOISE = re.compile(r"::|\[with |GCC: |GLIBC|^\.|^_|crtstuff|\.c$|\.cpp$|^[^ ]*@|^lib\S+\.so|gnu|^[A-Z]?[\[\]\\^A-Z_a-z$]{1,5}$|/build/|Unwind|personality", re.I)


class R2:
    """radare2 in its pipe mode: one analysis, many questions."""

    def __init__(self, path):
        self.p = subprocess.Popen(["r2", "-q0", "-e", "scr.color=0", "-e", "bin.relocs.apply=true", path],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self._read()

    def _read(self):
        out = bytearray()
        while True:
            b = self.p.stdout.read1(65536)
            if not b:
                raise OSError("r2 ended")
            out += b
            if out.endswith(b"\0"):
                return out[:-1].decode("utf-8", "replace")

    def ask(self, cmd):
        self.p.stdin.write(cmd.encode() + b"\n")
        self.p.stdin.flush()
        return self._read()


def program(path, size):
    """The functions somebody wrote, decompiled: main first, then what it calls. All of it is saved, some of it is shown."""
    if not shutil.which("r2"):
        dis = sh(["objdump", "-d", "-M", "intel", "--no-show-raw-insn", path], 15)
        return cut(dis, 6000), ""
    if b"UPX!" in peek(path, 40_000_000):
        plain = os.path.join(OUT, os.path.basename(path) + ".unpacked")
        os.makedirs(OUT, exist_ok=True)
        sh(["upx", "-d", "-o", plain, path], 10)
        if os.path.exists(plain):
            code, told = program(plain, os.path.getsize(plain))
            return code, f"Packed with UPX; unpacked to /work/{plain}. " + told
    r = R2(path)
    stop = threading.Timer(max(1, left() - 2), r.p.kill)      # a huge binary must not eat the time of the rest
    stop.daemon = True
    stop.start()
    done, names, words, t0 = [], [], "", time.time()
    try:
        r.ask("aa" if size > 6_000_000 else "aaa")
        mine = {f.get("addr", f.get("offset")): f for f in json.loads(r.ask("aflj") or "[]") if not RUNTIME.search(f["name"])}
        main = next((a for a, f in mine.items() if f["name"] in ("main", "sym.main", "sym.main.main", "dbg.main")), None)
        todo, order = [main] if main is not None else [], []
        while todo and len(order) < 40 and left() > 6:    # main, what it calls, what those call
            a = todo.pop(0)
            if a in order or a not in mine:
                continue
            order.append(a)
            todo += [c.get("ref") for c in json.loads(r.ask(f"axffj @ {a}") or "[]") if c.get("type") in ("CALL", "CODE", "ICOD")]
        if len(mine) < 400:                               # nobody calls them here: threads, handlers, a win function
            order += sorted((a for a in mine if a not in order), key=lambda a: -mine[a].get("size", 0))
        names = [re.sub(r"^(sym|dbg|method|fcn)\.(?=\D)", "", mine[a]["name"])[:70] for a in order]
        found = [str(x.get("string") or "").strip() for x in json.loads(r.ask("izj") or "[]")]
        words = " | ".join(dict.fromkeys(w[:200] for w in found if len(w) > 3 and not NOISE.search(w)))
        ghidra = "pdg" in r.ask("pdg?")
        for a in order[:60]:
            if len(done) > 5 and time.time() - t0 > 9:
                break
            code = re.sub(r"(?m)^// ?WARNING: .*\n", "", r.ask(f"{'pdg' if ghidra else 'pdf'} @ {a}")).strip()
            if code:
                done.append(f"// {mine[a]['name'][:150]} at {hex(a)}\n{code}")
    except (OSError, ValueError, KeyError, TypeError):
        pass                                              # what is there by now is shown
    finally:
        stop.cancel()
        r.p.kill()
    if not done:
        return "", "Its strings: " + cut(words, 1500) if words else ""
    file = save(os.path.join(OUT, os.path.basename(path) + ".c"), "\n\n".join(done))
    told = f"Decompiled, {len(done)} of {len(mine)} functions, in /work/{file}"
    if len(names) > 1:
        told += ". Functions: " + cut(", ".join(names[:60]), 1200)
    if words:
        told += "\nIts strings: " + cut(words, 1000)
    room = 14_000
    for n, code in enumerate(done):
        done[n] = code = cut(code, max(2500, min(6000, room)) if room > 0 else 0) if room > 0 else ""
        room -= len(code)
    return "\n\n".join(d for d in done if d), told


TRIED, ONE = [], threading.Lock()


def tried(path):
    """How a program is started and what too much input does to it (ctfkit/pwn.py). Not in forensics: there it may be malware."""
    with ONE:
        if os.environ.get("CTF_KIND") not in ("pwn", "rev", "misc") or len(TRIED) >= 2 or left() < 12:
            return ""
        TRIED.append(path)
    from . import pwn
    try:
        return pwn.facts(path, OUT, min(14, left() - 6))
    except (OSError, ValueError, subprocess.SubprocessError, shutil.Error):
        return ""


def dotnet(path):
    cs = sh(["ilspycmd", path], 20)
    if len(cs) > 200:
        file = save(os.path.join(OUT, os.path.basename(path) + ".cs"), cs)
        body = re.sub(r"(?m)^(using [\w.= ]+;|\[assembly: .*\])\n", "", cs)
        return gist(body.strip(), 13_500), f"A .NET program, decompiled to C# in /work/{file}"
    il = sh(["monodis", path], 15)
    if not il:
        return "", "A .NET program"
    file = save(os.path.join(OUT, os.path.basename(path) + ".il"), il)
    keep = [ln.strip() for ln in il.splitlines() if re.search(r"\bldstr\b|^\s*\.class|^\s*(default|instance|hidebysig).*\(|\bcall(virt)?\b", ln)]
    return "\n".join(keep), f"A .NET program; its IL is in /work/{file}. The strings it loads and what it calls"


# ------------------------------------------------------------------ captures
KEYS = dict(zip(range(4, 40), "abcdefghijklmnopqrstuvwxyz1234567890"))
KEYS.update({40: "\n", 42: "[del]", 43: "\t", 44: " ", 45: "-", 46: "=", 47: "[", 48: "]", 49: "\\", 51: ";", 52: "'", 53: "`", 54: ",", 55: ".", 56: "/"})
SHIFT = dict(zip("1234567890-=[]\\;'`,./", "!@#$%^&*()_+{}|:\"~<>?"))


def typed(reports):
    """The text typed on a USB keyboard, from its 8-byte reports."""
    out, held = [], set()
    for r in reports:
        if len(r) != 8 or r[1]:
            return ""
        now = {k for k in r[2:] if k}
        for k in [k for k in r[2:] if k and k not in held]:
            c = KEYS.get(k, "")
            if c == "[del]":
                if out:
                    out.pop()
            elif c:
                out.append((SHIFT.get(c) or c.upper()) if r[0] & 0x22 else c)
        held = now
    return "".join(out)


def capture(path, given):
    """Who talked to whom, what was sent, and the files that went over the wire."""
    base, told, more = folder(os.path.basename(path)), [], []
    keylog = next((f for f in given if b"CLIENT_RANDOM" in peek(f, 100_000) or b"CLIENT_HANDSHAKE_TRAFFIC_SECRET" in peek(f, 100_000)), None)
    ts = ["tshark", "-r", path] + (["-o", f"tls.keylog_file:{keylog}"] if keylog else [])
    if keylog:
        told.append(f"Decrypted with the TLS keys in {keylog}.")

    def fields(show, *names, secs=20):
        cmd = ts + ["-Y", show, "-T", "fields"] + [x for n in names for x in ("-e", n)]
        return [ln.split("\t") for ln in sh(cmd, secs, 40_000_000).splitlines() if ln.strip()]
    with concurrent.futures.ThreadPoolExecutor(5) as pool:
        tree = pool.submit(sh, ts + ["-q", "-z", "io,phs"], 20)
        tcp = pool.submit(fields, "tcp.len > 0", "tcp.stream", "ip.src", "ipv6.src", "tcp.srcport", "ip.dst", "ipv6.dst", "tcp.dstport", "tcp.seq", "tcp.payload")
        web = pool.submit(fields, "http.request || http2.headers.method", "tcp.stream", "http.request.method", "http.host", "http.request.uri",
                          "http2.headers.method", "http2.headers.authority", "http2.headers.path")
        dns = pool.submit(fields, "dns.flags.response == 0", "dns.qry.name")
        usb = pool.submit(fields, "usb.capdata || usbhid.data", "usb.src", "usb.capdata", "usbhid.data")
        kinds = [k for k in ("http", "smb", "tftp", "ftp-data", "imf", "dicom")]
        objects = pool.submit(sh, ts + ["-q"] + [x for k in kinds for x in ("--export-objects", f"{k},{base}/{k}")], 25)
    phs = [re.sub(r"\s{2,}(?=frames)", "  ", ln) for ln in tree.result().splitlines() if "frames:" in ln]
    if phs:
        told.append("Protocols:\n" + cut("\n".join(phs), 1500))
    lines = [" ".join(x for x in row[1:] if x) + f"  (stream {row[0]})" for row in web.result()]
    if lines:
        told.append("Web requests:\n" + cut("\n".join(lines), 2500))
    asked = list(dict.fromkeys(r[0] for r in dns.result()))
    if asked:
        told.append(f"Names looked up ({len(asked)}): " + cut(", ".join(asked), 1200))
    reports = {}
    for row in usb.result():
        raw = re.sub(r"[^0-9a-f]", "", "".join(row[1:]).lower())
        if raw and len(raw) % 2 == 0:
            reports.setdefault(row[0], []).append(bytes.fromhex(raw))
    for src, rows in reports.items():
        words = typed(rows)
        if len(words) > 3:
            told.append(f"Typed on the USB keyboard {src}: {cut(words, 1500)}")

    streams = {}
    for row in tcp.result():
        if len(row) < 9:
            continue
        n, a, b = row[0], f"{row[1] or row[2]}:{row[3]}", f"{row[4] or row[5]}:{row[6]}"
        try:
            data, seq = bytes.fromhex(re.sub(r"[^0-9a-f]", "", row[8])), int(row[7] or 0)
        except ValueError:
            continue
        s = streams.setdefault(n, {"a": a, "b": b, "seen": set(), "talk": []})
        if (a, seq, len(data)) not in s["seen"]:           # sent again
            s["seen"].add((a, seq, len(data)))
            s["talk"].append((a == s["a"], seq, data))
    room, talks = 6000, []
    for n, s in sorted(streams.items(), key=lambda kv: int(kv[0]))[:200]:
        sent = {side: b"".join(d for _, d in sorted((q, d) for who, q, d in s["talk"] if who is side)) for side in (True, False)}
        for side, end in ((True, "client"), (False, "server")):
            if sent[side]:
                save(f"{base}/stream{n}_{end}.bin", sent[side])
        first = sent[True][:8]
        what = "HTTP" if re.match(rb"(GET|POST|PUT|HEAD|DELETE|OPTIONS|PATCH) ", first) else "TLS" if first[:2] == b"\x16\x03" else "SSH" if first[:4] == b"SSH-" else ""
        head = f"stream {n}: {s['a']} -> {s['b']}  {len(sent[True])} bytes out, {len(sent[False])} back  {what}".rstrip()
        talk = "".join(f"{'>' if who else '<'} " + (d.decode("utf-8", "replace") if readable(d) else "hex " + d.hex()) + "\n" for who, _, d in s["talk"])
        save(f"{base}/stream{n}.txt", head + "\n" + talk)
        if not what and room > 0:                          # what is in web requests comes out as files
            part = cut(talk, min(1800, room))
            room -= len(part)
            head += "\n" + part
        talks.append(head)
    if talks:
        told.append(f"Connections (each one is in /work/{base}/stream<N>.txt, raw data in stream<N>_client.bin and stream<N>_server.bin):\n" + cut("\n".join(talks), 7500))
    objects.result()
    for d, _, fs in os.walk(base):
        for f in fs:
            p = os.path.join(d, f)
            if d != base and not os.path.islink(p):
                more.append(p)
    return "\n\n".join(told), more


# ------------------------------------------------------------------ archives
def room_for(n):
    with LOCK:
        if TAKEN[0] + n > MOST:
            return False
        TAKEN[0] += n
        return True


def unpack(path, data):
    """(words about it, the files that came out)."""
    base, out, said = None, [], []

    def put(name, read, size):
        nonlocal base
        name = os.path.normpath("/" + name.replace("\\", "/")).lstrip("/")
        if not name or name == "." or len(out) >= 3000 or not room_for(size):
            return
        base = base or folder(os.path.basename(path))
        p = os.path.join(base, *[x for x in name.split("/")])
        try:
            save(p, read())
            out.append(p)
        except (OSError, RuntimeError, ValueError, zipfile.BadZipFile, NotImplementedError) as e:
            said.append(f"{name}: {e}")
    if data[:4] == b"PK\x03\x04":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                infos = [i for i in z.infolist() if not i.is_dir()]
                locked = [i for i in infos if i.flag_bits & 1]
                if locked:
                    how = "AES" if any(i.compress_type == 99 for i in locked) else "ZipCrypto: a known part of a file breaks it (bkcrack)"
                    said.append(f"{len(locked)} of {len(infos)} files need a password ({how}): "
                                + ", ".join(f"{i.filename} ({i.file_size} bytes)" for i in locked[:12]))
                if z.comment:
                    said.append("comment: " + z.comment.decode("utf-8", "replace")[:300])
                for i in infos:
                    if not i.flag_bits & 1 and i.file_size < MOST:
                        put(i.filename, lambda i=i: z.read(i), i.file_size)
        except (zipfile.BadZipFile, ValueError, OSError, struct.error) as e:
            said.append(f"a broken ZIP: {e}")
    else:
        try:
            with tarfile.open(fileobj=io.BytesIO(data)) as t:
                for m in t:
                    if m.isfile() and m.size < MOST:
                        put(m.name, lambda m=m: t.extractfile(m).read(), m.size)
        except (tarfile.TarError, OSError, EOFError, ValueError):
            tool = shutil.which("7z") or shutil.which("bsdtar")
            if tool:
                base = folder(os.path.basename(path))
                args = [tool, "x", "-y", "-p-", f"-o{base}", path] if tool.endswith("7z") else [tool, "-xf", path, "-C", base]
                sh(args, 12)
                for d, ds, fs in os.walk(base):
                    out += [os.path.join(d, f) for f in fs if not os.path.islink(os.path.join(d, f))]
    if base:
        said.insert(0, f"Unpacked to /work/{base}")
    return ". ".join(said), out


def git(paths):
    return next((p[:p.index("/.git/")] or "." for p in paths if "/.git/" in p), None)


# ------------------------------------------------------------------ all kinds
def peek(path, n=4096):
    try:
        with open(path, "rb") as fh:
            return fh.read(n)
    except OSError:
        return b""


def missing(text, near):
    """The modules a Python source imports that are neither here nor next to it: `secret` is the challenge's own, others are libraries."""
    import ast
    import importlib.util
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return ""
    names = [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names] \
        + [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and not n.level]
    gone = []
    for top in dict.fromkeys(n.split(".")[0] for n in names if n):
        if not (os.path.exists(os.path.join(near, top + ".py")) or os.path.isdir(os.path.join(near, top))) and importlib.util.find_spec(top) is None:
            gone.append(top)
    return "Imported but not here: " + ", ".join(gone) if gone else ""


def look(path, given=(), depth=0):
    """[(how early it is shown, title, text)] for one file and what is in it."""
    size, head = os.path.getsize(path), peek(path)
    data = peek(path, 40_000_000)
    name = path
    kind = re.sub(r"\s+", " ", sh(["file", "-b", path], 5)).strip()[:160]
    title = f"{name} ({size} bytes{', ' + kind if kind else ''})"
    rank = depth * 2 + (0 if FIRST.search(path) else 1)
    if head[:4] in (b"\xd4\xc3\xb2\xa1", b"\xa1\xb2\xc3\xd4", b"\x0a\x0d\x0d\x0a", b"\x4d\x3c\xb2\xa1", b"\xa1\xb2\x3c\x4d"):
        text, more = capture(path, given)
        inside = [x for p in sorted(more, key=os.path.getsize)[:12] if left() > 3 for x in look(p, (), depth + 1)]
        files = "Files that were sent: " + ", ".join(f"/work/{p} ({os.path.getsize(p)} bytes)" for p in more[:40]) if more else ""
        return [(rank, title, "\n\n".join(x for x in (files, text) if x))] + inside
    if head[:4] == b"\x7fELF" or head[:2] == b"MZ" or head[:4] in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe"):
        if head[:2] == b"MZ" and b"BSJB" in data:
            code, told = dotnet(path)
        elif re.search(r"(^|/)(ld-|ld\.so|libc[.-]|libc\.so|libpthread|libm[.-]|libstdc)", path):
            v = re.search(rb"GNU C Library[^\n]{0,80}version ([\d.]+)", data)
            return [(rank + 1, title, f"glibc {v.group(1).decode()}" if v else "")]
        else:
            how = tried(path) if head[:4] == b"\x7fELF" else ""
            code, told = program(path, size)
            told = "\n".join(t for t in (how, told) if t)
        return [(rank, title, (told + ":\n" if told else "") + cut(code, 14_000))]
    if head[:4] == b"PK\x03\x04" and re.search(r"\.(jar|war|apk)$", path, re.I) or head[:4] == b"\xca\xfe\xba\xbe":
        java = sh(["cfr", path, "--silent", "true"], 20) if not path.lower().endswith(".apk") else ""
        if java:
            file = save(os.path.join(OUT, os.path.basename(path) + ".java"), java)
            return [(rank, title, f"Decompiled to /work/{file}:\n" + gist(java, 12_000))]
        if path.lower().endswith(".apk") or not java:
            return [(rank, title, "Decompile it with: " + ("jadx -d /work/found/apk " if path.lower().endswith(".apk") else "cfr ") + path)]
    if head[:4] == b"PK\x03\x04" and re.search(r"\.(docm?|xlsm?|pptm?|docx|xlsx|pptx)$", path, re.I) or head[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        macros = sh(["olevba", "--decode", path], 15)
        return [(rank, title, cut(macros, 6000))]
    packed = head[:4] == b"PK\x03\x04" or head[:2] == b"\x1f\x8b" or head[:3] == b"BZh" or head[:6] in (b"\xfd7zXZ\x00", b"7z\xbc\xaf\x27\x1c") \
        or head[:4] == b"Rar!" or head[257:262] == b"ustar"
    if packed and depth < 3:
        said, out = unpack(path, data)
        if not out and head[:2] == b"\x1f\x8b" and room_for(20_000_000):       # one packed file, not an archive
            import zlib
            try:
                inner = zlib.decompressobj(31).decompress(data, 20_000_000)
                p = save(os.path.join(folder(os.path.basename(path)), re.sub(r"\.gz$", "", os.path.basename(path)) or "data"), inner)
                said, out = f"Unpacked to /work/{p}", [p]
            except zlib.error:
                pass
        root = os.path.commonpath(out) if len(out) > 1 else os.path.dirname(out[0]) if out else ""
        shown = [p for p in out if not SKIP.search(p)]
        tree = ", ".join(os.path.relpath(p, root) for p in sorted(shown, key=lambda p: (p.count("/"), p))[:150])
        repo = git(out)
        if repo:
            said += f". It has a git history: cd /work/{repo} && git log --all --stat"
        res = [(rank, title, said + (f"\nFiles ({len(out)}): " + cut(tree, 3000) if out else ""))]
        inner = sorted(shown, key=lambda p: (not CODE.search(p), not FIRST.search(p), p.count("/"), os.path.getsize(p)))
        for p in inner[:40]:
            if left() < 2:
                break
            res += look(p, given, depth + 1)
        return res
    if readable(data) or not data:
        text = data.decode("utf-8", "replace")
        if path.endswith(".py"):
            gone = missing(text, os.path.dirname(path) or ".")
            title += f" [{gone}]" if gone else ""
        return [(rank + (0 if CODE.search(path) or size < 3000 else 2), name + f" ({size} bytes)" + title[title.index(")") + 1:], gist(text, 12_000) if CODE.search(path) else cut(text, 8000))]
    if head[:16] == b"SQLite format 3\0":
        return [(rank, title, tables(path))]
    if head[:4] == b"\0asm":
        wat = sh(["wasm-decompile", path], 10) or sh(["wasm2wat", path], 10)
        if wat:
            file = save(os.path.join(OUT, os.path.basename(path) + ".wat"), wat)
            return [(rank, title, f"In /work/{file}:\n" + cut(wat, 9000))]
    if path.endswith(".pyc"):
        src = sh(["uncompyle6", path], 10) or sh(["pycdc", path], 10)
        return [(rank, title, cut(src, 12_000) or "a compiled Python file; `python -m dis` or pycdc may read it")]
    if head[:4] == b"%PDF":
        return [(rank, title, cut(sh(["pdftotext", "-layout", path, "-"], 8) + sh(["pdfdetach", "-list", path], 5), 4000))]
    if head[:4] in (b"\x89PNG", b"RIFF", b"GIF8", b"fLaC", b"OggS") or head[:3] in (b"\xff\xd8\xff", b"ID3") or head[:2] == b"BM":
        tags = [ln for ln in sh(["exiftool", path] if shutil.which("exiftool") else ["/usr/bin/vendor_perl/exiftool", path], 6).splitlines()
                if re.match(r"(Comment|Description|Image Description|Artist|Author|Copyright|Title|Subject|Keywords|User Comment|XP \w+|Warning|GPS (Position|Latitude|Longitude)"
                            r"|Software|Make|Camera Model|Thumbnail|Trailer|Creator|Location)\b", ln)]
        return [(rank, title, "\n".join(tags)[:1500])]
    carved = "\n".join(ln for ln in sh(["binwalk", path], 8).splitlines() if re.match(r"\s*\d+\s", ln)) if size < 50_000_000 else ""
    dump = "\n".join(f"{i:04x}  {head[i:i + 16].hex(' ')}  " + "".join(chr(b) if 32 <= b < 127 else "." for b in head[i:i + 16]) for i in range(0, min(len(head), 160), 16))
    return [(rank + 1, title, "begins with\n" + dump + ("\nbinwalk: " + cut(carved, 1200) if carved else ""))]


def tables(path):
    out = []
    try:
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        for name, sql in db.execute("select name, sql from sqlite_master where type='table'").fetchall()[:30]:
            q = '"' + name.replace('"', '""') + '"'
            rows = db.execute(f"select * from {q} limit 4").fetchall()
            out.append(f"{sql}\n  {db.execute(f'select count(*) from {q}').fetchone()[0]} rows, the first: " + "; ".join(str(r)[:300] for r in rows))
    except sqlite3.Error as e:
        out.append(f"SQLite: {e}")
    return cut("\n".join(out), 5000)


def report(parts):
    """The parts in the order of their weight, as much as fits; the rest is named."""
    room, out, rest = ROOM, [], []
    for n, (_, title, text) in enumerate(sorted(parts, key=lambda p: p[0])):
        text = text.strip()
        if room < 400 and text:
            rest.append(title.split(" (")[0])
            continue
        body = cut(text, min(room, 14_500))
        room -= len(body) + len(title) + 10
        out.append(f"=== {title}" + ("\n" + body if body else ""))
    if rest:
        out.append("Not shown here for lack of room: " + ", ".join(rest[:60]))
    return "\n\n".join(out)


def main(files):
    files = [f for f in files if os.path.isfile(f)]
    parts, lock = [], threading.Lock()

    def one(f):
        try:
            got = look(f, files)
        except Exception as e:                            # a strange file costs its own part of the report
            got = [(9, f, f"could not be looked at: {type(e).__name__}: {e}")]
        with lock:
            parts.extend(got)
    ts = [threading.Thread(target=one, args=(f,), daemon=True) for f in files[:60]]
    for t in ts:
        t.start()
    for t in ts:
        t.join(max(0.1, left()))
    with lock:
        print(report(list(parts)))
    sys.stdout.flush()
    os._exit(0)                                           # not wait for a tool that is still busy


if __name__ == "__main__":
    main(sys.argv[1:])
