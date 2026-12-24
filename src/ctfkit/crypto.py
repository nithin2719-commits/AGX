"""Attacks on ciphers, tokens and random numbers. Those on a service take a function that asks it."""
import base64
import hashlib
import math
import os
import random
import re
import struct
from collections import Counter

from .maths import (dlog, ec_dlog, ecdsa_biased, factor_from_digits, gcm_forge, gf2, java_random, js_random, rsa_known_text,  # noqa: F401
                    rsa_related, sage, subset_sum)


def xor(a, b):
    """Two byte strings; the shorter one repeats."""
    if len(a) < len(b):
        a, b = b, a
    return bytes(x ^ b[i % len(b)] for i, x in enumerate(a))


def unpad(data, block=16):
    n = data[-1] if data else 0
    return data[:-n] if 0 < n <= block and data.endswith(bytes([n]) * n) else data


def pad(data, block=16):
    n = block - len(data) % block
    return data + bytes([n]) * n


# ------------------------------------------------------------------ CBC
def _many(ok):
    """Takes ok(list of ciphertexts) -> list as well as ok(ciphertext) -> bool."""
    kind = []

    def ask(cts):
        if not kind:
            try:
                got = ok(list(cts))
                if isinstance(got, (list, tuple)) and len(got) == len(cts):
                    kind.append("list")
                    return [bool(x) for x in got]
            except (TypeError, AttributeError, ValueError):
                pass
            kind.append("one")
        return [bool(x) for x in ok(list(cts))] if kind[0] == "list" else [bool(ok(c)) for c in cts]
    return ask


LIKELY = list(b" etaoinsrhldcumfpgwybvkxjqz_{}0123456789=:;,.\"'-/ETAOINSRHLDCUMFPGWYBVKXJQZ&|@!?()[]<>+*#$%^~`\\\n\r\t")
LIKELY += [i for i in range(256) if i not in LIKELY]


def _inner(target, prev, ask, block):
    """What the block cipher makes of one block before it is xored with the block in front of it."""
    inner = bytearray(block)
    for n in range(1, block + 1):
        at = block - n
        tail = bytes(inner[i] ^ n for i in range(at + 1, block))
        first = [n] + list(range(1, block + 1)) if n == 1 else [inner[-1] ^ prev[-1]]
        order = list(dict.fromkeys([g ^ prev[at] ^ n for g in first + LIKELY]))
        hit = None
        for attempt in range(3):
            front = os.urandom(at) if attempt else bytes(at)
            for i in range(0, 256, 64):
                part = order[i:i + 64]
                for g, good in zip(part, ask([front + bytes([g]) + tail + target for g in part])):
                    if good and hit is None:
                        if n > 1 or all(ask([bytes([front[0] ^ 1]) + front[1:-1] + bytes([front[-1] ^ 0xff, g]) + target])):
                            hit = g                          # (a last byte of 2 behind another 2 is valid too: that was ruled out)
                if hit is not None:
                    break
            if hit is not None:
                break
        if hit is None:
            raise ValueError(f"no value gives valid padding at byte {at}: check that ok() is right for the untouched ciphertext and "
                             "wrong for a changed one, and that the block size fits")
        inner[at] = hit ^ n
    return bytes(inner)


def padding_oracle(ct, ok, block=16, iv=None, show=print):
    """Decrypts CBC ciphertext with nothing but a yes or no about its padding.

    ct: IV + ciphertext as bytes (or pass iv= apart; without an IV the first block stays unknown).
    ok: function(list of ciphertexts) -> list of bools, true where the padding was accepted; one at a time works too.
        io = Conn("host:port"); ok = lambda cts: ["corrupt" not in r for r in io.ask_all(c.hex() for c in cts)]"""
    ask, data = _many(ok), (iv or b"") + bytes(ct)
    if len(data) % block or len(data) < 2 * block:
        raise ValueError(f"{len(data)} bytes are not at least two blocks of {block}")
    parts, out = [data[i:i + block] for i in range(0, len(data), block)], b""
    for i in range(1, len(parts)):
        plain = xor(_inner(parts[i], parts[i - 1], ask, block), parts[i - 1])
        out += plain
        if show:
            show(f"block {i} of {len(parts) - 1}: {plain!r}", flush=True) if show is print else show(f"block {i} of {len(parts) - 1}: {plain!r}")
    return unpad(out, block)


