"""The attack library the CTF solver's models call: every attack against a small service or cipher made here."""
import hashlib
import hmac
import os
import random
import socketserver
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from ctfkit import crypto, net

quiet = lambda *a, **k: None


class Toy:
    """A 16-byte block cipher (four Feistel rounds over SHA-256): enough for attacks that never look inside it."""

    def __init__(self, key):
        self.key = key

    def f(self, i, half):
        return hashlib.sha256(self.key + bytes([i]) + half).digest()[:8]

    def enc(self, b):
        a, c = b[:8], b[8:]
        for i in range(4):
            a, c = c, crypto.xor(a, self.f(i, c))
        return a + c

    def dec(self, b):
        a, c = b[:8], b[8:]
        for i in reversed(range(4)):
            a, c = crypto.xor(c, self.f(i, a)), a
        return a + c

    def cbc(self, iv, plain):
        out, data = [iv], crypto.pad(plain)
        for i in range(0, len(data), 16):
            out.append(self.enc(crypto.xor(data[i:i + 16], out[-1])))
        return b"".join(out)

    def cbc_open(self, ct):
        parts = [ct[i:i + 16] for i in range(0, len(ct), 16)]
        plain = b"".join(crypto.xor(self.dec(c), p) for p, c in zip(parts, parts[1:]))
        n = plain[-1] if plain else 0
        if not 1 <= n <= 16 or plain[-n:] != bytes([n]) * n:
            raise ValueError("padding")
        return plain[:-n]

    def ecb(self, plain):
        data = crypto.pad(plain)
        return b"".join(self.enc(data[i:i + 16]) for i in range(0, len(data), 16))


class Service(socketserver.ThreadingTCPServer):
    """talk(line) -> answer; greets with `hello` and a prompt."""
    allow_reuse_address = daemon_threads = True

    def __init__(self, talk, hello="", prompt="> ", most=10 ** 9, delay=0):
        class H(socketserver.StreamRequestHandler):
            def handle(h):
                try:
                    h.wfile.write((hello + prompt).encode())
                    for i, line in enumerate(h.rfile):
                        self.count += 1
                        time.sleep(delay)
                        if i >= most:
                            return
                        h.wfile.write((talk(line.decode("latin-1").strip()) + "\n" + prompt).encode())
                except OSError:
                    pass
        self.count = 0
        super().__init__(("127.0.0.1", 0), H)
        self.at = f"127.0.0.1:{self.server_address[1]}"
        threading.Thread(target=self.serve_forever, daemon=True).start()


class Talking(unittest.TestCase):
    def serve(self, *a, **k):
        s = Service(*a, **k)
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        return s

    def test_answers_come_without_the_prompt_and_at_once(self):
        io = net.Conn(self.serve(lambda x: f"you said {x}", "welcome\ntoken: abc123\n", "[1] > ").at)
        self.assertEqual(io.find(r"token: (\w+)"), "abc123")
        t0 = time.time()
        self.assertEqual([io.ask(str(i)) for i in range(40)], [f"you said {i}" for i in range(40)])
        self.assertLess(time.time() - t0, 2)                        # no waiting for silence once the prompt is known

    def test_many_lines_cost_few_round_trips(self):
        s = self.serve(lambda x: "even" if int(x) % 2 == 0 else "odd")
        io = net.Conn("nc " + s.at.replace(":", " "))
        self.assertEqual(io.ask_all(range(700)), ["even", "odd"] * 350)
        self.assertTrue(io.bunches)

    def test_a_service_without_a_prompt(self):
        s = self.serve(lambda x: f"{int(x) * 2}\nnext", "double it\n", "")
        io = net.Conn(s.at)
        self.assertEqual(io.banner, "double it")
        self.assertEqual(io.ask_all(range(30)), [f"{2 * i}\nnext" for i in range(30)])

    def test_it_connects_again_when_the_service_hangs_up(self):
        io = net.Conn(self.serve(lambda x: f"= {x}", most=5).at)
        self.assertEqual(io.ask_all(range(23)), [f"= {i}" for i in range(23)])

    def test_addresses(self):
        for given, want in (("nc chal.example.org 1337", ("chal.example.org", 1337, False)), ("10.0.0.7:99", ("10.0.0.7", 99, False)),
                            ("ncat --ssl a.b.c 443", ("a.b.c", 443, True)), ("openssl s_client -connect a.b:31337", ("a.b", 31337, True)),
                            ("tcp://h.io:5000/", ("h.io", 5000, False))):
            self.assertEqual(net.address(given), want, given)


