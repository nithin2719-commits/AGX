#!/usr/bin/env python3
"""The first minute of a CTF solve, without a model: well-known weaknesses that a program finds faster than any model.

It runs inside the solver's sandbox on the challenge's files and prints one JSON line per finding:
    {"how": "repeating-key XOR, key 'lemon'", "text": "...", "sure": true}
Text ciphers, repeating-key XOR, textbook RSA mistakes, hidden data in pictures and sound, and network captures.

  ctfquick.py [--prefix flag] [--desc FILE] file ...
"""
import base64
import binascii
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time

T0, LIMIT = time.time(), 70
getattr(sys, "set_int_max_str_digits", int)(0)             # RSA numbers may have more than Python's 4300 digits
PREFIX = r"(?:flag|ctf|[a-z0-9_]{2,20}ctf|htb|thm|pico[a-z]*|key|secret)"
SEEN = set()


def left():
    return LIMIT - (time.time() - T0)


def flag_in(text):
    # what is allowed, not what is not: ignoring case, a negated range up to \uffff also throws out i, k and s
    m = re.search(r"(?i)\b" + PREFIX + r"\{[!-z|~]{3,200}\}", text)
    return m.group(0) if m else ""


def readable(data):
    """How much of it is ordinary text, 0 to 1."""
    if not data:
        return 0.0
    return sum(32 <= b < 127 or b in (9, 10, 13) for b in data) / len(data)


SURE = []


def found(how, text, sure=False, plain=False):
    """plain=True: the flag was just lying in scanned data (a stream, metadata), so it may be a planted
    decoy -- report it but never as sure. A flag a transform recovered (decrypt, decode, carve) is trusted."""
    if isinstance(text, (bytes, bytearray)):
        text = bytes(text).decode("utf-8", "replace")
    key = (how.split(",")[0], text[:200])
    conf = (sure or flag_in(text)) and not plain
    if key not in SEEN and text.strip():
        SEEN.add(key)
        if conf:
            SURE.append(how)
        print(json.dumps({"how": how, "text": text[:4000], "sure": bool(conf)}), flush=True)
    return bool(flag_in(text))


# ------------------------------------------------------------------ bytes hidden in text
def blobs(data):
    """The file itself, and every long run of hex, base64, base32, binary or decimal codes in it, decoded."""
    out = [("", data)]
    text = data.decode("latin-1")
    if readable(data) < 0.9:
        return out
    for m in re.finditer(r"(?:0x)?((?:[0-9a-fA-F]{2}[\s:,]*(?:0x)?){12,})", text):
        h = re.sub(r"0x|[^0-9a-fA-F]", "", m.group(1))
        if len(h) % 2 == 0 and (re.search("[a-fA-F]", h) or readable(bytes.fromhex(h)) > 0.95):     # a long number is not hex
            out.append(("hex", bytes.fromhex(h)))
    for m in re.finditer(r"[A-Za-z0-9+/_-]{16,}={0,2}", re.sub(r"(?<=[A-Za-z0-9+/])\n(?=[A-Za-z0-9+/])", "", text)):
        s = m.group(0).replace("-", "+").replace("_", "/").rstrip("=")
        if re.fullmatch(r"[0-9a-f]+|[0-9A-F]+", s):
            continue
        try:
            out.append(("base64", base64.b64decode(s + "=" * (-len(s) % 4))))
        except (binascii.Error, ValueError):
            pass
    for m in re.finditer(r"\b[A-Z2-7]{16,}={0,6}(?![A-Za-z0-9])", text):
        s = m.group(0).rstrip("=")
        try:
            out.append(("base32", base64.b32decode(s + "=" * (-len(s) % 8))))
        except (binascii.Error, ValueError):
            pass
    for m in re.finditer(r"(?:[01]{8}\s*){6,}", text):
        b = re.sub(r"\s", "", m.group(0))
        out.append(("binary", bytes(int(b[i:i + 8], 2) for i in range(0, len(b) - 7, 8))))
    for m in re.finditer(r"(?:\b\d{1,3}\b[\s,;]+){8,}\d{1,3}", text):
        v = [int(x) for x in re.findall(r"\d+", m.group(0))]
        if max(v) < 256:
            out.append(("decimal codes", bytes(v)))
    uniq, keep = set(), []
    for how, b in out:
        if len(b) >= 8 and b not in uniq:
            uniq.add(b)
            keep.append((how, b))
    return keep[:40]