def padding_forge(plain, ok, block=16):
    """The other direction: IV + ciphertext that decrypts to `plain`, made with the same yes or no."""
    ask, data = _many(ok), pad(bytes(plain), block)
    out = os.urandom(block)
    for i in range(len(data) - block, -1, -block):
        out = xor(_inner(out[:block], bytes(block), ask, block), data[i:i + block]) + out
    return out


def cbc_flip(ct, at, old, new, block=16):
    """Changes the plaintext at offset `at` (counted without the IV) from old to new; the block before it turns to noise.
    ct is IV + ciphertext."""
    out = bytearray(ct)
    for i, (a, b) in enumerate(zip(old, new)):
        out[at + i] ^= a ^ b
    return bytes(out)


def decode_token(token):
    """(bytes, function that writes bytes the same way) for hex and both kinds of base64; (None, None) otherwise."""
    t = token.strip()
    if re.fullmatch(r"(?:[0-9a-f]{2})+|(?:[0-9A-F]{2})+", t):
        return bytes.fromhex(t), (lambda b: b.hex().upper()) if re.search("[A-F]", t) else (lambda b: b.hex())
    if re.fullmatch(r"[A-Za-z0-9+/_-]+={0,2}", t) and len(t) >= 16:
        url, padded = bool(re.search("[-_]", t)), t.endswith("=") or len(t) % 4 == 0
        try:
            b = base64.b64decode(t.replace("-", "+").replace("_", "/") + "=" * (-len(t) % 4))
        except ValueError:
            return None, None

        def enc(b, url=url, padded=padded):
            s = (base64.urlsafe_b64encode(b) if url else base64.b64encode(b)).decode()
            return s if padded else s.rstrip("=")
        return b, enc
    return None, None


def same(answer):
    """An answer without the parts that differ every time."""
    return re.sub(r"[0-9a-fA-F]{16,}|\d+", "#", answer)


def crack_token(ask_all, token, show=print):
    """A token that the service hands out and takes back: its plaintext, when the answers give away whether the padding is
    right. ask_all: function(list of tokens) -> list of answers, e.g. io.ask_all. None when that is not the weakness."""
    data, enc = decode_token(token)
    if data is None:
        return None
    for block in (16, 8):
        if len(data) % block or len(data) < 2 * block:
            continue
        last, front = data[-block:], os.urandom(block - 1)
        got = [same(r) for r in ask_all([enc(front + bytes([g]) + last) for g in range(256)])]
        bad, n = Counter(got).most_common(1)[0]
        if 0 < 256 - n <= 3:
            show(f"padding oracle, blocks of {block}: {256 - n} of 256 changed tokens are answered differently from {bad[:80]!r}")
            return padding_oracle(data, lambda cts, bad=bad: [same(r) != bad for r in ask_all([enc(c) for c in cts])], block, show=show)
    return None


