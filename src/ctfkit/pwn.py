"""Programs to break into: how one is started here, and what too much input or a %p does to it. All of it is measured by running
the program, nothing is guessed. The offsets need gdb.

    from ctfkit import pwn
    print(pwn.facts("./chal"))          # how to start it, its protections, what overflows after how many bytes, format strings
"""
import os
import random
import re
import select
import shutil
import signal
import struct
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

MACHINE = {3: "x86", 62: "x86-64", 40: "ARM", 183: "ARM64", 8: "MIPS", 243: "RISC-V", 21: "PowerPC64"}
QEMU = {"ARM": "arm", "ARM64": "aarch64", "MIPS": "mips", "RISC-V": "riscv64", "PowerPC64": "ppc64le"}
BROKEN = re.compile(r"error while loading shared|version `\w+' not found|cannot execute|No such file|Exec format|not found \(required")
# What is typed before the long line, to get to it: nothing, a menu entry, a name
BEFORE = ([], ["1"], ["2"], ["3"], ["a"], ["1", "1"], ["2", "1"], ["a", "a"])


def elf(path):
    """What the headers of a program say, or None when it is not one: bits, arch, run (an executable, not a library), loader, needs,
    pie, nx, canary, relro, static, stripped."""
    with open(path, "rb") as fh:
        d = fh.read()
    if d[:4] != b"\x7fELF" or len(d) < 64:
        return None
    big, end = d[4] == 2, "<" if d[5] == 1 else ">"
    kind, machine = struct.unpack_from(end + "HH", d, 16)
    table, (size, count) = struct.unpack_from(end + "Q", d, 32)[0] if big else struct.unpack_from(end + "I", d, 28)[0], struct.unpack_from(end + "HH", d, 54 if big else 42)
    out = dict(bits=64 if big else 32, arch=MACHINE.get(machine, f"machine {machine}"), pie=kind == 3, loader="", needs=[], nx=False, relro="none",
               canary=b"__stack_chk_fail" in d, stripped=b".symtab\0" not in d, static=True, run=kind == 2)
    maps, dyn = [], b""
    for i in range(min(count, 64)):
        at = table + i * size
        if at + size > len(d):
            break
        if big:
            what, flags, off, addr, _, length = struct.unpack_from(end + "IIQQQQ", d, at)
        else:
            what, off, addr, _, length, _, flags = struct.unpack_from(end + "7I", d, at)
        if what == 1:
            maps.append((addr, off, length))
        elif what == 2:
            dyn, out["static"] = d[off:off + length], False
        elif what == 3:
            out["loader"], out["run"], out["static"] = d[off:off + length].split(b"\0")[0].decode("latin-1"), True, False
        elif what == 0x6474e551:
            out["nx"] = not flags & 1
        elif what == 0x6474e552:
            out["relro"] = "partial"
    unit, tags = "QQ" if big else "II", []
    for at in range(0, len(dyn) - struct.calcsize(unit) + 1, struct.calcsize(unit)):
        tags.append(struct.unpack_from(end + unit, dyn, at))
    if any(t == 24 or t == 30 and v & 8 or t == 0x6ffffffb and v & 1 for t, v in tags) and out["relro"] == "partial":
        out["relro"] = "full"
    if any(t == 0x6ffffffb and v & 0x08000000 for t, v in tags):          # a static program that moves (static-pie)
        out["run"] = True
    names = next((off + v - addr for t, v in tags if t == 5 for addr, off, n in maps if addr <= v < addr + n), None)
    if names is not None:
        out["needs"] = [d[names + v:d.index(b"\0", names + v)].decode("latin-1") for t, v in tags if t == 1]
    return out


def _near(path, root="."):
    """Every file handed out, those closest to the program first."""
    home, out = os.path.dirname(os.path.abspath(path)), []
    for top in dict.fromkeys((home, os.path.abspath(root))):
        for d, dirs, names in os.walk(top):
            dirs[:] = sorted(x for x in dirs if x not in (".git", "node_modules", "libs"))[:40]
            out += [os.path.join(d, n) for n in sorted(names)[:200]]
            if len(out) > 4000 or d.count("/") - top.count("/") > 4:
                break
    return list(dict.fromkeys(out))