def peel(how, data, depth=0):
    """Layers of encoding on top of each other."""
    if depth > 8 or left() < 5:
        return
    if depth and (flag_in(data.decode("latin-1")) or readable(data) > 0.97 and len(data) > 12 and len(COMMON.findall(data.decode("latin-1"))) > 1):
        found(how, data)
    for h, b in blobs(data)[1:]:
        if b != data:
            peel(f"{how} + {h}" if how else h, b, depth + 1)


# ------------------------------------------------------------------ text ciphers
ENGLISH = {" ": 18, "e": 10.3, "t": 7.5, "a": 6.5, "o": 6.2, "n": 5.7, "i": 5.7, "s": 5.3, "r": 5, "h": 5, "l": 3.3, "d": 3.3,
           "u": 2.3, "c": 2.2, "m": 2, "f": 2, "w": 1.7, "g": 1.6, "p": 1.5, "y": 1.4, "b": 1.3, "v": .8, "k": .6, "x": .1,
           "j": .1, "q": .1, "z": .1}
COMMON = re.compile(r"(?i)\b(the|and|you|that|for|this|with|flag|your|have|are|was|not|key|secret|message)\b")


def english(text):
    """Average letter score: about 5 and more for English, about 2 for noise."""
    return sum(ENGLISH.get(c, 0 if c.isalpha() else -.4) for c in text.lower()) / max(1, len(text))


# How surprising a letter is after another in English: rows and columns are space, a to z; -ln(p) * 5 written as 0-9A-Za-z.
# Counted over 47 million letters of prose. It tells a right key from one that merely has the right letters.
PAIRS = (
    "zBHEHIGMMDXTIHIDFXHE9JNFaKbCbIFIdQJjIZNCG9pJWBE9LLSXJjJFUVV8ZeiEGj8PYFUpGKO9bkjBg"
    "HBhKb8dfBGqIGZg7VYJUBHeSmUs4HXZJ8bUd9bgPYZFYeOKZIVVlRv5IVGDKMQXOihKKCWMPACJbNRKOm"
    "6HkZcEGgq9quNfg8fqDTFHnonJv5FdYb9ZNCEuoLSGLPvALSHgepXeBAgag4mtpBxpZXVDerOVHRqhsSp"
    "RKHCJHFIpalUFI8BNcJABWIuTuQMGcVV2VYdNjbbYXBJVaKXASYvfp4IWZW6UTZDmeQaHSWibBRQkVyYi"
    "9DZYH9QYh8yZBaYEUlWJIGSWnDi98JaX8bfmCjjUGUCCjhFXHWdkYw7HhHAEMBeKcSNUOEUlcBAMNijIh"
    "BTNLHRCKZRZUJF8OGo9JFCJJXXmGAXTSAaaMGweBVaCFm8PEEackFzGWYYUXadUagmKVZbXhRHI1VaXgm"
    "8CVJL8QNgCsHQGNCQlKGHMOSrJs4LhLb9TiIExTRUYEIcbFBGfUqOs8GjRcBXj6AznQagCSyGHMNpLjLl"
    "BKGFIHSLqItgDGBSJzAA9leoWkZLAfce2hdm9zldYbJayaYeRfqlVzCAgdcDZe97whQfJ8awIKegqdkcz"
    "ABaAU9VkSDvdZPfWAjZR9YXbRLc2RYZdNhdlJpnRQP8KsHHMflYqfZE9XVX3RUaCsdNRbHanaLXQcXkQG"
)
_DIGITS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
PAIR = [[_DIGITS.index(PAIRS[27 * a + b]) / 5 for b in range(27)] for a in range(27)]


def _kind(b):
    return b - 96 if 97 <= b <= 122 else b - 64 if 65 <= b <= 90 else 0


def _alone(b):
    """What a byte costs by itself, besides the pair it makes."""
    if b == 32 or 97 <= b <= 122:
        return 0.0
    return 2.0 if 65 <= b <= 90 else 2.6 if b in b".,\n" else 3.2 if 48 <= b <= 57 or b in b"-'_:{}/\"!?()" else 4.5 if 32 <= b < 127 or b in (9, 13) else 16.0


COST = [[(2.0 if not _kind(a) and not _kind(b) else PAIR[_kind(a)][_kind(b)]) + _alone(b) + (1.6 if 97 <= a <= 122 and 65 <= b <= 90 else 0)
         for b in range(256)] for a in range(256)]


def surprise(data):
    """Average cost of a text's bytes: under 3.2 for English, over 6 for a wrong key."""
    return sum(COST[a][b] for a, b in zip(b" " + data, data)) / max(1, len(data))