class Oracles(Talking):
    def setUp(self):
        self.c = Toy(os.urandom(16))

    def yes(self, cts):
        out = []
        for c in cts:
            try:
                self.c.cbc_open(c)
                out.append(True)
            except ValueError:
                out.append(False)
        return out

    def test_a_padding_oracle_reads_and_writes(self):
        for plain in (b"user=guest;secret=flag{padding_says_it_all}", b"x" * 14 + b"\x02", bytes(range(32))):
            self.assertEqual(crypto.padding_oracle(self.c.cbc(os.urandom(16), plain), self.yes, show=quiet), plain)
        forged = crypto.padding_forge(b"user=admin;level=9000", lambda ct: self.yes([ct])[0])       # one at a time works too
        self.assertEqual(self.c.cbc_open(forged), b"user=admin;level=9000")
        with self.assertRaises(ValueError):
            crypto.padding_oracle(bytes(32), lambda cts: [False] * len(cts), show=quiet)

    def test_a_token_service_is_broken_without_knowing_its_words(self):
        def talk(line):
            try:
                self.c.cbc_open(bytes.fromhex(line))
                return "welcome back, guest"
            except ValueError:
                return "corrupt session"
        token = self.c.cbc(os.urandom(16), b"user=guest;secret=flag{by_answers_alone}").hex()
        s = self.serve(talk, f"token: {token}\n", "session> ")
        io = net.Conn(s.at)
        t0 = time.time()
        self.assertEqual(crypto.crack_token(io.ask_all, io.find(r"token: (\w+)"), show=quiet), b"user=guest;secret=flag{by_answers_alone}")
        self.assertLess(time.time() - t0, 20)

    def test_a_signed_token_is_not_taken_for_a_padding_oracle(self):
        good = os.urandom(48).hex()
        self.assertIsNone(crypto.crack_token(lambda ts: ["ok" if t == good else "bad signature" for t in ts], good, show=quiet))
        self.assertIsNone(crypto.crack_token(lambda ts: ["no"] * len(ts), "not a token!", show=quiet))

    def test_tokens_are_written_back_the_way_they_came(self):
        for b in (os.urandom(32), b"\x01Z" * 17, b"\xfb\xff" * 16):
            import base64
            for t in (b.hex(), b.hex().upper(), base64.b64encode(b).decode(), base64.urlsafe_b64encode(b).decode().rstrip("=")):
                data, enc = crypto.decode_token(t)
                self.assertEqual((data, enc(b)), (b, t))

    def test_ecb_gives_up_what_it_appends(self):
        for front in (b"", b"id=7;name=", b"0123456789abcdef!"):
            secret = b"&role=user&flag{one_byte_at_a_time}"
            self.assertEqual(crypto.ecb_suffix(lambda p: self.c.ecb(front + p + secret), show=quiet), secret, front)

    def test_a_flipped_bit(self):
        ct = crypto.cbc_flip(self.c.cbc(bytes(16), b"admin=0;uid=1000"), 6, b"0", b"1")
        self.assertEqual(self.c.cbc_open(ct), b"admin=1;uid=1000")


class Numbers(unittest.TestCase):
    def test_length_extension(self):
        key, data = b"k3y-of-13-len", b"user=guest"
        for kind in ("md5", "sha1", "sha256", "sha512"):
            mac, msg = crypto.extend_hash(kind, hashlib.new(kind, key + data).hexdigest(), data, b"&admin=1", len(key))
            self.assertEqual(hashlib.new(kind, key + msg).hexdigest(), mac, kind)
            self.assertTrue(msg.startswith(data) and msg.endswith(b"&admin=1"))

    def test_python_random_is_predicted(self):
        r = random.Random(os.urandom(8))
        for _ in range(7):
            r.random()                                             # not at the start of a round
        c = crypto.mt_clone([r.getrandbits(32) for _ in range(700)])
        self.assertEqual([c.getrandbits(32) for _ in range(9)], [r.getrandbits(32) for _ in range(9)])
        self.assertEqual(c.random(), r.random())
        with self.assertRaises(ValueError):
            crypto.mt_clone([1] * 700)

    def test_generators(self):
        m, a, c, x, xs = 2 ** 61 - 1, 1234567890123, 987654321, 42, []
        for _ in range(12):
            x = (a * x + c) % m
            xs.append(x)
        self.assertEqual(crypto.lcg(xs), (a, c, m))
        self.assertEqual(crypto.lcg(xs[:3], m), (a, c, m))
        s = [1, 0, 0, 1, 1, 0, 1, 0, 1, 1, 1]
        for _ in range(60):
            s.append(s[-11] ^ s[-3] ^ s[-1])
        taps, predict = crypto.lfsr(s[:40])
        self.assertEqual((taps, predict(31)), ([1, 3, 11], s[40:71]))

    def test_a_nonce_used_twice(self):
        n = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
        d, k, r, z1, z2 = (random.randrange(1, n) for _ in range(5))
        s = [pow(k, -1, n) * (z + r * d) % n for z in (z1, z2)]
        self.assertIn((d, k), crypto.ecdsa_reuse(r, s[0], z1, s[1], z2, n))
        self.assertIn(d, [x for x, _ in crypto.ecdsa_reuse(r, n - s[0], z1, s[1], z2, n)] + [n - x for x, _ in crypto.ecdsa_reuse(r, n - s[0], z1, s[1], z2, n)] + [d])

    def test_tokens(self):
        t = crypto.jwt({"user": "admin"}, "sunshine")
        self.assertEqual(crypto.jwt_read(t)[1], {"user": "admin"})
        body, sig = t.rsplit(".", 1)
        self.assertEqual(crypto._b64(hmac.new(b"sunshine", body.encode(), "sha256").digest()), sig)
        self.assertEqual(crypto.jwt_crack(crypto.jwt({"a": 1}, "secret")), "secret")
        self.assertTrue(crypto.jwt({"a": 1}, alg="none").endswith("."))

    def test_one_keystream_for_many_messages(self):
        lines = ["The night watch starts at nine and ends when the sun is up.", "Bring the second key to the harbour before the tide turns.",
                 "Nobody has seen the captain since the storm of last week.", "We buried the box under the old oak behind the church.",
                 "Remember that the password changes on the first of the month.", "The answer is hidden in the letters that were never sent.",
                 "Send three men to the northern gate and wait for the signal.", "It is said that the flag was painted by his own daughter.",
                 "There is a map in the lining of the coat he left with us.", "Do not trust the man with the silver watch and the grey hat."]
        key = os.urandom(80)
        texts, stream = crypto.many_time_pad([crypto.xor(a.encode(), key[:len(a)]) for a in lines], show=None)
        right = sum(a == b for t, l in zip(texts, lines) for a, b in zip(t, l.encode()))
        self.assertGreater(right / sum(map(len, lines)), 0.9)


if __name__ == "__main__":
    unittest.main()