def start(path, keep="found"):
    """How this program is started: {"cmd": [...], "cwd": folder, "say": the same for a shell, "note": what was needed for it}, or None when
    it is a library. Challenges ship their own loader and libc, often not where the program looks for them; then a copy that finds
    them is made in `keep` (the code is the same)."""
    path = os.path.abspath(path)
    e, home, name = elf(path), os.path.dirname(path), os.path.basename(path)
    if not e or not e["run"] or re.search(r"\.so(\.|$)", name):
        return None
    if not os.access(path, os.X_OK):
        os.chmod(path, os.stat(path).st_mode | 0o111)
    out = dict(cmd=["./" + name], cwd=home, note="", elf=e)
    if e["arch"] not in ("x86", "x86-64"):
        q = shutil.which("qemu-" + QEMU.get(e["arch"], "none"))
        out["cmd"] = [q, "./" + name] if q else []
        out["note"] = f"It is for {e['arch']}" + ("" if q else ", and this computer has no qemu-user to run it")
    elif e["loader"]:
        there = os.path.exists(os.path.join(home, e["loader"]))
        ours = there and os.path.isabs(e["loader"])
        files = [f for f in _near(path) if ".so" in os.path.basename(f)]
        loader = next((f for f in files if re.match(r"ld[-.]", os.path.basename(f)) and (elf(f) or {}).get("bits") == e["bits"]), None)
        libc = next((f for f in files if re.match(r"libc[-.]", os.path.basename(f)) and (elf(f) or {}).get("bits") == e["bits"]), None)
        if loader and (libc or not there) and (ours or not there):
            libs = os.path.abspath(os.path.join(keep, "libs"))
            os.makedirs(libs, exist_ok=True)
            for f in files:                               # libc-2.31.so goes by libc.so.6, libpthread-2.31.so by libpthread.so.0
                base = os.path.basename(f)
                shutil.copy2(f, os.path.join(libs, base))
                stem = re.match(r"(lib[a-z_+]+?)(?:-[\d.]+)?\.so", base)
                for want in e["needs"]:
                    if stem and want.startswith(stem[1] + ".so") and not os.path.exists(os.path.join(libs, want)):
                        shutil.copy2(f, os.path.join(libs, want))
            ld = os.path.join(libs, os.path.basename(loader))
            os.chmod(ld, 0o755)
            twin = os.path.abspath(os.path.join(keep, name + ".run"))
            made = shutil.which("patchelf") and subprocess.run(["patchelf", "--set-interpreter", ld, "--set-rpath", libs, "--output", twin, path],
                                                               capture_output=True).returncode == 0
            out["cmd"] = [twin] if made else [ld, "--library-path", libs, "./" + name]
            out["note"] = ("It looks for its loader where there is none. " if not there else "") + \
                ("This copy is the same program and uses the loader and libc that were handed out" if made else "This uses the loader and libc that were handed out")
        elif not there:
            out["note"] = f"Its loader {e['loader']} is not here, and none was handed out"
        elif libc:
            out["note"] = "A libc was handed out without its loader: here it runs with this computer's libc, so take offsets from the file, not from a run"
    out["say"] = " ".join(out["cmd"]) if not out["cmd"] or out["cmd"][0][0] == "/" else f"cd {home} && " + " ".join(out["cmd"])
    if out["cmd"] and out["cmd"][0][0] == "/" and home != os.getcwd():
        out["say"] = f"cd {home} && " + out["say"]
    return out


def talk(cmd, cwd, lines, secs=3.0, quiet=0.06, last=b"\n"):
    """Starts a program, types the lines one after the other as somebody would, and returns (everything it wrote, exit code)."""
    p = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    out, end, fd = b"", time.time() + secs, p.stdout.fileno()

    def hear(first, more):
        """Reads until it has been silent for `more` seconds; the first word may take `first`."""
        nonlocal out
        wait = first
        while time.time() < end and len(out) < 400_000:
            if not select.select([fd], [], [], min(wait, max(0, end - time.time())))[0]:
                return True
            got = os.read(fd, 65536)
            if not got:
                return False
            out, wait = out + got, more
        return True
    try:
        up = hear(0.5, quiet)
        for i, line in enumerate(lines):
            if not up or p.poll() is not None:
                break
            line = line if isinstance(line, bytes) else line.encode("latin-1")
            try:
                p.stdin.write(line + (last if i == len(lines) - 1 else b"\n"))
                p.stdin.flush()
            except OSError:
                break
            up = hear(0.25, quiet)
        try:
            p.stdin.close()
        except OSError:
            pass
        hear(max(0.1, min(1.5, end - time.time())), 0.4)
        try:
            p.wait(max(0.05, min(0.3, end - time.time())))
        except subprocess.TimeoutExpired:
            pass
    finally:
        code = p.poll()
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        p.wait()
        p.stdout.close()
    return out, code


