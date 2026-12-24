"""The ultrawork loop with a scripted model: plan, do, prove, retry once, verify; and the worker mode end to end."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from agx_env.agents import ultrawork as U

PLAN = json.dumps({"steps": [{"do": "add the function", "prove": "python -c 'import m'"}, {"do": "add its test", "prove": "run the test"}]})


def model(script):
    """A scripted model: `script` maps a keyword in the prompt to a list of replies, used in order."""
    seen = []

    def ask(prompt):
        seen.append(prompt)
        for key, replies in script.items():
            if key in prompt and replies:
                r = replies.pop(0)
                return r if isinstance(r, tuple) else (r, [])
        return "", []
    ask.seen = seen
    return ask


class Plan(unittest.TestCase):
    def test_a_plan_is_read_from_json_a_fence_or_a_list_and_capped(self):
        self.assertEqual(len(U.parse_plan(PLAN, "g")), 2)
        self.assertEqual(U.parse_plan("```json\n" + PLAN + "\n```", "g")[0]["do"], "add the function")
        self.assertEqual(U.parse_plan('[{"do": "one"}]', "g"), [{"do": "one", "prove": ""}])
        many = json.dumps({"steps": [{"do": f"s{i}"} for i in range(20)]})
        self.assertEqual(len(U.parse_plan(many, "g")), U.MAX_PLAN_STEPS)

    def test_an_unreadable_plan_becomes_one_step_of_the_goal(self):
        self.assertEqual(U.parse_plan("I think we should just do it", "the goal"), [{"do": "the goal", "prove": ""}])
        self.assertEqual(U.parse_plan("", "the goal")[0]["do"], "the goal")


class Loop(unittest.TestCase):
    def run_loop(self, script, stat="M m.py"):
        events = []
        res = U.run("make it work", model(script), events.append, lambda: stat)
        return res, events

    def test_every_step_proven_and_the_whole_verified(self):
        res, events = self.run_loop({"Plan this goal": [PLAN], "prove that this step": [("PASS: import ok", ["run_code"]), ("PASS: test green", ["run_code"])],
                                     "Does this fully meet": ["PASS the tests cover it"]})
        self.assertTrue(res["complete"])
        self.assertEqual([r["proven"] for r in res["results"]], [True, True])
        self.assertIn("plan: 2 steps", events)
        self.assertIn("step 2/2: checking", events)

    def test_a_pass_without_a_check_is_not_proven_and_gets_one_retry(self):
        res, events = self.run_loop({"Plan this goal": [PLAN],
                                     "prove that this step": [("PASS looks fine", []), ("PASS now checked", ["run_code"]), ("PASS ok", ["run_code"])],
                                     "Does this fully meet": ["PASS"]})
        self.assertTrue(res["complete"])
        self.assertTrue(any("(again)" in e for e in events))
        self.assertTrue(res["results"][0]["proven"])

    def test_a_pass_that_never_runs_a_check_stays_unproven_and_is_not_complete_proof(self):
        res, _ = self.run_loop({"Plan this goal": [PLAN], "prove that this step": [("PASS fine", [])] * 4, "Does this fully meet": ["PASS"]})
        self.assertEqual([r["proven"] for r in res["results"]], [False, False])
        self.assertIn("passed, not proven", res["summary"])

    def test_a_failed_step_stops_the_run_and_it_cannot_be_complete(self):
        res, events = self.run_loop({"Plan this goal": [PLAN], "prove that this step": [("FAIL: import error", ["run_code"])] * 2,
                                     "Does this fully meet": ["PASS"]})
        self.assertFalse(res["complete"])
        self.assertEqual(len(res["results"]), 1)                 # step 2 never started
        self.assertIn("step 1/2: failed, stopping", events)
        self.assertIn("FAILED: add the function", res["summary"])

    def test_the_retry_is_told_why_the_check_failed(self):
        ask = model({"Plan this goal": [PLAN], "prove that this step": [("FAIL: import error", ["run_code"])] * 2, "Does this fully meet": ["FAIL"]})
        U.run("g", ask, lambda m: None, lambda: "")
        self.assertTrue(any("The last check failed: import error" in p for p in ask.seen))

    def test_final_verification_can_fail_even_when_every_step_passed(self):
        res, _ = self.run_loop({"Plan this goal": [PLAN], "prove that this step": [("PASS", ["run_code"])] * 2, "Does this fully meet": ["FAIL: the edge case is missing"]})
        self.assertFalse(res["complete"])
        self.assertIn("edge case", res["summary"])

    def test_an_empty_change_set_is_told_to_the_verifier(self):
        ask = model({"Plan this goal": [PLAN], "prove that this step": [("PASS", ["run_code"])] * 2, "Does this fully meet": ["FAIL"]})
        U.run("g", ask, lambda m: None, lambda: "")
        self.assertTrue(any("(no files changed)" in p for p in ask.seen))


class WorkerMode(unittest.TestCase):
    def test_the_worker_runs_the_loop_in_its_folder_and_reports_through_the_worker_protocol(self):
        import subprocess
        import tempfile
        from agx_env.agents import worker_main as W
        with tempfile.TemporaryDirectory() as cwd:
            subprocess.run(["git", "-C", cwd, "init", "-q"], check=True)
            replies = iter([PLAN, "did 1", ("PASS ok", ["run_code"]), "did 2", ("PASS ok", ["run_code"]), "PASS all good"])

            class FakeAgent:
                @staticmethod
                def run(messages, **kw):
                    assert kw["cwd"] == cwd and "run_code" in kw["tools"]
                    r = next(replies)
                    text, used = r if isinstance(r, tuple) else (r, [])
                    for name in used:
                        yield "tool_done", {"name": name}
                    yield "delta", text
                    yield "done", ""

            events = []
            old = W.emit
            W.emit = lambda kind, value=None: events.append((kind, value))
            try:
                rc = W.ultrawork_main(FakeAgent, cwd, "You are a worker.\n\nTask: make it work", {"tools": ["run_code", "read_file"], "steps": 5}, [("p", "m")])
            finally:
                W.emit = old
        self.assertEqual(rc, 0)
        kinds = [k for k, _ in events]
        self.assertEqual(kinds[-1], "end")
        self.assertNotIn("error", kinds)
        self.assertIn(("tool", "plan: 2 steps"), events)
        self.assertIn("proven: add the function", [v for k, v in events if k == "delta"][0])


if __name__ == "__main__":
    unittest.main()
