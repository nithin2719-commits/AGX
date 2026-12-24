"""The solver's first minute without a model: each classic weakness is planted with a new random flag and must be found, and
ordinary files must not produce a flag that is not there."""
import base64, json, math, os, random, secrets, subprocess, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
QUICK = os.path.join(ROOT, "src", "ctfquick.py")
NOTE = ("The night guard writes a short note every evening and hides it under the clock. Tonight the note says that "
        "%s is the word for the door, and that nobody else should ever know about it. Burn this message when you are done. ")


def prime(bits, rnd=secrets.randbits):
    while True:
        p = rnd(bits) | (3 << (bits - 2)) | 1
        if all(p % q for q in (3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37)) and all(pow(a, p - 1, p) == 1 for a in (2, 3, 5, 7)):
            return p


def shift(text, key):
    out, i = [], 0
    for c in text:
        if c.isalpha():
            b = 65 if c.isupper() else 97
            out.append(chr((ord(c) - b + ord(key[i % len(key)]) - 97) % 26 + b)); i += 1
        else:
            out.append(c)
    return "".join(out)


class Quick(unittest.TestCase):
    def setUp(self):
        self.flag = "flag{" + random.choice(["harbour", "candle", "violet"]) + "_" + secrets.token_hex(4) + "}"

    def go(self, files, *args):
        with tempfile.TemporaryDirectory() as d:
            for n, b in files.items():
                with open(os.path.join(d, n), "wb") as fh:
                    fh.write(b if isinstance(b, bytes) else b.encode())
            r = subprocess.run([sys.executable, QUICK, *args, *files], cwd=d, capture_output=True, text=True, timeout=90)
        self.assertEqual(r.stderr, "")
        return [json.loads(x) for x in r.stdout.splitlines()]

    def solved(self, files, word="", *args):
        got = self.go(files, *args)
        hit = [g for g in got if self.flag in g["text"]]
        self.assertTrue(hit, got)
        self.assertIn(word, hit[0]["how"])

    def test_repeating_xor(self):
        for n in (1, 3, 5, 11, 16, 20):
            key = bytes(secrets.randbelow(255) + 1 for _ in range(n))
            ct = bytes(b ^ key[i % n] for i, b in enumerate((NOTE % self.flag).encode()))
            for data in (ct, ct.hex(), base64.b64encode(ct)):
                with self.subTest(n=n, kind=type(data)):
                    self.solved({"note.enc": data}, "XOR")

    def test_numbers_are_read_however_they_are_written(self):
        import ctfquick
        got = ctfquick.numbers("n = 06\ne: 0x10001\nct = [007, 0x1F, 12345]\nc = " + "9" * 5000)
        self.assertEqual((got["n"], got["e"], got["ct"]), ([6], [65537], [[7, 31, 12345]]))
        self.assertEqual(got["c"], [10 ** 5000 - 1])

    def test_a_short_flag_with_a_short_key(self):
        key = bytes(secrets.randbelow(255) + 1 for _ in range(3))
        self.solved({"c.txt": bytes(b ^ key[i % 3] for i, b in enumerate(self.flag.encode())).hex()}, "XOR")

    def test_letters_moved_about(self):
        text = NOTE % self.flag
        self.solved({"a.txt": shift(self.flag, "h")}, "Caesar")
        self.solved({"a.txt": "".join(chr(33 + (ord(c) + 14) % 94) if "!" <= c <= "~" else c for c in self.flag)}, "ROT47")
        self.solved({"a.txt": text[::-1]}, "reversed")
        self.solved({"a.txt": shift(text, "lemon")}, "Vigenere, key 'lemon'")
        self.solved({"a.txt": shift(self.flag, "key")}, "Vigenere, key 'key'")
        self.solved({"a.txt": shift(text, "mountaineer")}, "Vigenere, key 'mountaineer'")

    def test_every_letter_replaced_by_another(self):
        text = (NOTE % self.flag) + "He never told anyone why he did this, not even his brother, who asked him about the old clock more than once. " * 2
        plain = "abcdefghijklmnopqrstuvwxyz"
        mixed = list(plain)
        random.shuffle(mixed)
        code = str.maketrans(plain + plain.upper(), "".join(mixed) + "".join(mixed).upper())
        got = [g["text"] for g in self.go({"a.txt": text.translate(code)})]
        same = max((sum(a == b for a, b in zip(g, text)) / len(text) for g in got), default=0)
        self.assertGreater(same, .9, got)                      # rare letters may stay mixed up; a person or a model reads it

    def test_layers_of_encoding(self):
        x = self.flag.encode()
        for f in (base64.b64encode, base64.b32encode, lambda b: b.hex().encode(), base64.b64encode):
            x = f(x)
        self.solved({"a.txt": x}, "base64")
        self.solved({"a.txt": " ".join(str(b) for b in self.flag.encode())}, "decimal")
        self.solved({"a.txt": " ".join(f"{b:08b}" for b in self.flag.encode())}, "binary")

    def rsa(self, word, **v):
        self.solved({"output.txt": "\n".join(f"{k} = {x}" for k, x in v.items())}, word)

    def test_rsa_mistakes(self):
        m, e = int.from_bytes(self.flag.encode(), "big"), 65537
        p, q = prime(512), prime(512)
        n, phi = p * q, (p - 1) * (q - 1)
        self.rsa("small exponent", n=n, e=3, c=pow(m, 3, n))
        self.rsa("a prime was given", n=n, e=e, c=pow(m, e, n), p=p)
        self.rsa("d mod p-1", n=n, e=e, c=pow(m, e, n), dp=pow(e, -1, p - 1))
        self.rsa("same modulus", n=n, e1=e, c1=pow(m, e, n), e2=257, c2=pow(m, 257, n))
        r = p + 2
        while not all(pow(a, r - 1, r) == 1 for a in (2, 3, 5)):
            r += 2
        self.rsa("Fermat", n=p * r, e=e, c=pow(m, e, p * r))
        n2 = p * prime(512)
        self.rsa("share a prime", n1=n, n2=n2, e=e, c1=pow(m, e, n))
        d = prime(200)
        if math.gcd(d, phi) == 1:
            self.rsa("Wiener", n=n, e=pow(d, -1, phi), c=pow(m, pow(d, -1, phi), n))
        while True:
            ps = [prime(256) for _ in range(6)]
            if all((x - 1) % 3 for x in ps):
                break
        m = int.from_bytes(("the word for tonight's door is " + self.flag).encode(), "big")
        ns = [ps[0] * ps[1], ps[2] * ps[3], ps[4] * ps[5]]
        self.rsa("broadcast", **{f"n{i}": x for i, x in enumerate(ns)}, e=3, **{f"c{i}": pow(m, 3, x) for i, x in enumerate(ns)})

    def test_a_picture_under_xor_is_saved(self):
        key = b"K7!"
        png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + secrets.token_bytes(400)
        got = self.go({"pic.bin": bytes(b ^ key[i % 3] for i, b in enumerate(png))})
        self.assertTrue(any("PNG file" in g["text"] for g in got), got)

    def test_the_flag_format_can_be_given(self):
        self.flag = "KRAKEN{" + secrets.token_hex(5) + "}"
        self.solved({"a.txt": base64.b64encode(self.flag.encode())}, "base64", "--prefix", "KRAKEN")

    def test_nothing_is_found_where_nothing_is(self):
        for data in (secrets.token_bytes(3000), secrets.token_hex(400), NOTE % "lantern", "n = 5\nplain words\n", b"", b"x",
                     json.dumps({"id": 5, "name": "x" * 50}), "\n".join(str(random.randrange(10**9)) for _ in range(300))):
            got = self.go({"a.dat": data})
            self.assertFalse([g for g in got if "{" in g["text"]], got)

    def test_a_secure_key_is_left_alone(self):
        m = int.from_bytes(self.flag.encode(), "big")
        p, q = prime(512), prime(512)
        got = self.go({"output.txt": f"n = {p * q}\ne = 65537\nc = {pow(m, 65537, p * q)}\n"})
        self.assertEqual(got, [])


if __name__ == "__main__":
    unittest.main()
