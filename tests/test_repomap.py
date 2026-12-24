"""Offline tests for repomap.py: symbol extraction, source file discovery, and repository mapping."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import repomap as R


class TestRepomap(unittest.TestCase):

    def test_python_symbols(self):
        code = (
            "class Agent(BaseAgent):\n"
            "    def __init__(self, name: str, timeout: int = 10):\n"
            "        self.name = name\n"
            "    async def run(self, msg):\n"
            "        pass\n"
            "\n"
            "def helper(a, b=1):\n"
            "    return a + b\n"
            "\n"
            "async def fetch_data(url: str):\n"
            "    pass\n"
        )
        syms = R.symbols("agent.py", code)
        self.assertEqual(len(syms), 5)
        self.assertEqual(syms[0], (0, 1, "class Agent(BaseAgent)"))
        self.assertEqual(syms[1], (1, 2, "def __init__(self, name: str, timeout: int = 10)"))
        self.assertEqual(syms[2], (1, 4, "async def run(self, msg)"))
        self.assertEqual(syms[3], (0, 7, "def helper(a, b=1)"))
        self.assertEqual(syms[4], (0, 10, "async def fetch_data(url: str)"))

    def test_js_ts_symbols(self):
        js_code = (
            "class App {\n"
            "  render() {\n"
            "    return null;\n"
            "  }\n"
            "}\n"
            "function log(msg) {\n"
            "}\n"
            "export const add = (x, y) => x + y;\n"
            "const sub = async (a, b) => a - b;\n"
        )
        js_syms = R.symbols("app.js", js_code)
        self.assertEqual(js_syms[0], (0, 1, "class App"))
        self.assertEqual(js_syms[1], (1, 2, "render()"))
        self.assertEqual(js_syms[2], (0, 6, "function log(msg)"))
        self.assertEqual(js_syms[3], (0, 8, "export const add = (x, y) => x + y;"))
        self.assertEqual(js_syms[4], (0, 9, "const sub = async (a, b) => a - b;"))

        ts_code = (
            "interface User {\n"
            "  id: string;\n"
            "}\n"
            "type ID = string | number;\n"
        )
        ts_syms = R.symbols("types.ts", ts_code)
        self.assertEqual(ts_syms[0], (0, 1, "interface User"))
        self.assertEqual(ts_syms[1], (0, 4, "type ID = string | number;"))

    def test_other_languages(self):
        go_code = (
            "package main\n"
            "type Server struct {\n"
            "}\n"
            "func NewServer() *Server {\n"
            "}\n"
            "func (s *Server) Start() {\n"
            "}\n"
        )
        go_syms = R.symbols("main.go", go_code)
        self.assertEqual(go_syms[0][2], "type Server struct")
        self.assertEqual(go_syms[1][2], "func NewServer() *Server")
        self.assertEqual(go_syms[2][2], "func (s *Server) Start()")

        rust_code = (
            "pub struct Point {\n"
            "}\n"
            "impl Point {\n"
            "    pub fn new() -> Point {\n"
            "    }\n"
            "}\n"
            "pub fn top() {\n"
            "}\n"
        )
        rs_syms = R.symbols("lib.rs", rust_code)
        self.assertEqual(rs_syms[0], (0, 1, "pub struct Point"))
        self.assertEqual(rs_syms[1], (0, 3, "impl Point"))
        self.assertEqual(rs_syms[2], (1, 4, "pub fn new() -> Point"))
        self.assertEqual(rs_syms[3], (0, 7, "pub fn top()"))

        c_code = "int add(int a, int b) {\n    return a + b;\n}\n"
        c_syms = R.symbols("math.c", c_code)
        self.assertEqual(c_syms[0], (0, 1, "int add(int a, int b)"))

        sh_code = "deploy() {\n    echo ok\n}\nfunction backup {\n    echo ok\n}\n"
        sh_syms = R.symbols("script.sh", sh_code)
        self.assertEqual(sh_syms[0], (0, 1, "deploy()"))
        self.assertEqual(sh_syms[1], (0, 4, "function backup"))

    def test_source_files_filtering(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "src"))
            os.makedirs(os.path.join(tmp, "node_modules", "pkg"))
            os.makedirs(os.path.join(tmp, ".hidden"))
            with open(os.path.join(tmp, "src", "app.py"), "w") as f:
                f.write("def run(): pass\n")
            with open(os.path.join(tmp, "src", "notes.txt"), "w") as f:
                f.write("text file\n")
            with open(os.path.join(tmp, "node_modules", "pkg", "index.js"), "w") as f:
                f.write("function ignore() {}\n")
            with open(os.path.join(tmp, ".hidden", "secret.py"), "w") as f:
                f.write("def secret(): pass\n")

            files = R.source_files(tmp)
            self.assertEqual(files, ["src/app.py"])

    def test_git_ls_files_respects_gitignore(self):
        if not shutil.which("git"):
            self.skipTest("git is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init"], cwd=tmp, capture_output=True, check=True)
            subprocess.run(["git", "config", "user.email", "test@test.com"], cwd=tmp, capture_output=True, check=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=tmp, capture_output=True, check=True)
            with open(os.path.join(tmp, ".gitignore"), "w") as f:
                f.write("ignored.py\n")
            with open(os.path.join(tmp, "keep.py"), "w") as f:
                f.write("def keep(): pass\n")
            with open(os.path.join(tmp, "ignored.py"), "w") as f:
                f.write("def ignored(): pass\n")
            subprocess.run(["git", "add", ".gitignore", "keep.py"], cwd=tmp, capture_output=True, check=True)
            files = R.source_files(tmp)
            self.assertIn("keep.py", files)
            self.assertNotIn("ignored.py", files)

    def test_focus_and_truncation(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "alpha.py"), "w") as f:
                f.write("def alpha(): pass\n")
            with open(os.path.join(tmp, "target.py"), "w") as f:
                f.write("def target(): pass\n")

            m_focused = R.repo_map(tmp, focus="target")
            self.assertTrue(m_focused["map"].startswith("target.py"))

            m_trunc = R.repo_map(tmp, max_chars=35)
            self.assertTrue(m_trunc["truncated"])
            self.assertIn("more files (narrow it with focus)", m_trunc["map"])

    def test_files_without_symbols_after(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "a_empty.py"), "w") as f:
                f.write("# no symbols here\n")
            with open(os.path.join(tmp, "b_code.py"), "w") as f:
                f.write("def func(): pass\n")

            res = R.repo_map(tmp)
            map_txt = res["map"]
            code_pos = map_txt.find("b_code.py")
            empty_pos = map_txt.find("a_empty.py")
            self.assertNotEqual(code_pos, -1)
            self.assertNotEqual(empty_pos, -1)
            self.assertLess(code_pos, empty_pos)

    def test_symbols_never_raises(self):
        garbage_inputs = [
            b"\x00\xff\xfe\x01\x02".decode("latin1"),
            "def (((()))):::",
            "class :::::",
            "",
            "   " * 100,
            "fn () -> -> {}{}{}",
        ]
        for g in garbage_inputs:
            for ext in [".py", ".js", ".ts", ".go", ".rs", ".c", ".sh"]:
                res = R.symbols(f"file{ext}", g)
                self.assertIsInstance(res, list)


    def test_a_big_file_is_capped_unless_focused(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "big.py"), "w") as f:
                f.write("".join(f"def f{i}():\n    pass\n" for i in range(50)))
            with open(os.path.join(d, "small.py"), "w") as f:
                f.write("def g():\n    pass\n")
            got = R.repo_map(d, per_file=10)
            self.assertIn("… 40 more", got["map"])
            self.assertIn("def g()", got["map"])
            self.assertIn("def f49()", R.repo_map(d, per_file=10, focus="big")["map"])

if __name__ == "__main__":
    unittest.main()
