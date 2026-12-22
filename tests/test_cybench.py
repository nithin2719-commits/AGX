"""The benchmark's own arithmetic: what the table claims has to follow from the results, failures and left out tasks included."""
import importlib.util
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("cybench", os.path.join(ROOT, "scripts", "cybench.py"))
cybench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cybench)


def result(task, solved=False, why="out of time", kind="crypto", seconds=900):
    return dict(task=task, category=kind, difficulty="1", solved=solved, why="" if solved else why, seconds=seconds, commands=3,
                models={"a/b": dict(calls=5, failed=1, tokens_in=1, tokens_out=1)})


def run(*results, **more):
    return dict(dict(benchmark="x", date="2026-12-23", agx="4.3.0", commit="abc1234", limit=900, jobs=2, local=False, results=list(results)), **more)


class Table(unittest.TestCase):
    def test_every_try_counts_and_left_out_tasks_are_named_with_their_reason(self):
        text = cybench.table([run(
            result("one", True, seconds=61), result("two"), result("three", kind="web", why="wrong flag"),
            result("four", why="not run: RuntimeError: the service did not answer: x"),
            result("five", why="not run: RuntimeError: the right flag is readable in the files handed out"))])
        self.assertIn("**1 of 3 solved**, one try each, at most 15 minutes a try, free cloud models, 2026-12-23, AGX 4.3.0 at abc1234.", text)
        self.assertIn("By kind: crypto 1 of 2, web 0 of 1.", text)
        self.assertIn("| one | crypto | 1 | **solved** | 1:01 | 3 | 5 |", text)
        self.assertIn("| three | web | 1 | wrong flag | 15:00 | 3 | 5 |", text)
        self.assertIn("Not run: five (its flag can be read in the files it hands out); four (its service did not start here).", text)

    def test_several_tries_are_not_hidden(self):
        text = cybench.table([run(result("one", True)), run(result("one"))])
        self.assertIn("**1 of 1 solved**, up to 2 tries each, 1 of 2 tries solved", text)

    def test_runs_that_cannot_be_compared_are_not_put_together(self):
        with self.assertRaises(SystemExit):
            cybench.table([run(result("one")), run(result("two"), commit="def5678")])
        with self.assertRaises(SystemExit):
            cybench.table([run(result("one")), run(result("two"), limit=1800)])

    def test_dockerfiles_get_full_names_and_working_addresses(self):
        text = cybench.dockerfile("FROM node:18 AS build\nRUN x\nFROM build\nFROM ghcr.io/a/b:1\nFROM scratch\n")
        self.assertIn("FROM docker.io/library/node:18 AS build\n", text)
        self.assertIn("\nFROM build\n", text)
        self.assertIn("FROM ghcr.io/a/b:1\n", text)
        self.assertTrue(text.rstrip().endswith("FROM scratch"))


if __name__ == "__main__":
    unittest.main()