def best_ring(costs, alone):
    """The cheapest choice for every key position at once. costs[i][a][b]: position i takes its choice a, the next one b;
    alone[i][a]: what a costs by itself. The last position is followed by the first."""
    n = len(costs)
    if n == 1:
        c, a = min((costs[0][a][a] + alone[0][a], a) for a in range(len(alone[0])))
        return c, [a]
    top = None
    for first in range(len(alone[0])):
        row, back = [costs[0][first][b] + alone[1][b] for b in range(len(alone[1]))], []
        for i in range(1, n - 1):
            step = [min((row[a] + costs[i][a][b], a) for a in range(len(row))) for b in range(len(alone[i + 1]))]
            back.append([a for _, a in step])
            row = [c + alone[i + 1][b] for b, (c, _) in enumerate(step)]
        c, a = min((row[a] + costs[n - 1][a][first], a) for a in range(len(row)))
        if top is None or c + alone[0][first] < top[0]:
            path = [a]
            for b in reversed(back):
                path.append(b[path[-1]])
            top = (c + alone[0][first], [first] + path[::-1])
    return top


def period(key):
    """"lemonlemon" is "lemon"."""
    return next(key[:n] for n in range(1, len(key) + 1) if len(key) % n == 0 and key == key[:n] * (len(key) // n))


def shift(text, k):
    return "".join(chr((ord(c) - 65 + k) % 26 + 65) if "A" <= c <= "Z" else chr((ord(c) - 97 + k) % 26 + 97) if "a" <= c <= "z" else c
                   for c in text)


def vigenere(text, key):
    out, i = [], 0
    for c in text:
        if c.isascii() and c.isalpha():
            b = 65 if c.isupper() else 97
            out.append(chr((ord(c) - b - (ord(key[i % len(key)]) - 97)) % 26 + b))
            i += 1
        else:
            out.append(c)
    return "".join(out)


def ciphers(text):
    text = text.strip()
    if not 8 <= len(text) <= 20000 or not any(c.isalpha() for c in text):
        return
    was = bool(flag_in(text))
    tries = [(f"Caesar shift {26 - k}", shift(text, k)) for k in range(1, 26)]
    tries.append(("ROT47", "".join(chr(33 + (ord(c) + 14) % 94) if "!" <= c <= "~" else c for c in text)))
    tries.append(("Atbash", "".join(chr(155 - ord(c)) if "A" <= c <= "Z" else chr(219 - ord(c)) if "a" <= c <= "z" else c for c in text)))
    tries.append(("reversed", text[::-1]))
    tries += [(f"reversed, Caesar shift {26 - k}", shift(text[::-1], k)) for k in range(1, 26)]
    for a in (3, 5, 7, 9, 11, 15, 17, 19, 21, 23, 25):
        inv = pow(a, -1, 26)
        for b in range(26):
            tries.append((f"affine a={a} b={b}", "".join(
                chr((ord(c) - 65 - b) * inv % 26 + 65) if "A" <= c <= "Z" else chr((ord(c) - 97 - b) * inv % 26 + 97) if "a" <= c <= "z" else c
                for c in text)))
    if len(text) < 2000:
        for rails in range(2, 13):
            order = sorted(range(len(text)), key=lambda i: (min(i % (2 * rails - 2), 2 * rails - 2 - i % (2 * rails - 2)), i))
            plain = [""] * len(text)
            for i, at in enumerate(order):
                plain[at] = text[i]
            tries.append((f"rail fence, {rails} rails", "".join(plain)))
    plain = lambda t: surprise(t.encode("latin-1", "replace"))      # by pairs: reversed text has the right letters too
    base = plain(text)
    for how, t in tries:
        if flag_in(t) and not was or len(text) > 25 and english(t) > 4.6 and len(COMMON.findall(t)) >= 2 and plain(t) < min(3.5, base - .3):
            found(how, t)
    # Vigenere: the letters before { must become a known word, or the whole must read like English
    letters = [c for c in text.lower() if "a" <= c <= "z"]
    m = re.search(r"([A-Za-z]{3,12})\{", text)
    if m:
        at = sum(c.isascii() and c.isalpha() for c in text[:m.start()])
        for word in ("flag", "ctf", "picoctf"):
            if len(m.group(1)) != len(word):
                continue
            part = [(ord(c.lower()) - ord(w)) % 26 for c, w in zip(m.group(1), word)]
            for n in range(1, len(word) + 1):
                key = {}
                if all(key.setdefault((at + i) % n, k) == k for i, k in enumerate(part)) and any(part):
                    k = "".join(chr(97 + key[i]) for i in range(n))
                    t = vigenere(text, k)
                    # nothing but a flag cannot be checked further; with other words around, those must be words too
                    if len(letters) < 26 or surprise(t.encode("latin-1", "replace")) < 3.6 and len(COMMON.findall(t)) > 1:
                        if found(f"Vigenere, key '{k}'", t) and len(letters) >= 26:
                            return
    if len(letters) >= 60:
        best = max((vigenere_key(text, n) for n in range(2, min(25, len(letters) // 6))), default=None)
        if best:
            key = period(best[1])
            t = vigenere(text, key)
            if key.strip("a") and (len(COMMON.findall(t)) >= 3 or flag_in(t) and not was):
                if surprise(t.encode("latin-1", "replace")) < 3.6:
                    found(f"Vigenere, key '{key}'", t)
                    return


def vigenere_key(text, n):
    """(how well the best key of this length explains the text, the key)"""
    where, code = [], []                               # for each letter: its place in the text, its number
    for at, c in enumerate(text[:2400].lower()):
        if "a" <= c <= "z":
            where.append(at)
            code.append(ord(c) - 97)
    freq = [ENGLISH[chr(97 + i)] for i in range(26)]
    picks, alone = [], []
    for i in range(n):
        col = code[i::n]
        counts = [col.count(x) for x in range(26)]
        ks = sorted(range(26), key=lambda k: -sum(counts[(j + k) % 26] * math.log(freq[j]) for j in range(26)))[:9]
        picks.append(ks)
        one = [0.0] * len(ks)
        for j in range(i, len(code), n):
            before = where[j] == 0 or j == 0 or where[j - 1] != where[j] - 1
            after = j + 1 == len(code) or where[j + 1] != where[j] + 1
            if before or after:
                for a, k in enumerate(ks):
                    x = (code[j] - k) % 26 + 1
                    one[a] += (PAIR[0][x] if before else 0) + (PAIR[x][0] if after else 0)
        alone.append(one)
    costs = []
    for i in range(n):
        ka, kb = picks[i], picks[(i + 1) % n]
        pairs = [(code[j], code[j + 1]) for j in range(i, len(code) - 1, n) if where[j + 1] == where[j] + 1]
        costs.append([[sum(PAIR[(x - a) % 26 + 1][(y - b) % 26 + 1] for x, y in pairs) for b in kb] for a in ka])
    cost, path = best_ring(costs, alone)
    return -(cost + 3.26 * n), "".join(chr(97 + picks[i][a]) for i, a in enumerate(path))


def substitution(text):
    """Every letter replaced by another one, always the same: swap pairs of letters while the text gets more like English."""
    import random
    text, rnd = text.strip(), random.Random(7)
    words = re.findall(r"[A-Za-z']+", text)
    if flag_in(text) or len(words) * 9 < len(text) or sum(map(len, words)) < .7 * len(text) or \
            surprise(text.lower().encode("latin-1", "replace")) < 3.4:
        return                                         # not laid out like prose, or already plain
    codes = [ord(c) - 96 if "a" <= c <= "z" else 0 for c in text.lower()[:4000]]
    if sum(map(bool, codes)) < 120:
        return
    count = [[0] * 27 for _ in range(27)]
    for a, b in zip([0] + codes, codes + [0]):
        if a or b:
            count[a][b] += 1
    use = sorted(range(1, 27), key=lambda a: -sum(count[a]))
    order = [ord(c) - 96 for c in sorted("abcdefghijklmnopqrstuvwxyz", key=lambda c: -ENGLISH[c])]

    def part(key, a, b):                               # everything the two letters take part in
        s = 0.0
        for x in range(27):
            for y in (a, b):
                s += count[y][x] * PAIR[key[y]][key[x]] + (count[x][y] * PAIR[key[x]][key[y]] if x not in (a, b) else 0)
        return s
    best, end = None, time.time() + min(9, max(0, left() - 45))
    while time.time() < end:
        key = [0] * 27
        for a, b in zip(use, order):
            key[a] = b
        if best:
            for _ in range(rnd.randint(3, 9)):
                a, b = rnd.sample(range(1, 27), 2)
                key[a], key[b] = key[b], key[a]
            if rnd.random() < .6:
                key = best[1][:]
                for _ in range(rnd.randint(2, 5)):
                    a, b = rnd.sample(range(1, 27), 2)
                    key[a], key[b] = key[b], key[a]
        moved = True
        while moved:
            moved = False
            for i in range(26):
                for j in range(i + 1, 26):
                    a, b = use[i], use[j]
                    was = part(key, a, b)
                    key[a], key[b] = key[b], key[a]
                    if part(key, a, b) < was - 1e-6:
                        moved = True
                    else:
                        key[a], key[b] = key[b], key[a]
        cost = sum(count[a][b] * PAIR[key[a]][key[b]] for a in range(27) for b in range(27))
        if best is None or cost < best[0] - 1e-6:
            best = (cost, key[:])
    if best:
        t = "".join(chr(best[1][ord(c) - 96] + 96) if "a" <= c <= "z" else chr(best[1][ord(c) - 64] + 64) if "A" <= c <= "Z" else c for c in text)
        if len(COMMON.findall(t)) >= 4 and surprise(t.lower().encode("latin-1", "replace")) < 3.2:
            found("letters replaced by other letters (rare ones may still be mixed up)", t, sure=False)


# ------------------------------------------------------------------ XOR
def xor(data, key):
    return bytes(b ^ key[i % len(key)] for i, b in enumerate(data))


def xor_key(part, n):
    """(how well the best key of this length explains the bytes, the key)"""
    picks, alone = [], []
    for i in range(n):
        col = part[i::n]
        ks = sorted(range(256), key=lambda k: sum(BYTE[b ^ k] for b in col))[:7]
        ks += [k ^ 32 for k in ks[:3] if k ^ 32 not in ks]      # the same letters in the other case
        picks.append(ks)
        alone.append([0.0] * len(ks))
    costs = []
    for i in range(n):
        pairs = [(part[j], part[j + 1]) for j in range(i, len(part) - 1, n)]
        costs.append([[sum(COST[x ^ a][y ^ b] for x, y in pairs) for b in picks[(i + 1) % n]] for a in picks[i]])
    cost, path = best_ring(costs, alone)
    return -(cost + 5.55 * n), bytes(picks[i][a] for i, a in enumerate(path))


BYTE = [1.6 if b == 32 else _alone(b) - math.log(max(ENGLISH.get(chr(b).lower(), 4) / 100, .001)) for b in range(256)]


def xors(how, data):
    if len(data) < 12 or len(data) > 400_000 or readable(data) > 0.97 and flag_in(data.decode("latin-1")):
        return
    where = f" of the {how} data" if how else ""
    # a known beginning: the flag's own word, or a file's first bytes
    good = []
    for word in (b"flag{", b"FLAG{", b"ctf{", b"CTF{", b"picoCTF{", b"HTB{", b"THM{"):
        for at in range(min(len(data) - len(word), 4000)):
            part = bytes(a ^ b for a, b in zip(data[at:], word))
            for n in range(1, len(word) + 1):
                if any(part[i] != part[i % n] for i in range(len(word))) or not any(part[:n]):
                    continue
                key = bytes(part[(i - at) % n] for i in range(n))
                t = xor(data, key)
                if readable(t[max(0, at - 60):at + 60]) > 0.97 and flag_in(t.decode("latin-1")):
                    good.append((surprise(t[:3000]), key))
                    break
    if good and (min(good)[0] < 3.6 or len(data) < 60):
        key = min(good)[1]
        found(f"XOR{where}, key {key!r}"[0:200], xor(data, key))
        return
    for magic, name in ((b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR", "PNG"), (b"PK\x03\x04\x14\x00\x00\x00", "ZIP"), (b"%PDF-1.", "PDF"), (b"\x7fELF\x02\x01\x01\x00", "ELF")):
        part = bytes(a ^ b for a, b in zip(data, magic))
        for n in range(1, len(magic) // 2 + 1):
            if any(part[:n]) and all(part[i] == part[i % n] for i in range(len(part))) and len(part) == len(magic):
                with open(f"quick_{name.lower()}", "wb") as fh:
                    fh.write(xor(data, part[:n]))
                found(f"XOR{where}, key {part[:n]!r}", f"it is a {name} file: saved as quick_{name.lower()}", True)
                return
    # otherwise: the key that makes it read like English
    part, best = data[:1200], []
    for n in range(1, min(41, len(part) // 6 + 1)):
        best.append(xor_key(part, n))
        if left() < 25:
            break
    if best:
        key = period(max(best)[1])
        t = xor(data, key)
        if any(key) and readable(t) > 0.97 and (len(COMMON.findall(t.decode("latin-1"))) >= 3 or flag_in(t.decode("latin-1"))):
            found(f"XOR{where}, key {key!r}", t)


# ------------------------------------------------------------------ RSA
def root(x, n):
    """The integer n-th root, rounded down."""
    if x < 2:
        return x
    r = 1 << -(-x.bit_length() // n)
    while True:
        y = ((n - 1) * r + x // r ** (n - 1)) // n
        if y >= r:
            return r
        r = y


def message(m):
    b = m.to_bytes((m.bit_length() + 7) // 8, "big") if m > 0 else b""
    if b[:1] == b"\x02" and b"\x00" in b:                     # PKCS#1 v1.5 padding
        b = b.split(b"\x00", 1)[1]
    return b


def rsa_show(how, m):
    b = message(m)
    if len(b) > 3 and readable(b) > 0.95:
        return found("RSA: " + how, b, True)
    return False


def numbers(text):
    """name = number pairs, and lists of numbers, from a script or its output."""
    out = {}
    num = lambda x: int(x, 16) if x[:2].lower() == "0x" else int(x)     # not int(x, 0): that refuses "06"
    for m in re.finditer(r"(?im)\b([a-z][a-z_0-9]{0,15})\s*(?:=|:|is)\s*(\[[^\]]{8,}\]|0x[0-9a-f]+|\d+)", text):
        name, v = m.group(1).lower(), m.group(2)
        if v[0] == "[":
            v = [num(x) for x in re.findall(r"0x[0-9a-fA-F]+|\d+", v)]
        else:
            v = num(v)
        out.setdefault(name, [])
        if v not in out[name]:
            out[name].append(v)
    return out


def factor(n):
    """p for the kinds of n that fall quickly, and how."""
    for p in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47):
        if n % p == 0:
            return p, "a tiny factor"
    r = math.isqrt(n)
    if r * r == n:
        return r, "n is a square"
    a, stop = r + 1, time.time() + 6
    while time.time() < stop:                               # Fermat: the primes are close together
        for _ in range(2000):
            b2 = a * a - n
            b = math.isqrt(b2)
            if b * b == b2:
                return a - b, "the primes are close together (Fermat)"
            a += 1
    x, stop, i = 2, time.time() + 8, 2                       # Pollard p-1: p-1 has only small factors
    while time.time() < stop:
        for _ in range(500):
            x = pow(x, i, n)
            i += 1
        g = math.gcd(x - 1, n)
        if 1 < g < n:
            return g, "p-1 is smooth (Pollard)"
        if g == n:
            break
    if n.bit_length() < 200:
        try:
            from sympy import factorint
            f = factorint(n, limit=2 ** 22)
            if len(f) > 1 or next(iter(f.values())) > 1:
                return min(f), "a small modulus"
        except Exception:
            pass
    return None, ""


def wiener(e, n):
    """d when it is small, from the continued fraction of e/n."""
    a, b, h0, h1, k0, k1 = e, n, 0, 1, 1, 0
    while b:
        q = a // b
        a, b = b, a - q * b
        h0, h1, k0, k1 = h1, q * h1 + h0, k1, q * k1 + k0
        if h1 and k1 and (e * k1 - 1) % h1 == 0:
            phi = (e * k1 - 1) // h1
            s = n - phi + 1
            d = s * s - 4 * n
            if d >= 0 and math.isqrt(d) ** 2 == d:
                return k1
    return None


def rsa(text):
    v = numbers(text)
    flat = lambda *names: [y for k in names for x in v.get(k, []) for y in (x if isinstance(x, list) else [x])]
    many = lambda stem: [y for k in sorted(v) if re.fullmatch(stem + r"_?\d*s?|" + stem + "s", k) for x in v[k] for y in (x if isinstance(x, list) else [x])]
    ns = [x for x in many("n") + flat("modulus", "mod") if x.bit_length() > 60]
    cs = [x for x in many("c") + many("ct") + flat("cipher", "ciphertext", "enc", "encrypted", "flag_enc", "enc_flag", "encrypted_flag") if x.bit_length() > 30]
    es = [x for x in many("e") + flat("exponent") if x > 1] or [65537, 3]
    if not cs or not ns:
        return
    uniq = lambda xs: list(dict.fromkeys(xs))
    ns, cs = uniq(ns)[:60], uniq(cs)[:60]
    es1 = uniq(es)[:6]
    P, Q, D = flat("p", "p1"), flat("q", "q1"), flat("d")
    phi = flat("phi", "totient", "phin")

    def with_phi(how, n, ph):
        for c in cs:
            for e in es1:
                try:
                    if rsa_show(how, pow(c, pow(e, -1, ph), n)):
                        return True
                except ValueError:                           # e shares a factor with phi: take the root as well
                    g = math.gcd(e, ph)
                    try:
                        m = pow(c, pow(e // g, -1, ph), n)
                    except ValueError:
                        continue
                    if root(m, g) ** g == m and rsa_show(how, root(m, g)):
                        return True
        return False
    for n in ns:
        for d in D:
            for c in cs:
                if rsa_show("the private exponent was given", pow(c, d, n)):
                    return
        for ph in phi:
            if with_phi("phi was given", n, ph):
                return
        for p in P + Q:
            if 1 < p < n and n % p == 0 and with_phi("a prime was given", n, (p - 1) * (n // p - 1)):
                return
        for dp in flat("dp", "dq", "d_p", "d_q"):              # d mod (p-1) gives p away
            for e in es1:
                p = math.gcd(pow(2, e * dp, n) - 2, n)
                if 1 < p < n and with_phi("d mod p-1 was given", n, (p - 1) * (n // p - 1)):
                    return

    def small_e(ks, secs):                                    # no padding and a small exponent: m^e is c, or c + k*n
        end = time.time() + secs
        for k in ks:
            for n in ns:
                for c in cs:
                    for e in [x for x in es1 if x <= 17]:
                        r = root(c + k * n, e)
                        if r ** e == c + k * n and rsa_show(f"small exponent {e} and no padding", r):
                            return True
            if time.time() > end:
                break
        return False
    if small_e(range(3), 5):
        return
    for i, a in enumerate(ns):                                 # two keys that share a prime
        for b in ns[i + 1:]:
            p = math.gcd(a, b)
            if 1 < p < a:
                for n in (a, b):
                    with_phi("two of the moduli share a prime", n, (p - 1) * (n // p - 1))
    pairs = [(e, c) for e, c in zip(es, cs)]
    for n in ns[:3]:                                          # one message, one modulus, two exponents
        for i, (e1, c1) in enumerate(pairs):
            for e2, c2 in pairs[i + 1:]:
                if e1 != e2 and math.gcd(e1, e2) == 1:
                    a = pow(e1, -1, e2)
                    b = (1 - a * e1) // e2
                    try:
                        if rsa_show("the same modulus with two exponents", pow(c1, a, n) * pow(c2, b, n) % n):
                            return
                    except ValueError:
                        pass
    for e in [x for x in es1 if x <= 40]:                      # one message to e people
        if len(ns) >= e and len(cs) >= e:
            N = math.prod(ns[:e])
            x = sum(c * (N // n) * pow(N // n, -1, n) for n, c in zip(ns[:e], cs[:e]) if math.gcd(N // n, n) == 1) % N
            if root(x, e) ** e == x and rsa_show(f"one message sent with {e} moduli (broadcast)", root(x, e)):
                return
    for n in ns[:4]:
        for e in es1:
            d = wiener(e, n) if e.bit_length() > n.bit_length() // 2 else None
            if d and any(rsa_show("the private exponent is small (Wiener)", pow(c, d, n)) for c in cs):
                return
    if small_e(range(3, 5000), 8):
        return
    for n in ns[:4]:
        if left() > 25:
            p, how = factor(n)
            if p and with_phi(how, n, p * (p - 1) if p * p == n else (p - 1) * (n // p - 1)):
                return
            if p and n % p == 0:
                try:                                          # more than two primes
                    from sympy import isprime
                    rest, ph = n, 1
                    while rest > 1:
                        q = rest if isprime(rest) else factor(rest)[0]
                        if not q:
                            break
                        ph, rest = ph * (q - 1), rest // q
                    if rest == 1:
                        with_phi("n has several small primes", n, ph)
                except ImportError:
                    pass


# ------------------------------------------------------------------ files
def run(cmd, secs=20):
    if not shutil.which(cmd[0]) or left() < 3:
        return b""
    try:
        return subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, timeout=min(secs, max(3, left()))).stdout
    except (subprocess.TimeoutExpired, OSError):
        return b""


def look(how, data, trust=True):
    """Text that came out of a tool: a flag in it, as it is or under a layer of encoding.
    trust=False marks a flag sitting in the cleartext as a candidate, not a sure thing: scanned data
    (a captured stream, file metadata) is where decoys are usually planted."""
    t = data.decode("latin-1")
    if flag_in(t):
        line = next((ln for ln in t.splitlines() if flag_in(ln)), t)
        return found(how, line[:600], plain=not trust)
    for h, b in blobs(data[:200_000])[1:]:
        if flag_in(b.decode("latin-1")):
            return found(f"{how} + {h}", b)
    return False


def media(path, data):
    if data[:8] == b"\x89PNG\r\n\x1a\n" or data[:2] == b"BM":
        look("hidden in the pixels (zsteg)", run(["zsteg", "-a", path], 40))
    if data[:3] == b"\xff\xd8\xff" or data[:4] in (b"RIFF", b".snd") or data[:2] == b"BM":
        out = "quick_steghide.out"
        words = next((w for w in ("/usr/share/wordlists/rockyou.txt", "/usr/share/dict/words") if os.path.exists(w)), None)
        run(["steghide", "extract", "-sf", path, "-p", "", "-xf", out, "-f"], 10)
        if not os.path.exists(out) and words:
            run(["stegseek", "-q", "-f", path, words, out], 40)
        if os.path.exists(out):
            with open(out, "rb") as fh:
                got = fh.read(200_000)
            look("hidden with steghide", got) or found("hidden with steghide", got if readable(got) > .9 else f"a file: saved as {out}", True)
    look("picture information", run(["exiftool", path], 10), trust=False)


def capture(path):
    raw = run(["tshark", "-r", path, "-T", "fields", "-e", "tcp.payload", "-e", "udp.payload", "-e", "data.data"], 40)
    joined = b"".join(bytes.fromhex(re.sub(r"[^0-9a-f]", "", ln)) + b"\n" for ln in raw.decode("latin-1").splitlines()
                      if len(re.sub(r"[^0-9a-f]", "", ln)) % 2 == 0)
    look("in the captured traffic", joined, trust=False)
    names = run(["tshark", "-r", path, "-Y", "dns.flags.response == 0", "-T", "fields", "-e", "dns.qry.name"], 20).decode("latin-1").split()
    first = [n.split(".")[0] for n in names]
    for how, parts in (("in DNS names", first), ("in DNS names, without repeats", list(dict.fromkeys(first)))):
        if len(parts) > 2:
            look(how, "".join(parts).encode()) or look(how, "".join(parts).upper().encode())
    for ids in (["-e", "icmp.seq", "-e", "data.data"], ["-e", "usb.capdata"]):
        look("in the captured traffic", run(["tshark", "-r", path, "-T", "fields", *ids], 20).replace(b"\t", b""), trust=False)


def main(argv):
    global PREFIX
    files, desc = [], ""
    while argv:
        a = argv.pop(0)
        if a == "--prefix":
            PREFIX = "(?:" + re.escape(argv.pop(0)) + ")"
        elif a == "--desc":
            with open(argv.pop(0), encoding="utf-8", errors="replace") as fh:
                desc = fh.read(100_000)
        else:
            files.append(a)
    data = {}
    for f in files:
        try:
            if os.path.isfile(f):
                with open(f, "rb") as fh:
                    data[f] = fh.read(30_000_000)
        except OSError:
            pass
    texts = {f: d.decode("latin-1") for f, d in data.items() if len(d) < 3_000_000 and readable(d[:20000]) > 0.95}
    jobs = [("rsa", lambda: rsa("\n".join(texts.values()) + "\n" + desc))]
    for f, d in data.items():
        code = os.path.splitext(f)[1].lower() in (".py", ".sage", ".c", ".js", ".php", ".html", ".java", ".go", ".rs", ".rb")
        if f in texts and not code and len(d) < 200_000:
            jobs += [("peel", lambda d=d: peel("", d)), ("ciphers", lambda f=f: ciphers(texts[f]))]
        if d[:4] in (b"\xd4\xc3\xb2\xa1", b"\xa1\xb2\xc3\xd4", b"\x0a\x0d\x0d\x0a", b"\x4d\x3c\xb2\xa1"):
            jobs.append(("capture", lambda f=f: capture(f)))
        elif d[:4] in (b"\x89PNG", b"RIFF", b".snd") or d[:3] == b"\xff\xd8\xff" or d[:2] == b"BM":
            jobs.append(("media", lambda f=f, d=d: media(f, d)))
        elif d[:4] not in (b"\x7fELF", b"PK\x03\x04") and d[:2] != b"MZ" and not code and len(d) < 400_000:
            jobs += [("xor", lambda b=b, h=h: xors(h, b)) for h, b in blobs(d)[:12] if h or f not in texts or surprise(b[:3000]) > 4]
    if desc and not files:
        jobs += [("peel", lambda: peel("", desc.encode())), ("ciphers", lambda: ciphers(max(desc.splitlines() or [""], key=len)))]
        jobs += [("xor", lambda b=b, h=h: xors(h, b)) for h, b in blobs(desc.encode("utf-8", "replace"))[1:6]]
    jobs += [("substitution", lambda t=t: SURE or substitution(t)) for f, t in texts.items() if len(t) < 100_000]      # slow: last
    if desc and not files:
        jobs.append(("substitution", lambda: SURE or substitution(max(desc.splitlines() or [""], key=len))))
    for name, job in jobs:
        if left() < 4:
            break
        try:
            job()
        except Exception as e:                                # one bad file must not hide the other findings
            print(f"{name}: {type(e).__name__}: {e}", file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv[1:])
