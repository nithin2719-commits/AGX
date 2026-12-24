"""ctfkit.maths against freshly made keys: every attack has to give back what was hidden. Those that need Sage, z3 or PyCryptodome are
left out where these are missing (`agx ctf setup` brings the last two)."""
import importlib.util
import os
import random
import shutil
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from ctfkit import crypto, maths

SAGE, Z3, AES = shutil.which("sage"), importlib.util.find_spec("z3"), importlib.util.find_spec("Crypto")
MASK = 2 ** 64 - 1
R = random.Random(2026)


def is_prime(n):
    if n < 2 or any(n % p == 0 and n != p for p in (2, 3, 5, 7, 11, 13, 17, 19, 23)):
        return False
    d, s = n - 1, 0
    while d % 2 == 0:
        d, s = d // 2, s + 1
    for a in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37):
        x = pow(a, d, n)
        if n > a and x not in (1, n - 1) and all((x := x * x % n) != n - 1 for _ in range(s - 1)):
            return False
    return True


def prime(bits):
    while True:
        p = R.getrandbits(bits) | 1 << bits - 1 | 1 << bits - 2 | 1
        if is_prime(p):
            return p


class Curve:
    """y^2 = x^3 + a*x + b mod p, just enough to make examples."""

    def __init__(self, p, a, b):
        self.p, self.a, self.b = p, a, b

    def add(self, P, Q):
        if P is None or Q is None:
            return P or Q
        if P[0] == Q[0] and (P[1] + Q[1]) % self.p == 0:
            return None
        s = (3 * P[0] ** 2 + self.a) * pow(2 * P[1], -1, self.p) if P == Q else (Q[1] - P[1]) * pow(Q[0] - P[0], -1, self.p)
        x = (s * s - P[0] - Q[0]) % self.p
        return x, (s * (P[0] - x) - P[1]) % self.p

    def mul(self, k, P):
        out = None
        while k:
            if k & 1:
                out = self.add(out, P)
            P, k = self.add(P, P), k >> 1
        return out

    def point(self):
        while True:                                       # p % 4 == 3 makes the square root easy
            x = R.randrange(2, self.p)
            y2 = (x ** 3 + self.a * x + self.b) % self.p
            y = pow(y2, (self.p + 1) // 4, self.p)
            if y and y * y % self.p == y2:
                return x, y


class Plain(unittest.TestCase):
    def test_primes_from_every_second_digit(self):
        p, q = prime(512), prime(512)
        a = "".join(c if i % 2 == 0 else "?" for i, c in enumerate(str(p)))
        b = "".join(c if i % 2 else "?" for i, c in enumerate(str(q)))
        self.assertEqual(set(maths.factor_from_digits(p * q, a, b)), {p, q})

    def test_primes_from_scattered_bits_and_hex_digits(self):
        p, q = prime(512), prime(512)
        some = lambda text, share: "".join(c if R.random() < share else "?" for c in text)
        self.assertEqual(set(maths.factor_from_digits(p * q, some(bin(p)[2:], .62), some(bin(q)[2:], .62), 2)), {p, q})
        self.assertEqual(set(maths.factor_from_digits(p * q, some(f"{p:x}", .62), some(f"{q:x}", .62), 16)), {p, q})
        with self.assertRaisesRegex(ValueError, "too few digits"):
            maths.factor_from_digits(p * q, some(bin(p)[2:], .2), some(bin(q)[2:], .2), 2, most=5000)

    def test_two_related_messages(self):
        n, e, m = prime(512) * prime(512), 17, R.getrandbits(900)
        self.assertEqual(maths.rsa_related(n, e, pow(m, e, n), pow(5 * m + 99, e, n), 5, 99), m)

    def test_a_crc_is_turned_round_and_a_multiplication_is_refused(self):
        def crc(x):
            r = 0xffff
            for i in range(128):
                r ^= (x >> i & 1) << 15
                r = (r << 1 ^ 0x1021 if r & 0x8000 else r << 1) & 0xffff
            return r
        s = maths.gf2(crc, 128)
        x = s.solve(0xbeef)
        self.assertEqual((crc(x), crc(x ^ s.free[0] ^ s.free[5]), len(s.free)), (0xbeef, 0xbeef, 112))
        with self.assertRaises(ValueError):
            maths.gf2(lambda v: v * 3 & 0xffff, 16)
        self.assertIsNone(maths.gf2(lambda v: v & 0xf0, 8).solve(1))

    def test_java(self):
        state, out = (12345 ^ 0x5DEECE66D) & 2 ** 48 - 1, []
        for _ in range(8):
            state = state * 0x5DEECE66D + 11 & 2 ** 48 - 1
            out.append((state >> 16) - (2 ** 32 if state >> 47 else 0))
        self.assertEqual(maths.java_random(out[0], out[1], 6), out[2:])
        self.assertIsNone(maths.java_random(1, 2))

    @unittest.skipUnless(Z3, "needs z3")
    def test_javascript(self):
        for bits in (52, 53):                             # older and newer V8
            a, b, seen = R.getrandbits(64), R.getrandbits(64), []
            for _ in range(64):
                x, y = a, b
                a = y
                x ^= x << 23 & MASK
                x ^= x >> 17
                b = x ^ y ^ y >> 26
                seen.append((a >> 64 - bits) / 2 ** bits)
            seen.reverse()
            self.assertEqual(maths.js_random(seen[:6], 9), seen[6:15])
            whole = [int(v * 10 ** 6) for v in seen]
            self.assertEqual(maths.js_random(whole[:9], 5, 10 ** 6), whole[9:14])
            self.assertIsNone(maths.js_random([0.1, 0.2, 0.3, 0.4, 0.5]))
            with self.assertRaisesRegex(ValueError, "more values"):
                maths.js_random(whole[:4], 5, 10 ** 6)

    def test_all_of_it_is_there_as_crypto(self):
        for name in ("factor_from_digits", "rsa_known_text", "ecdsa_biased", "ec_dlog", "gcm_forge", "gf2", "js_random"):
            self.assertIs(getattr(crypto, name), getattr(maths, name))


@unittest.skipUnless(SAGE, "needs Sage")
class WithSage(unittest.TestCase):
    def test_what_goes_in_and_comes_back(self):
        self.assertEqual(maths.sage("out = [factor(n)[0][0], str(n), None, True, [n^2]]", n=91), [7, "91", None, True, [8281]])
        with self.assertRaisesRegex(RuntimeError, "Sage"):
            maths.sage("out = nonsense")

    def test_a_prime_with_one_gap(self):
        p, q = prime(512), prime(512)
        text = bin(p)[2:]
        for at in (0, 150, 512 - 215):
            self.assertEqual(set(maths.factor_from_digits(p * q, text[:at] + "?" * 215 + text[at + 215:], base=2) or ()), {p, q}, at)

    def test_a_known_text_with_a_gap(self):
        n, m = prime(512) * prime(512), b"The password for today is: " + b"horse-battery-12" + b". Bye"
        self.assertEqual(maths.rsa_known_text(n, 3, pow(int.from_bytes(m, "big"), 3, n), b"The password for today is: ", 16, b". Bye"), m)

    def signed(self, nonce, many):
        p = 0xfffffffffffffffffffffffffffffffffffffffffffffffffffffffefffffc2f
        n = 0xfffffffffffffffffffffffffffffffebaaedce6af48a03bbfd25e8cd0364141
        G = (0x79be667ef9dcbbac55a06295ce870b07029bfcdb2dce28d959f2815b16f81798, 0x483ada7726a3c4655da4fbfc0e1108a8fd17b448a68554199c47d08ffb10d4b8)
        c, d, sigs = Curve(p, 0, 7), R.randrange(1, n), []
        for _ in range(many):
            k, z = nonce(), R.getrandbits(256)
            r = c.mul(k, G)[0] % n
            sigs.append((r, pow(k, -1, n) * (z + r * d) % n, z))
        return n, d, sigs

    def test_nonces_that_are_too_small(self):
        n, d, sigs = self.signed(lambda: R.getrandbits(240), 22)
        self.assertEqual(maths.ecdsa_biased(sigs, n, 16), d)

    def test_nonces_whose_last_bits_are_known(self):
        n, d, sigs = self.signed(lambda: R.getrandbits(255) >> 32 << 32 | 0xdeadbeef, 11)
        self.assertEqual(maths.ecdsa_biased(sigs, n, 32, low=0xdeadbeef), d)

    def test_a_smooth_logarithm(self):
        while True:
            p = 2
            while p.bit_length() < 160:
                p *= R.choice((3, 5, 7, 11, 101, 257, 65537, 1000003))
            if is_prime(p + 1):
                break
        x = R.getrandbits(120)
        got = maths.dlog(5, pow(5, x, p + 1), p + 1)
        self.assertEqual(pow(5, got, p + 1), pow(5, x, p + 1))

    def check_curve(self, p, a, b, P=None):
        c = Curve(p, a % p, b % p)
        P = P or c.point()
        x = R.randrange(2, p // 5)
        Q = c.mul(x, P)
        self.assertEqual(c.mul(maths.ec_dlog(p, a, b, P, Q), P), Q)

    def test_singular_curves(self):
        p = next(p for p in iter(lambda: prime(128), None) if p % 4 == 3)
        self.check_curve(p, 0, 0)                          # a cusp: y^2 = x^3
        smooth = 0
        while not smooth:                                  # a node; its logarithm lives in the field, so p - 1 has to be smooth
            q = 2
            while q.bit_length() < 100:
                q *= R.choice((3, 5, 7, 11, 13, 101, 257, 65537))
            smooth = q + 1 if is_prime(q + 1) and (q + 1) % 4 == 3 else 0
        r = 5                                              # y^2 = (x - r)^2 * (x + 2r), with 3r a square
        while pow(3 * r, (smooth - 1) // 2, smooth) != 1:
            r += 1
        self.check_curve(smooth, -3 * r * r, 2 * r ** 3)

    def test_a_curve_with_as_many_points_as_the_field(self):
        p = 0xa15c4fb663a578d8b2496d3151a946119ee42695e18e13e90600192b1d0abdbb6f787f90c8d102ff88e284dd4526f5f6b6c980bf88f1d0490714b67e8a2a2b77
        a = 0x5e009506fcc7eff573bc960d88638fe25e76a9b6c7caeea072a27dcd1fa46abb15b7b6210cf90caba982893ee2779669bac06e267013486b22ff3e24abae2d42
        b = 0x2ce7d1ca4493b0977f088f6d30d9241f8048fdea112cc385b793bce953998caae680864a7d3aa437ea3ffd1441ca3fb352b0b710bb3f053e980e503be9a7fece
        self.check_curve(p, a, b)

    def test_an_order_with_small_factors_and_one_without(self):
        smooth = 0                                         # y^2 = x^3 + x over p = 3 mod 4 has p + 1 points
        while not smooth:
            q = 4
            while q.bit_length() < 160:
                q *= R.choice((3, 5, 7, 11, 101, 257, 65537, 1000003))
            smooth = q - 1 if is_prime(q - 1) else 0
        self.check_curve(smooth, 1, 0)
        with self.assertRaisesRegex(RuntimeError, "embedding degree is above 12"):
            self.check_curve(2 ** 256 - 2 ** 32 - 977, 0, 7)

    @unittest.skipUnless(AES, "needs PyCryptodome")
    def test_a_gcm_nonce_used_twice(self):
        from Crypto.Cipher import AES as aes
        key, nonce = R.randbytes(16), R.randbytes(12)

        def seal(aad, plain):
            c = aes.new(key, aes.MODE_GCM, nonce=nonce)
            c.update(aad)
            return (aad, *c.encrypt_and_digest(plain))
        one, two = seal(b"header", b"first message, a long one"), seal(b"", b"second message")
        want = seal(b"admin", b"give me the flag")
        self.assertIn(want[2], maths.gcm_forge(one, two, b"admin", want[1]))

    def test_a_knapsack(self):
        w = [R.getrandbits(120) for _ in range(50)]
        bits = [R.getrandbits(1) for _ in w]
        self.assertEqual(maths.subset_sum(w, sum(x for x, b in zip(w, bits) if b)), bits)


if __name__ == "__main__":
    unittest.main()
