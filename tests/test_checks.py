"""Offline tests for checks.py: fast syntax and diagnostics for file edits."""
import datetime as dt
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import checks


class TestChecks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def _file(self, name, content, binary=False):
        p = os.path.join(self.dir, name)
        mode = "wb" if binary else "w"
        encoding = None if binary else "utf-8"
        with open(p, mode, encoding=encoding) as f:
            f.write(content)
        return p

    def test_python_ok(self):
        p = self._file("ok.py", "def add(a, b):\n    return a + b\n")
        self.assertEqual(checks.check_file(p), {"ok": True, "check": "python", "output": ""})

    def test_python_syntax_error(self):
        p = self._file("bad.py", "if x = 1:\n    pass\n")
        res = checks.check_file(p)
        self.assertFalse(res["ok"])
        self.assertEqual(res["check"], "python")
        self.assertIn("line", res["output"])
        self.assertIn("^", res["output"])

    def test_python_indentation_error(self):
        p = self._file("bad_indent.py", "def foo():\npass\n")
        res = checks.check_file(p)
        self.assertFalse(res["ok"])
        self.assertEqual(res["check"], "python")
        self.assertIn("line", res["output"])

    def test_json_ok(self):
        p = self._file("data.json", '{"name": "agx", "items": [1, 2]}')
        self.assertEqual(checks.check_file(p), {"ok": True, "check": "json", "output": ""})

    def test_json_bad(self):
        p = self._file("bad.json", '{\n  "key": \n}')
        res = checks.check_file(p)
        self.assertFalse(res["ok"])
        self.assertEqual(res["check"], "json")
        self.assertIn("line", res["output"])
        self.assertIn("col", res["output"])

    def test_json_empty(self):
        p = self._file("empty.json", "   \n")
        res = checks.check_file(p)
        self.assertEqual(res, {"ok": False, "check": "json", "output": "empty file"})

    def test_bash_ok_and_bad(self):
        if not shutil.which("bash"):
            self.skipTest("bash not available")
        ok_p = self._file("run.sh", "#!/bin/bash\necho 'hello'\n")
        self.assertEqual(checks.check_file(ok_p), {"ok": True, "check": "bash", "output": ""})
        bad_p = self._file("bad.sh", "if [ 1 == 1 ]; then\n")
        res = checks.check_file(bad_p)
        self.assertFalse(res["ok"])
        self.assertEqual(res["check"], "bash")
        self.assertTrue(len(res["output"]) > 0)

    def test_node_ok_and_bad(self):
        if not shutil.which("node"):
            self.skipTest("node not available")
        ok_p = self._file("run.js", "const x = 1;\nfunction get() { return x; }\n")
        self.assertEqual(checks.check_file(ok_p), {"ok": True, "check": "node", "output": ""})
        bad_p = self._file("bad.js", "const x = ;\n")
        res = checks.check_file(bad_p)
        self.assertFalse(res["ok"])
        self.assertEqual(res["check"], "node")
        self.assertTrue(len(res["output"]) > 0)

    def test_html_balanced(self):
        p = self._file("doc.html", "<html><head><title>T</title></head><body><div><span>text</span></div></body></html>")
        self.assertEqual(checks.check_file(p), {"ok": True, "check": "html", "output": ""})

    def test_html_unclosed_div(self):
        p = self._file("bad.html", "<div><p>unclosed div")
        res = checks.check_file(p)
        self.assertFalse(res["ok"])
        self.assertEqual(res["check"], "html")
        self.assertIn("div", res["output"])

    def test_html_unclosed_p_and_li(self):
        p = self._file("forgiving.html", "<ul><li>one<li>two</ul><p>first<p>second")
        self.assertEqual(checks.check_file(p), {"ok": True, "check": "html", "output": ""})

    def test_html_void_tags_fine(self):
        p = self._file("void.html", "<div><br><img src='pic.png' alt='x'></div>")
        self.assertEqual(checks.check_file(p), {"ok": True, "check": "html", "output": ""})

    def test_html_tags_inside_script_ignored(self):
        p = self._file("script.html", "<script><div>const a = 1;</div></script>")
        self.assertEqual(checks.check_file(p), {"ok": True, "check": "html", "output": ""})

    def test_toml_ok_and_bad(self):
        if checks._toml_module() is None:
            self.skipTest("neither tomllib (3.11+) nor the tomli backport is installed")
        ok_p = self._file("ok.toml", 'title = "Config"\n[val]\na = 1\n')
        self.assertEqual(checks.check_file(ok_p), {"ok": True, "check": "toml", "output": ""})
        bad_p = self._file("bad.toml", 'title = [1, 2')
        res = checks.check_file(bad_p)
        self.assertFalse(res["ok"])
        self.assertEqual(res["check"], "toml")

    def test_unknown_extension_returns_none(self):
        p = self._file("file.unknown", "some content")
        self.assertIsNone(checks.check_file(p))

    def test_missing_file(self):
        p = os.path.join(self.dir, "missing.py")
        self.assertEqual(checks.check_file(p), {"ok": False, "check": "file", "output": "no such file"})

    def test_binary_file_returns_none(self):
        p = self._file("data.py", b"def foo():\x00\x01pass", binary=True)
        self.assertIsNone(checks.check_file(p))

    def test_describe(self):
        self.assertEqual(checks.describe(None), "")
        self.assertEqual(checks.describe({"ok": True, "check": "python", "output": ""}), "check ok (python)")
        self.assertEqual(
            checks.describe({"ok": False, "check": "python", "output": "line 12, col 5: bad syntax\nline\n^"}),
            "check failed (python): line 12, col 5: bad syntax",
        )
        self.assertEqual(
            checks.describe({"ok": False, "check": "file", "output": "no such file"}),
            "check failed (file): no such file",
        )


if __name__ == "__main__":
    unittest.main()
