"""Attacks on numbers: what is left when a key, a prime or a nonce is partly known, too small or used twice. Part of
ctfkit.crypto. Those with a lattice, a curve or a finite field in them run in Sage (`sage` has to be installed)."""
import json
import os
import random
import re
import shutil
import subprocess
import tempfile

DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"


def sage(code, timeout=120, **values):
    """Runs Sage code and returns what it leaves in `out`: sage("out = factor(n)[0][0]", n=91). Numbers, text and lists of them go
    in and come back; anything else comes back as text."""
    if not shutil.which("sage"):
        raise RuntimeError("Sage is not installed here")
    lines = ["import json", "from sage.all import *"] + [f"{k} = {v!r}" for k, v in values.items()]
    end = ("def _plain(v):\n    if isinstance(v, (list, tuple)): return [_plain(x) for x in v]\n    if v is None or isinstance(v, (bool, str)): return v\n"
           "    try: return str(int(v)) + 'i'\n    except (TypeError, ValueError): return str(v)\nprint(chr(1) + json.dumps(_plain(out)))\n")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "job.sage")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n" + code + "\n" + end)
        r = subprocess.run(["sage", path], capture_output=True, text=True, timeout=timeout)

    def back(v):
        return [back(x) for x in v] if isinstance(v, list) else int(v[:-1]) if isinstance(v, str) and re.fullmatch(r"-?\d+i", v) else v
    if chr(1) not in r.stdout:
        raise RuntimeError("Sage: " + ((r.stderr or r.stdout).strip().splitlines() or ["no result"])[-1][:300])
    return back(json.loads(r.stdout.split(chr(1))[-1]))