# ------------------------------------------------------------------ ECB
def ecb_suffix(encrypt, show=print, most=2000):
    """The secret that a service appends to your text before it encrypts with ECB. encrypt: function(bytes) -> bytes."""
    base = len(encrypt(b""))
    grow = next((n for n in range(1, 65) if len(encrypt(b"A" * n)) > base), None)
    if not grow:
        raise ValueError("the ciphertext does not get longer with the text")
    block = len(encrypt(b"A" * grow)) - base
    lead = None                                             # filler that ends the unknown text in front on a block border
    for n in range(block):
        c = encrypt(b"\xf1" * n + b"\xa7" * 3 * block)
        rows = [c[i:i + block] for i in range(0, len(c), block)]
        at = next((i for i in range(len(rows) - 2) if rows[i] == rows[i + 1] == rows[i + 2]), None)
        if at is not None:
            lead, skip = n, at * block
            break
    if lead is None:
        raise ValueError("equal blocks do not give equal ciphertext: this is not ECB")
    fill, known, total = b"\xf1" * lead, b"", base - skip - (0 if not lead else -block)
    while len(known) < most:
        gap = b"A" * (block - 1 - len(known) % block)
        want = encrypt(fill + gap)[skip:]
        at = len(known) // block * block
        want = want[at:at + block]
        if len(want) < block:
            break
        head = (gap + known)[-(block - 1):] if block > 1 else b""
        got = None
        for i in range(0, 256, 32):                         # 32 guesses in one message
            part = LIKELY[i:i + 32]
            c = encrypt(fill + b"".join(head + bytes([g]) for g in part))[skip:]
            got = next((g for j, g in enumerate(part) if c[j * block:(j + 1) * block] == want), None)
            if got is not None:
                break
        if got is None:
            break
        known += bytes([got])
        if show is print:
            print("\r" + repr(known), end="", flush=True)
    if show is print:
        print()
    return known[:-1] if known.endswith(b"\x01") else known


# ------------------------------------------------------------------ hashes: length extension
def _rol(x, n, m=0xffffffff):
    return (x << n | x >> (32 - n)) & m