def pattern(n=1600):
    """Letters in which every four in a row come only once, so that four of them tell where they were."""
    r = random.Random(7)
    while True:
        s = "".join(r.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(n))
        if len({s[i:i + 4] for i in range(n - 3)}) == n - 3:
            return s


def _debugged(s, before, text, secs=6.0):
    """What gdb sees when the program is given `text`: the signal, and what of the text lies where it goes next."""
    wide = s["elf"]["bits"] == 64
    slot, frame = ("x/gx $rsp", "x/gx $rbp-8") if wide else ("x/wx $esp", "x/wx $ebp-0xc")
    cmd = ["gdb", "-nx", "-q", "-batch", "-ex", "set startup-with-shell off", "-ex", "set breakpoint pending on", "-ex", "set debuginfod enabled off",
           "-ex", "break __stack_chk_fail", "-ex", "run", "-ex", "echo \\n@pc ", "-ex", "p/x $pc", "-ex", "echo \\n@slot ", "-ex", slot,
           "-ex", "echo \\n@frame ", "-ex", frame, "-ex", "echo \\n@where ", "-ex", "info symbol $pc", "--args", *s["cmd"]]
    out, _ = talk(cmd, s["cwd"], [*before, text], secs, 0.12)
    out = out.decode("latin-1")

    def at(mark):
        m = re.search(rf"@{mark}[^\n]*?(0x[0-9a-f]+)[ \t]*(?:\n|$)", out)
        return text.find(int(m[1], 16).to_bytes(8 if wide else 4, "little").decode("latin-1")) if m and int(m[1], 16) >> (64 if wide else 32) == 0 else -1
    if "__stack_chk_fail" in out.split("@pc")[-1] or re.search(r"Breakpoint 1, .*__stack_chk_fail", out):
        return "canary", at("frame")
    if "SIGSEGV" in out or "SIGBUS" in out or "SIGILL" in out:
        pc = at("pc")
        return "return", pc if pc >= 0 else at("slot")
    return "", -1


def overflows(s):
    """[(what was typed before, "return" or "canary", offset)]: where too much input reaches the return address, or the canary before it."""
    if not shutil.which("gdb") or not s["cmd"]:
        return []
    text = pattern()

    def one(before):
        _, code = talk(s["cmd"], s["cwd"], [*before, text])
        if code not in (-signal.SIGSEGV, -signal.SIGABRT, -signal.SIGBUS, -signal.SIGILL):
            return None
        what, at = _debugged(s, before, text)
        return before, what or "return", at               # no canary and no crash in gdb: the program noticed it itself and gave up
    with ThreadPoolExecutor(4) as pool:
        found = [r for r in pool.map(one, BEFORE) if r]
        for i, (before, what, at) in enumerate(found[:2]):
            if at >= 0:
                continue
            # so much of it spoils something else first: less may reach the return alone, or a zero byte that ends the text early for
            # whatever counts its length
            for note, line in (("", text), (" when it starts with a zero byte", text[0] + "\0" + text[2:])):
                hit = next(((w, k) for w, k in pool.map(lambda n: _debugged(s, before, line[:n]), range(32, 1056, 32)) if k >= 0), None)
                if hit:
                    found[i] = (before, hit[0] + note, hit[1])
                    break
        return found


def formats(s):
    """[(what was typed before, offset of your own text or 0, {offset: value})]: where a line is used as a format string."""
    if not s["cmd"]:
        return []
    wide = s["elf"]["bits"] == 64
    mine = "0x" + "41" * (8 if wide else 4)

    def one(before):
        out, _ = talk(s["cmd"], s["cwd"], [*before, "%p.%p.%p."])
        return before if re.search(rb"(?:0x[0-9a-f]+|\(nil\))\.(?:0x[0-9a-f]+|\(nil\))\.(?:0x[0-9a-f]+|\(nil\))\.", out) else None

    def slot(before, k, lead):
        out, _ = talk(s["cmd"], s["cwd"], [*before, f"{lead}%{k}$p"], quiet=0.04)
        m = re.search(rb"A{4,}(0x[0-9a-f]+|\(nil\))", out)
        return k, m[1].decode() if m else ""
    with ThreadPoolExecutor(8) as pool:
        hits = [b for b in pool.map(one, BEFORE) if b is not None][:2]
        found = []
        for before in hits:
            seen = dict(pool.map(lambda k: slot(before, k, "A" * (8 if wide else 4)), range(1, 41)))
            again = dict(pool.map(lambda k: slot(before, k, "A" * (8 if wide else 4)), range(1, 41)))
            own = next((k for k, v in seen.items() if v == mine), 0)
            kinds = {}
            for k, v in seen.items():
                w = again.get(k, "")
                if re.fullmatch(r"0x[0-9a-f]{13,14}00" if wide else r"0x[0-9a-f]{5,6}00", v) and v != w:
                    kinds.setdefault("the canary", []).append(k)
                elif wide and re.fullmatch(r"0x5[56][0-9a-f]{10}", v):
                    kinds.setdefault("addresses in the program", []).append(k)
                elif wide and re.fullmatch(r"0x7ff[c-f][0-9a-f]{8}", v):
                    kinds.setdefault("addresses on the stack", []).append(k)
                elif wide and re.fullmatch(r"0x7[0-9a-f]{11}", v):
                    kinds.setdefault("addresses in the libraries", []).append(k)
            found.append((before, own, kinds))
    return found