# ------------------------------------------------------------------ RSA
def factor_from_digits(n, p, q="", base=10, most=200_000):
    """The primes of n = p*q from some of their digits. Write p and q as text with ? for every digit that is not known, in base 10, 16
    or 2. Every second digit of each is enough, so is half of the bits of both at random, or one gap of less than half of p alone.
    str(p)[::2] gives "?".join(known) when p has an odd number of digits and "?".join(known) + "?" when it has an even one;
    str(p)[1::2] gives "?" + "?".join(known) or that + "?". Try both. Returns (p, q) or None."""
    p, q = p.lower().replace("_", ""), q.lower().replace("_", "")
    gaps = [m.span() for m in re.finditer(r"\?+", p)]
    if not gaps:
        got = int(p, base)
        return (got, n // got) if 1 < got < n and n % got == 0 else None
    if len(gaps) == 1 and not q.strip("?"):
        a, b = gaps[0]
        low = len(p) - b
        known = int(p.replace("?", "0"), base)
        got = sage("""
R.<x> = PolynomialRing(Zmod(n))
f = x + Integer(known) * inverse_mod(step, n)
out = None
for eps in (0.05, 0.03, 0.02, 0.015):
    for r in f.small_roots(X=size, beta=0.48, epsilon=eps):
        g = gcd(Integer(known) + step * Integer(r), n)
        if 1 < g < n: out = int(g)
    if out: break
""", n=n, known=known, step=base ** low, size=base ** (b - a))
        return (got, n // got) if got else None
    size = max(len(p), len(q))
    p, q = p.rjust(size, "0" if p else "?"), q.rjust(size, "0" if q else "?")

    def options(text):
        return [range(base) if c == "?" else (DIGITS.index(c),) for c in reversed(text)]
    ps, qs = options(p), options(q)
    live, unit = [(0, 0)], 1
    for k in range(size):                                 # from the last digit on: p*q has to agree with n so far
        nxt = []
        for a, b in live:
            rest = (n - a * b) // unit % base
            a0, b0 = a % base, b % base
            for dp in ps[k]:
                for dq in qs[k]:
                    if (dp * dq if k == 0 else dp * b0 + dq * a0) % base == rest:
                        nxt.append((a + dp * unit, b + dq * unit))
        unit *= base
        live = nxt
        if len(live) > most:
            raise ValueError(f"more than {most} possibilities after {k + 1} digits: too few digits are known")
        for a, b in live:
            if a > 1 and n % a == 0 and a < n:
                return a, n // a
    return None


def rsa_known_text(n, e, c, before, missing, after=b""):
    """The plaintext when all of it is known but `missing` bytes in a row: before + ??? + after. The gap may be about 1/e of n: with
    e = 3 and 2048 bits up to 80 bytes. The padding belongs to `before`."""
    known = int.from_bytes(before + b"\0" * (missing + len(after)), "big") + int.from_bytes(after, "big")
    got = sage("""
R.<x> = PolynomialRing(Zmod(n))
f = ((Integer(known) + step * x)^e - c)
f = f * inverse_mod(Integer(f.leading_coefficient()), n)
out = None
for eps in (1/20, 1/30, 1/45):
    roots = f.small_roots(X=size, beta=1, epsilon=eps)
    if roots: out = int(roots[0]); break
""", n=n, e=e, c=c, known=known, step=256 ** len(after), size=256 ** missing)
    return None if got is None else before + got.to_bytes(missing, "big") + after


def rsa_related(n, e, c1, c2, a, b):
    """Two messages with m2 = a*m1 + b under the same key (Franklin-Reiter): m1. For e up to about 1000."""
    def cut(p):
        while p and p[-1] == 0:
            p.pop()
        return p

    def power(p, k):
        out = [1]
        for _ in range(k):
            new = [0] * (len(out) + len(p) - 1)
            for i, x in enumerate(out):
                for j, y in enumerate(p):
                    new[i + j] = (new[i + j] + x * y) % n
            out = new
        return out
    f, g = [-c1 % n] + [0] * (e - 1) + [1], power([b % n, a % n], e)
    g[0] = (g[0] - c2) % n
    while cut(g):
        inv = pow(g[-1], -1, n)
        g = [x * inv % n for x in g]
        while len(cut(f)) >= len(g):
            lead, at = f[-1], len(f) - len(g)
            for i, x in enumerate(g):
                f[at + i] = (f[at + i] - lead * x) % n
        f, g = g, f
    return -f[0] * pow(f[1], -1, n) % n if len(f) == 2 else None


# ------------------------------------------------------------------ signatures and curves
def ecdsa_biased(sigs, n, bits, low=None, timeout=200):
    """The private key from signatures whose nonces are too small: k < n / 2^bits. sigs: [(r, s, z)], n the order of the curve. Needs about
    1.3 * 256 / bits of them (bits 8: 42; bits 16: 21; bits 128: 3). low: the nonces are of full size but their last `bits` bits are
    known (one number for all of them, or a list). Returns d or None."""
    lows = low if isinstance(low, (list, tuple)) else [low or 0] * len(sigs)
    t, u = [], []
    for (r, s, z), k0 in zip(sigs, lows):
        si, shift = pow(s, -1, n), pow(2, -bits, n) if low is not None else 1
        t.append(r * si * shift % n)
        u.append((z * si - k0) * shift % n)
    return sage("""
m, B = len(t), n // 2^bits
M = matrix(ZZ, m + 2, m + 2)
for i in range(m):
    M[i, i] = n * n
    M[m, i] = t[i] * n
    M[m + 1, i] = (u[i] - B // 2) * n
M[m, m], M[m + 1, m + 1] = B, B * n
out = None
for reduce in (lambda M: M.LLL(), lambda M: M.BKZ(block_size=20), lambda M: M.BKZ(block_size=30)):
    M = reduce(M)
    for row in M:
        for d in (row[m] // B % n, -row[m] // B % n):
            if d and all((t[i] * d + u[i]) % n <= B for i in range(m)): out = int(d)
    if out: break
""", timeout=timeout, t=t, u=u, n=n, bits=bits)


def dlog(g, h, p, order=None, timeout=200):
    """x with g^x = h mod p. Quick when the order of g has small factors only (Pohlig-Hellman), or x is small enough."""
    return sage("""
F = GF(p) if is_prime(p) else Zmod(p)
g, h = F(g), F(h)
out = int(discrete_log(h, g, ord=Integer(order) if order else g.multiplicative_order()))
""", timeout=timeout, g=g, h=h, p=p, order=order or 0)


def ec_dlog(p, a, b, P, Q, timeout=200):
    """x with Q = x*P on y^2 = x^3 + a*x + b mod p, for the curves that are weak: an order with small factors only, as many points as p
    (Smart), or a singular curve (a cusp or a node). P and Q are (x, y). An error says what stands in the way otherwise."""
    return sage("""
def singular():
    F = GF(p); R.<x> = PolynomialRing(F); f = x^3 + F(a) * x + F(b)
    root, times = max(((r, m) for r, m in f.roots()), key=lambda rm: rm[1])
    px, py, qx, qy = F(P[0]) - root, F(P[1]), F(Q[0]) - root, F(Q[1])
    if times == 3: return int((qx / qy) / (px / py))
    c = f(x + root) // x^2                        # y^2 = x^2 * (x + c)
    K = F if c[0].is_square() else GF(p^2, 'w')
    s = K(c[0]).sqrt()
    u, v = (K(py) + s * K(px)) / (K(py) - s * K(px)), (K(qy) + s * K(qx)) / (K(qy) - s * K(qx))
    return int(discrete_log(v, u, ord=u.multiplicative_order()))

def smart():
    for _ in range(4):                            # a lift that happens to be the canonical one gives nothing: take another
        Ep = EllipticCurve(Qp(p, 4), [ZZ(a) + p * randint(1, p), ZZ(b) + p * randint(1, p)])
        def lift(T): return next(c for c in Ep.lift_x(ZZ(T[0]), all=True) if GF(p)(c.xy()[1]) == GF(p)(T[1]))
        A, B = p * lift(P), p * lift(Q)
        try: return int(GF(p)((-(B.xy()[0] / B.xy()[1])) / (-(A.xy()[0] / A.xy()[1]))))
        except (ZeroDivisionError, ValueError): pass

def ordinary():
    E = EllipticCurve(GF(p), [a, b]); A, B = E(P), E(Q)
    if E.order() == p: return smart()
    n = A.order(); big = max([f for f, _ in factor(n)] or [1])
    if big > 2^60:
        k = next((k for k in range(1, 13) if (p^k - 1) % n == 0), None)
        raise ValueError(f"not weak in these ways: its order has a prime factor of {big.nbits()} bits, and the embedding degree is {k or 'above 12'}")
    return int(B.log(A))
out = singular() if (4 * a^3 + 27 * b^2) % p == 0 else ordinary()
""", timeout=timeout, p=p, a=a % p, b=b % p, P=[int(v) for v in P], Q=[int(v) for v in Q])


def gcm_forge(first, second, aad, ct, timeout=120):
    """Tags for a message of your own when AES-GCM has used a nonce twice. first and second: (aad, ciphertext, tag) under that nonce.
    Returns the possible tags for (aad, ct) under the same nonce, usually one to four of them; try each."""
    got = sage("""
S.<y> = PolynomialRing(GF(2))
F.<x> = GF(2^128, modulus=y^128 + y^7 + y^2 + y + 1)
R.<h> = PolynomialRing(F)
num = lambda b: F([(b[i // 8] >> (7 - i % 8)) & 1 for i in range(128)])
def raw(e):
    v = (list(e.polynomial()) + [0] * 128)[:128]
    return [int(sum(int(v[8 * i + j]) << (7 - j) for j in range(8))) for i in range(16)]
def ghash(a, c, at):
    blocks = [part[i:i + 16] + [0] * (16 - len(part[i:i + 16])) for part in (a, c) for i in range(0, len(part), 16)]
    blocks.append(list((8 * len(a)).to_bytes(8, 'big') + (8 * len(c)).to_bytes(8, 'big')))
    y = 0 * at
    for b in blocks: y = (y + num(b)) * at
    return y
f = ghash(a1, c1, h) + ghash(a2, c2, h) + num(t1) + num(t2)
out = [raw(ghash(aad, ct, H) + ghash(a1, c1, H) + num(t1)) for H, _ in f.roots() if H]
""", timeout=timeout, a1=list(first[0]), c1=list(first[1]), t1=list(first[2]), a2=list(second[0]), c2=list(second[1]), t2=list(second[2]),
               aad=list(aad), ct=list(ct))
    return [bytes(t) for t in got]


def subset_sum(weights, target, timeout=120):
    """Which of the weights add up to target (a knapsack cipher): a list of 0 and 1, or None. Works when the weights are long, more bits
    each than there are weights."""
    return sage("""
n = len(w); N = ceil(sqrt(n) / 2) * 2^8
M = matrix(ZZ, n + 1, n + 1)
for i in range(n): M[i, i] = 2; M[i, n] = N * w[i]
for i in range(n): M[n, i] = 1
M[n, n] = N * target
out = None
for reduce in (lambda M: M.LLL(), lambda M: M.BKZ(block_size=20), lambda M: M.BKZ(block_size=30)):
    M = reduce(M)
    for row in M:
        if row[n] == 0 and all(abs(v) == 1 for v in row[:n]):
            for sign in (1, -1):
                bits = [(1 + sign * v) // 2 for v in row[:n]]
                if sum(b * x for b, x in zip(bits, w)) == target: out = [int(b) for b in bits]
    if out: break
""", timeout=timeout, w=list(weights), target=target)


# ------------------------------------------------------------------ things made of xor
class gf2:
    """Turns round a function that is made of xor, shifts, rotations and masks only: a CRC, an LFSR, xorshift, a cipher whose S-box is
    linear. f takes and returns whole numbers; bits is the size of its input. gf2(f, 64).solve(target) is an x with f(x) == target,
    or None; every other solution is that x with some of .free xored in."""

    def __init__(self, f, bits):
        self.f, self.zero, self.rows, self.free = f, f(0), {}, []
        for _ in range(8):
            a, b = random.getrandbits(bits), random.getrandbits(bits)
            if f(a) ^ f(b) ^ self.zero != f(a ^ b):
                raise ValueError("this function is not made of xor alone")
        for i in range(bits):
            value, mix = f(1 << i) ^ self.zero, 1 << i
            value, mix = self._down(value, mix)
            if value:
                self.rows[value.bit_length()] = (value, mix)
            else:
                self.free.append(mix)

    def _down(self, value, mix):
        for top in sorted(self.rows, reverse=True):
            if value.bit_length() == top:
                value, mix = value ^ self.rows[top][0], mix ^ self.rows[top][1]
        return value, mix

    def solve(self, target):
        rest, x = self._down(target ^ self.zero, 0)
        return None if rest else x


# ------------------------------------------------------------------ random numbers of other languages
def js_random(seen, more=10, scale=None):
    """The next Math.random() values of a page or a Node service after the ones seen, in order: V8 up to version 13 (Chrome 13x, Node 24);
    newer ones use another generator, and the answer is None. Five values or more are needed; for Math.floor(Math.random() * scale)
    give scale and 128 / log2(scale) + 2 of them (1000: 15). Values come in groups of 64, and this works within one group."""
    import z3
    a, b = z3.BitVecs("a b", 64)
    solver, x, y, mask = z3.Solver(), a, b, 2 ** 64 - 1
    for v in reversed(seen):                              # they are handed out last one first
        s1, s0 = x, y
        s1 ^= s1 << 23
        s1 ^= z3.LShR(s1, 17)
        s1 ^= s0 ^ z3.LShR(s0, 26)
        x, y = s0, s1
        top = z3.LShR(x, 14)                              # 50 bits, the same in every version
        if scale:
            solver.add(z3.UGE(top, int(v * 2 ** 50 // scale)), z3.ULE(top, int(((v + 1) * 2 ** 50) // scale)))
        else:
            solver.add(top == int(v * 2 ** 50))
    if solver.check() != z3.sat:
        return None
    m = solver.model()
    s0, s1, out = m[a].as_long(), m[b].as_long(), []
    solver.add(z3.Or(a != s0, b != s1))
    if solver.check() == z3.sat:
        raise ValueError("more than one state fits: give it more values")
    x, y, bits = s0, s1, 53
    for v in reversed(seen):                              # older versions keep 52 bits
        t = (x ^ x << 23) & mask
        x, y = y, t ^ t >> 17 ^ y ^ y >> 26
        if not scale and (x >> 11) / 2 ** 53 != v:
            bits = 52
    for _ in range(more):
        r = (s0 >> 64 - bits) / 2 ** bits
        out.append(int(r * scale) if scale else r)
        t = s1 ^ s0 ^ s0 >> 26                            # one step back
        t ^= t >> 17 ^ t >> 34 ^ t >> 51
        s0, s1 = (t ^ t << 23 ^ t << 46) & mask, s0
    return out


def java_random(first, second, more=10):
    """The next values of java.util.Random.nextInt() after two that follow each other. None when they do not."""
    mul, mask = 0x5DEECE66D, 2 ** 48 - 1
    for low in range(65536):
        state = ((first & 0xffffffff) << 16 | low) * mul + 11 & mask
        if state >> 16 == second & 0xffffffff:
            out = []
            for _ in range(more):
                state = state * mul + 11 & mask
                v = state >> 16
                out.append(v - 2 ** 32 if v >> 31 else v)
            return out
    return None
