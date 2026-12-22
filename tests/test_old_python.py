"""AGX runs on Python 3.10 and newer. An f-string that only 3.12 can read passes every test on a new computer and stops the
whole program on an older one, so the source itself is checked here, whatever Python runs the tests."""
import glob
import io
import os
import subprocess
import sys
import tokenize
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def sources():
    try:
        out = subprocess.run(["git", "-C", ROOT, "ls-files", "-co", "--exclude-standard", "*.py"], capture_output=True, text=True, timeout=20)
        files = out.stdout.split("\n") if out.returncode == 0 else []
    except OSError:
        files = []
    files = files or [os.path.relpath(p, ROOT) for p in glob.glob(ROOT + "/*.py") + glob.glob(ROOT + "/agx_env/**/*.py", recursive=True)]
    return sorted({f for f in files if f and os.path.isfile(os.path.join(ROOT, f))})


def too_new(text):
    """What Python 3.10 would refuse inside an f-string's braces, as (line, why)."""
    out, stack = [], []                          # stack: the quotes of the f-strings we are inside
    if not hasattr(tokenize, "FSTRING_START"):   # an older Python reads f-strings whole, and refuses them itself
        try:
            compile(text, "source", "exec")
        except SyntaxError as e:
            out.append((e.lineno, e.msg))
        return out
    for t in tokenize.generate_tokens(io.StringIO(text).readline):
        if t.type == tokenize.FSTRING_END:
            stack.pop()
            continue
        if stack and t.type != tokenize.FSTRING_MIDDLE:
            quote = t.string.lstrip("rRbBfFuU")[:1] if t.type in (tokenize.STRING, tokenize.FSTRING_START) else ""
            if "\\" in t.string:
                out.append((t.start[0], "a backslash inside the braces"))
            if quote and any(quote == q for q in stack):
                out.append((t.start[0], "the f-string's own quotes inside the braces"))
            if t.type == tokenize.COMMENT:
                out.append((t.start[0], "a comment inside the braces"))
        if t.type == tokenize.FSTRING_START:
            stack.append(t.string.lstrip("rRbBfFuU"))
    return out


class OldPython(unittest.TestCase):
    def test_no_f_string_needs_a_newer_python(self):
        files = sources()
        self.assertGreater(len(files), 40)
        bad = []
        for f in files:
            with open(os.path.join(ROOT, f), encoding="utf-8") as h:
                bad += [f"{f}:{line}: {why}" for line, why in too_new(h.read())]
        self.assertEqual(bad, [])

    @unittest.skipIf(sys.version_info < (3, 12), "an older Python refuses these by itself")
    def test_the_check_knows_what_is_too_new(self):
        self.assertTrue(too_new("x = f\"{'\\\\n'.join(a)}\"\n"))
        self.assertTrue(too_new('x = f"{a["b"]}"\n'))
        self.assertEqual(too_new("x = f\"{a['b']} \\n {c!r:>{w}}\"\ny = rf'\\w{z}'\n"), [])


if __name__ == "__main__":
    unittest.main()