def _after(before):
    return " (after typing " + ", then ".join(repr(b) for b in before) + ")" if before else ""


def facts(path, keep="found", secs=14):
    """All of it in a few lines of text, or "" for a library. Takes a few seconds. The program runs in a copy of its folder, so what it
    writes or deletes there is not missed."""
    s = start(path, keep)
    if not s:
        return ""
    home, until = s["cwd"], time.time() + secs
    with tempfile.TemporaryDirectory() as d:
        if sum(os.path.getsize(f) for f in _near(path, home) if os.path.isfile(f)) < 80_000_000:
            s["cwd"] = shutil.copytree(home, os.path.join(d, "run"), symlinks=True, ignore=shutil.ignore_patterns(".git", "node_modules", "found"))
        return _facts(s, until)


def _facts(s, until):
    e = s["elf"]
    out = [f"{e['bits']} bit {e['arch']}, " + ", ".join((
        "PIE" if e["pie"] else "no PIE: its addresses are fixed", "canary" if e["canary"] else "no canary", "NX" if e["nx"] else "NX is off: the stack can be executed",
        f"{e['relro']} RELRO", *(["static"] if e["static"] else []), "stripped" if e["stripped"] else "with symbols"))]
    if not s["cmd"]:
        return "\n".join(out + [s["note"] + "."])
    try:
        said, code = talk(s["cmd"], s["cwd"], [], 1.5)
    except OSError as err:
        said, code = str(err).encode(), 127
    said = said.decode("utf-8", "replace").strip()
    if code in (126, 127) or BROKEN.search(said[:2000]):
        return "\n".join(out + [f"It does not start here: {said[:300] or 'the loader or a library is missing'}. {s['note']}".strip()])
    out.append(f"Start it with: {s['say']}" + (f"\n({s['note']}.)" if s["note"] else ""))
    said = [" ".join(re.sub(r"\x1b\[[\d;]*[A-Za-z]|[^\x20-\x7e]", " ", ln).split()) for ln in said.splitlines()]        # no colours, no pictures
    said = [ln for ln in said if re.search(r"[A-Za-z]{2}|\d", ln)]
    if said:
        out.append("It says: " + " / ".join(said)[:400])
    if not said and code is None:                         # it waits for something else than a line, or serves a port
        return "\n".join(out)
    for before, what, at in _once(overflows(s) if time.time() < until - 6 else []):
        what, _, zero = what.partition(" ")
        zero = zero and " (the line has to have a zero byte near its start: something counts its length)"
        out.append(f"Too much input{_after(before)} " + (
            f"overwrites the return address, which lies {at} bytes after the start of your line{zero}." if what == "return" and at >= 0 else
            f"overwrites the canary, which lies {at} bytes after the start of your line{zero}, with the return address behind it." if what == "canary" and at >= 0 else
            "overwrites the canary." if what == "canary" else "crashes it, but not at a return: look at where in gdb."))
    for before, own, kinds in _once(formats(s) if time.time() < until - 4 else []):
        out.append(f"What you type{_after(before)} is used as a format string." + (f" Your own text is at %{own}$p." if own else "")
                   + "".join(f" {w[0].upper() + w[1:]}: " + ", ".join(f"%{k}$p" for k in ks[:4]) + "." for w, ks in kinds.items()))
    return "\n".join(out)


def _once(rows):
    """The same finding after another menu entry is not news: the shortest way to each is kept."""
    seen, out = set(), []
    for r in rows:
        key = repr(r[1:])
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out[:3]