def _md5(state, block):
    a, b, c, d = state
    w = struct.unpack("<16I", block)
    rot = ((7, 12, 17, 22), (5, 9, 14, 20), (4, 11, 16, 23), (6, 10, 15, 21))
    for i in range(64):
        if i < 16:
            f, g = b & c | ~b & d, i
        elif i < 32:
            f, g = d & b | ~d & c, (5 * i + 1) % 16
        elif i < 48:
            f, g = b ^ c ^ d, (3 * i + 5) % 16
        else:
            f, g = c ^ (b | ~d & 0xffffffff), 7 * i % 16
        f = (f + a + int(abs(math.sin(i + 1)) * 2 ** 32) + w[g]) & 0xffffffff
        a, d, c, b = d, c, b, (b + _rol(f, rot[i // 16][i % 4])) & 0xffffffff
    return tuple((x + y) & 0xffffffff for x, y in zip(state, (a, b, c, d)))


def _sha1(state, block):
    w = list(struct.unpack(">16I", block))
    for i in range(16, 80):
        w.append(_rol(w[i - 3] ^ w[i - 8] ^ w[i - 14] ^ w[i - 16], 1))
    a, b, c, d, e = state
    for i in range(80):
        f, k = ((b & c | ~b & d, 0x5a827999), (b ^ c ^ d, 0x6ed9eba1), (b & c | b & d | c & d, 0x8f1bbcdc), (b ^ c ^ d, 0xca62c1d6))[i // 20]
        a, b, c, d, e = (_rol(a, 5) + (f & 0xffffffff) + e + k + w[i]) & 0xffffffff, a, _rol(b, 30), c, d
    return tuple((x + y) & 0xffffffff for x, y in zip(state, (a, b, c, d, e)))


def _primes(n):
    out, x = [], 2
    while len(out) < n:
        if all(x % p for p in out):
            out.append(x)
        x += 1
    return out


def _root_bits(p, bits):
    """The first `bits` bits after the point of the cube root of p."""
    x, n = p << 3 * bits, 0
    for b in range(bits + 3, -1, -1):
        if (n | 1 << b) ** 3 <= x:
            n |= 1 << b
    return n & (1 << bits) - 1


def _sha2(bits):
    m, rounds = (1 << bits) - 1, 64 if bits == 32 else 80
    s = ((2, 13, 22), (6, 11, 25), (7, 18, 3), (17, 19, 10)) if bits == 32 else ((28, 34, 39), (14, 18, 41), (1, 8, 7), (19, 61, 6))
    k = [_root_bits(p, bits) for p in _primes(rounds)]
    ror = lambda x, n: (x >> n | x << bits - n) & m

    def step(state, block):
        w = list(struct.unpack(">16I" if bits == 32 else ">16Q", block))
        for i in range(16, rounds):
            a, b = w[i - 15], w[i - 2]
            w.append((w[i - 16] + (ror(a, s[2][0]) ^ ror(a, s[2][1]) ^ a >> s[2][2]) + w[i - 7]
                      + (ror(b, s[3][0]) ^ ror(b, s[3][1]) ^ b >> s[3][2])) & m)
        a, b, c, d, e, f, g, h = state
        for i in range(rounds):
            t = (h + (ror(e, s[1][0]) ^ ror(e, s[1][1]) ^ ror(e, s[1][2])) + (e & f ^ ~e & g) + k[i] + w[i]) & m
            u = ((ror(a, s[0][0]) ^ ror(a, s[0][1]) ^ ror(a, s[0][2])) + (a & b ^ a & c ^ b & c)) & m
            a, b, c, d, e, f, g, h = (t + u) & m, a, b, c, (d + t) & m, e, f, g
        return tuple((x + y) & m for x, y in zip(state, (a, b, c, d, e, f, g, h)))
    return step


HASHES = {"md5": ("<4I", 64, "<Q", _md5), "sha1": (">5I", 64, ">Q", _sha1), "sha256": (">8I", 64, ">Q", None), "sha512": (">8Q", 128, ">QQ", None)}


def extend_hash(kind, mac, data, more, keylen):
    """Length extension: from H(key + data) to H(key + data + glue + more) without the key. kind md5, sha1, sha256 or sha512;
    mac as hex. Returns (new mac in hex, data + glue + more). Unknown key length: try 1 to 64."""
    fmt, block, size, step = HASHES[kind]
    step = step or _sha2(32 if kind == "sha256" else 64)
    glue = lambda n: b"\x80" + bytes((block - block // 8 - 1 - n) % block) + (struct.pack(size, 8 * n) if block == 64 else struct.pack(size, 0, 8 * n))
    data, more = bytes(data), bytes(more)
    begun = data + glue(keylen + len(data))
    state, tail = struct.unpack(fmt, bytes.fromhex(mac)), more + glue(keylen + len(begun) + len(more))
    for i in range(0, len(tail), block):
        state = step(state, tail[i:i + block])
    return struct.pack(fmt, *state).hex(), begun + more


# ------------------------------------------------------------------ random numbers
def mt_clone(outputs):
    """A random.Random that goes on where Python's generator is after these 624 (or more) getrandbits(32) values, in order."""
    if len(outputs) < 624:
        raise ValueError(f"624 values of 32 bits are needed, these are {len(outputs)}; mt_solve takes smaller ones")

    def back(y):
        y ^= y >> 18
        y ^= y << 15 & 0xefc60000
        x = y
        for _ in range(5):
            x = y ^ (x << 7 & 0x9d2c5680)
        y = x
        for _ in range(3):
            x = y ^ x >> 11
        return x & 0xffffffff
    r = random.Random()
    r.setstate((3, tuple(back(y) for y in outputs[:624]) + (624,), None))
    for i, y in enumerate(outputs[624:]):
        if r.getrandbits(32) != y:
            raise ValueError(f"value {624 + i} does not follow from the ones before: other calls happen in between")
    return r


def mt_solve(outputs, show=print):
    """The same from any mix of sizes: outputs is [(value, bits)] in the order of the getrandbits(bits) calls, each of at most
    32 bits; None as value for an unknown one. Needs about 20000 known bits in all. Takes a minute or so."""
    size, state = 624 * 32, []
    for i in range(624):
        state.append([1 << (32 * i + b) for b in range(32)])   # bit b of word i as a sum of state bits
    pivots, known, at = {}, 0, 624

    def twist():
        for i in range(624):
            up, lo, far = state[i], state[(i + 1) % 624], state[(i + 397) % 624]
            y = lo[:31] + [up[31]]
            new = [far[b] ^ (y[b + 1] if b < 31 else 0) for b in range(32)]
            for b in range(32):
                if 0x9908b0df >> b & 1:
                    new[b] ^= y[0]
            state[i] = new
    for value, bits in outputs:
        if at == 624:
            twist()
            at = 0
        y = state[at][:]
        at += 1
        if value is None or len(pivots) >= size - 31:
            continue
        y = [y[b] ^ (y[b + 11] if b + 11 < 32 else 0) for b in range(32)]
        y = [y[b] ^ (y[b - 7] if b >= 7 and 0x9d2c5680 >> b & 1 else 0) for b in range(32)]
        y = [y[b] ^ (y[b - 15] if b >= 15 and 0xefc60000 >> b & 1 else 0) for b in range(32)]
        y = [y[b] ^ (y[b + 18] if b + 18 < 32 else 0) for b in range(32)]
        for b in range(bits):
            row = y[32 - bits + b] | (value >> b & 1) << size      # getrandbits keeps the top bits
            while row & (1 << size) - 1:
                low = (row & -row).bit_length()
                if low not in pivots:
                    pivots[low] = row
                    break
                row ^= pivots[low]
            else:
                if row:
                    raise ValueError("the values contradict each other: wrong order, or other calls in between")
    if len(pivots) < size - 31:
        raise ValueError(f"not enough: {len(pivots)} of {size - 31} independent bits")
    bits = 0
    for low in sorted(pivots, reverse=True):
        row = pivots[low]
        if (bin(row & bits).count("1") + (row >> size)) & 1:
            bits |= 1 << low - 1
    r = random.Random()
    r.setstate((3, tuple(bits >> 32 * i & 0xffffffff for i in range(624)) + (624,), None))
    for value, n in outputs:
        if r.getrandbits(n) != value and value is not None:
            raise ValueError("the solution does not reproduce the values")
    return r


def lcg(xs, m=None, a=None, c=None):
    """(a, c, m) of x -> a*x + c mod m from outputs in order. Without m about six values are needed, with it three."""
    if m is None:
        d = [y - x for x, y in zip(xs, xs[1:])]
        m = 0
        for x, y, z in zip(d, d[1:], d[2:]):
            m = math.gcd(m, abs(x * z - y * y))
        if m < 2:
            raise ValueError("these values do not come from one LCG")
    if a is None:
        for i in range(len(xs) - 2):
            if math.gcd(xs[i + 1] - xs[i], m) == 1:
                a = (xs[i + 2] - xs[i + 1]) * pow(xs[i + 1] - xs[i], -1, m) % m
                break
        else:
            raise ValueError("no pair of values can be divided modulo m")
    c = (xs[1] - a * xs[0]) % m if c is None else c
    if any((a * x + c) % m != y for x, y in zip(xs, xs[1:])):
        raise ValueError(f"a={a} c={c} m={m} does not reproduce the values; m may be a divisor of this one")
    return a, c, m


def lfsr(bits):
    """(taps, predict) of the shortest shift register that makes these bits (Berlekamp-Massey): every bit is the sum of the bits
    `taps` places before it. predict(n) gives the next n bits. The register is certain when there are 2 * max(taps) bits."""
    c, b, L, m = [1], [1], 0, 1
    for i in range(len(bits)):
        d = bits[i]
        for j in range(1, L + 1):
            if j < len(c) and c[j]:
                d ^= bits[i - j]
        if d:
            old = c[:]
            c += [0] * (len(b) + m - len(c))
            for j, x in enumerate(b):
                c[j + m] ^= x
            if 2 * L <= i:
                L, b, m = i + 1 - L, old, 0
        m += 1
    taps = [j for j, x in enumerate(c) if j and x]

    def predict(n):
        s = list(bits)
        for _ in range(n):
            s.append(sum(s[-j] for j in taps) & 1)
        return s[len(bits):]
    return taps, predict


# ------------------------------------------------------------------ signatures
def ecdsa_reuse(r, s1, z1, s2, z2, n):
    """The private key from two signatures with the same r. z1, z2: the message hashes as numbers; n: order of the curve.
    Returns [(d, k)], usually two of them; check with the public key."""
    out = []
    for a, b in ((s1, s2), (s1, -s2)):
        try:
            k = (z1 - z2) * pow(a - b, -1, n) % n
            d = (s1 * k - z1) * pow(r, -1, n) % n
        except ValueError:
            continue
        if (d, k) not in out:
            out.append((d, k))
    return out


# ------------------------------------------------------------------ one keystream for many messages
def many_time_pad(cts, show=print):
    """Messages xored with the same keystream (a reused one-time pad, CTR or stream cipher nonce): the best guess at the texts.
    Eight messages and more read well; correct single letters with known words. Returns (texts, keystream)."""
    from ctfquick import COST, _alone
    cts = [bytes(c) for c in cts]
    long, key = max(map(len, cts)), bytearray()
    cost = lambda p, b: COST[p][b]
    beam = [(0.0, b"")]                                      # the best few beginnings of the keystream
    for i in range(long):
        col = [(c, j) for j, c in enumerate(cts) if len(c) > i]
        new = []
        for total, k in beam:
            before = [c[i - 1] ^ k[i - 1] if i else 32 for c, _ in col]
            for g in range(256):
                s = sum(cost(p, c[i] ^ g) for (c, _), p in zip(col, before))
                new.append((total + s, k + bytes([g])))
        beam = sorted(new)[:60]
    key = beam[0][1]
    texts = [xor(c, key[:len(c)]) if c else b"" for c in cts]
    if show:
        for t in texts:
            show(repr(t)[1:])
    return texts, key


# ------------------------------------------------------------------ JWT
def _b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def jwt(claims, secret="", alg="HS256", **header):
    """A signed token. alg="none" for an unsigned one; secret may be the server's public key as text (RS256 taken for HS256)."""
    import hmac
    import json
    body = _b64(json.dumps(dict({"alg": alg, "typ": "JWT"}, **header), separators=(",", ":")).encode()) + "." + \
        _b64(json.dumps(claims, separators=(",", ":")).encode())
    if alg.lower() == "none":
        return body + "."
    key = secret if isinstance(secret, bytes) else secret.encode()
    return body + "." + _b64(hmac.new(key, body.encode(), "sha" + alg[2:]).digest())


def jwt_read(token):
    """(header, claims) without checking the signature."""
    import json
    return tuple(json.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4))) for p in token.split(".")[:2])


def jwt_crack(token, words="/usr/share/wordlists/rockyou.txt", most=3_000_000):
    """The secret of an HS256/384/512 token from a word list, or None."""
    import hmac
    alg = jwt_read(token)[0].get("alg", "")
    if not alg.startswith("HS"):
        return None
    body, sig = token.rsplit(".", 1)
    want, body = base64.urlsafe_b64decode(sig + "=" * (-len(sig) % 4)), body.encode()

    def tries():
        yield from (b"secret", b"", b"key", b"your-256-bit-secret", b"supersecret", b"jwt", b"secretkey", b"changeme", b"password", b"admin")
        if os.path.exists(words):
            with open(words, "rb") as fh:
                for i, w in enumerate(fh):
                    if i > most:
                        return
                    yield w.rstrip(b"\r\n")
    kind = "sha" + alg[2:]
    return next((w.decode("latin-1") for w in tries() if hmac.digest(w, body, kind) == want), None)


def flask_cookie(secret, claims):
    """A Flask session cookie signed with a known secret key."""
    import hmac
    import json
    import time
    body = _b64(json.dumps(claims, separators=(",", ":")).encode())
    t = int(time.time())
    body += "." + _b64(t.to_bytes((t.bit_length() + 7) // 8, "big"))
    key = hmac.new(secret if isinstance(secret, bytes) else secret.encode(), b"cookie-session", "sha1").digest()
    return body + "." + _b64(hmac.new(key, body.encode(), "sha1").digest())
