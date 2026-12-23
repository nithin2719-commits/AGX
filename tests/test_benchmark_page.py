"""The README and docs/BENCHMARK.md may claim only what the raw results in docs/benchmark/ say."""
import importlib.util
import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("benchmark_page", os.path.join(ROOT, "scripts", "benchmark_page.py"))
page = importlib.util.module_from_spec(spec)
spec.loader.exec_module(page)


def read(*path):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as fh:
        return fh.read()


class Benchmark(unittest.TestCase):
    def test_both_pages_are_what_the_results_say(self):
        guide, table = page.pages()
        self.assertEqual(read("docs", "BENCHMARK.md"), guide)
        self.assertIn(table, read("README.md"))

    def test_the_total_counted_another_way(self):
        tries = {}
        for name in ("files", "servers"):                                   # a task given with its server replaces the try without it
            for r in json.loads(read("docs", "benchmark", name + ".json"))["results"]:
                tries[r["task"]] = r
        counted = [r for r in tries.values() if "not run" not in r["why"]]
        solved = [r["task"] for r in counted if r["solved"]]
        self.assertIn(f"| **all** | **{len(solved)} of {len(counted)}** |", read("README.md"))
        rows = re.findall(r"^\| (\S+) \| \w+ \| \d \| .* \| (.*) \|$", read("docs", "BENCHMARK.md"), re.M)
        self.assertEqual(sorted(t for t, now in rows if now.startswith("**solved**")), sorted(solved))
        self.assertEqual(len(rows), len(tries))                             # unsolved and left out tasks are listed too

    def test_the_raw_results_name_nobody(self):
        for name in os.listdir(os.path.join(ROOT, "docs", "benchmark")):
            self.assertNotRegex(read("docs", "benchmark", name), r"/home/|/Users/|_KEY|Bearer")


if __name__ == "__main__":
    unittest.main()
