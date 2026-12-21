"""The CTF solver's own logic with scripted models: no network, no real model."""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ctfagent
import ctfengine
import providers

SANDBOX = ctfengine.sandbox_capabilities().get("os_namespace_sandbox")
POOL = [("fake", "one"), ("fake", "two")]


def call(name, **a):
    return "", "", [(name, json.dumps(a))]


class JudgeRules(unittest.TestCase):
    def setUp(self):
        self.j = ctfagent.Judge()

    def test_printed_by_the_challenge_is_confirmed(self):
        self.j.wrote("cat secret")
        self.j.output("here: flag{r34l_0ne}")
        self.assertEqual(self.j.check("flag{r34l_0ne}")[0], "yes")

    def test_a_flag_the_model_typed_first_is_not_proof(self):
        self.j.wrote("echo flag{made_up}")
        time.sleep(0.002)
        self.j.output("flag{made_up}")
        self.assertEqual(self.j.check("flag{made_up}")[0], "no")
        self.assertEqual(self.j.check("flag{made_up}")[0], "maybe")          # insisted on: kept, still not proven

    def test_never_seen_decoy_wrong_and_brute_force(self):
        self.assertEqual(self.j.check("flag{nowhere_seen}")[0], "no")
        self.j.output("flag{this_is_a_fake_flag} flag{good_value}")
        self.assertEqual(self.j.check("flag{this_is_a_fake_flag}")[0], "no")
        self.j.wrong.add("flag{good_value}")
        self.assertEqual(self.j.check("flag{good_value}")[0], "no")
        self.assertEqual(self.j.check("flag{good_value}")[0], "no")          # refused by the platform stays refused
        self.j.output("\n".join(f"flag{{cand_{i}}}" for i in range(20)))
        self.assertEqual(self.j.check("flag{cand_7}")[0], "no")

    def test_handout_flag_is_a_placeholder_when_there_is_a_remote(self):
        j = ctfagent.Judge(remote=True)
        j.handout = "FLAG = 'flag{local_copy}'"
        j.output("FLAG = 'flag{local_copy}'")
        self.assertEqual(j.check("flag{local_copy}")[0], "no")

    def test_a_given_format_is_enforced_and_the_inside_alone_can_prove_it(self):
        j = ctfagent.Judge("CSK{}")
        j.output("the password is s3cr3t_w0rd")
        self.assertEqual(j.check("flag{s3cr3t_w0rd}")[0], "no")
        self.assertEqual(j.check("CSK{s3cr3t_w0rd}")[0], "yes")


@unittest.skipUnless(SANDBOX, "needs bubblewrap")
class Runs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for p in (mock.patch.object(ctfengine, "RUNS_ROOT", self.tmp.name),
                  mock.patch.object(ctfagent, "lineup", lambda local=False: list(POOL))):
            p.start()
            self.addCleanup(p.stop)

    def chal(self, name="c", **kw):
        kw.setdefault("category", "crypto")
        return ctfengine.CTFRun(name, **kw)

    def solve(self, run, script, lanes=1, limit=25, quick=False, **kw):
        """script(prov, model, messages, tools) plays the model. The program that tries the standard attacks beside the
        models (quick) is left out unless a test is about it: it would find these small flags first."""
        t = threading.Timer(limit, run.stop)
        t.start()
        try:
            with mock.patch.object(ctfagent, "ask", lambda p, m, msgs, tools=ctfagent.TOOLS, timeout=0: script(p, m, msgs, tools)), \
                    mock.patch.object(ctfagent.Solve, "quick", ctfagent.Solve.quick if quick else lambda self: None):
                return ctfagent.solve(run, lanes=lanes, **kw)
        finally:
            t.cancel()

    def file(self, text, name="data.txt"):
        p = os.path.join(self.tmp.name, name)
        with open(p, "w") as fh:
            fh.write(text)
        return p

    def test_a_tool_run_then_submit_solves_it_and_the_report_says_how(self):
        run = self.chal(files=[self.file("13 5 0 6")])
        turns = iter([call("python", code="print('fl'+'ag{' + open('data.txt').read().replace(' ','_') + '}')"),
                      call("submit_flag", flag="flag{13_5_0_6}", how="joined the numbers")])
        res = self.solve(run, lambda *a: next(turns))
        self.assertEqual(res["flag"], "flag{13_5_0_6}")
        self.assertIn("joined the numbers", ctfengine.read_report("c"))

    def test_there_is_no_step_limit_and_silence_does_not_end_it(self):
        n = [0]

        def script(*a):
            n[0] += 1
            if n[0] < 90:
                return ("thinking", "", []) if n[0] % 2 else call("note", text=f"idea {n[0]}")
            return call("shell", command="printf 'flag{%s}' late_one") if n[0] == 90 else call("submit_flag", flag="flag{late_one}", how="x")
        run = self.chal(max_steps=2)
        res = self.solve(run, script)
        self.assertGreater(n[0], 90)
        self.assertFalse(res["solved"])
        self.assertIn("flag{late_one}", run.bb.possible)

    def test_a_broken_model_is_rested_and_the_next_one_takes_over(self):
        used = []

        def script(p, m, *_):
            used.append(m)
            if m == "one":
                raise providers.RateLimited("rate limited", 500)
            return call("shell", command="rev data.txt") if used.count("two") == 1 else call("submit_flag", flag="flag{backwards}", how="rev")
        res = self.solve(self.chal(files=[self.file("}sdrawkcab{galf")]), script)
        self.assertEqual(res["flag"], "flag{backwards}")
        self.assertEqual(used.count("one"), 1)

    def test_two_solvers_share_notes_and_one_flag_stops_both(self):
        heard = threading.Event()

        def script(p, m, msgs, tools):
            if m == "one":
                time.sleep(0.05)
                return call("note", text="key is 7") if not heard.is_set() else call("shell", command="sleep 60")
            if any("key is 7" in str(x.get("content")) for x in msgs[1:]):
                heard.set()
                return call("shell", command="tr a-z n-za-m < data.txt") if "tool" not in [x["role"] for x in msgs] \
                    else call("submit_flag", flag="flag{shared}", how="rot13")
            time.sleep(0.05)
            return "waiting", "", []
        t0 = time.time()
        res = self.solve(self.chal(files=[self.file("synt{funerq}")]), script, lanes=2)
        self.assertEqual(res["flag"], "flag{shared}")
        self.assertLess(time.time() - t0, 20)

    def test_a_standard_weakness_needs_no_model(self):
        def script(p, m, msgs, tools):
            time.sleep(0.2)
            return "thinking", "", []
        key, lines = b"\x91\x05\xe2\x7c\x33", []
        note = b"The night guard writes a note every evening. Tonight it says that flag{no_model_used} is the word for the door."
        run = self.chal(files=[self.file(bytes(b ^ key[i % 5] for i, b in enumerate(note)).hex())])
        with mock.patch.object(ctfengine, "CTF_VENV", os.path.join(self.tmp.name, "not-set-up")):       # a fresh install has none
            res = self.solve(run, script, quick=True, verbose=lines.append)
        self.assertEqual(res["flag"], "flag{no_model_used}")
        self.assertIn("XOR", run.bb.how)
        self.assertTrue(any(x.startswith("quick · XOR") for x in lines), lines)

    def test_what_it_finds_without_a_flag_is_a_note_for_the_models(self):
        seen = []

        def script(p, m, msgs, tools):
            time.sleep(0.05)
            seen.extend(str(x.get("content")) for x in msgs[1:] if "meet me at the old mill" in str(x.get("content")))
            if seen:
                run.stop()
            return "thinking", "", []
        text = "this is the secret message and you must meet me at the old mill with the key"
        run = self.chal(files=[self.file(text[::-1])])
        res = self.solve(run, script, quick=True)
        self.assertFalse(res["solved"])
        self.assertIn("A standard attack gave something", seen[0])

    def test_a_silent_model_does_not_hold_up_the_solve(self):
        used = []

        def script(p, m, msgs, tools):
            used.append(m)
            if m == "one":
                time.sleep(8)
                return "too late", "", []
            return call("shell", command="rev data.txt") if used.count("two") == 1 else call("submit_flag", flag="flag{quick_answer}", how="rev")
        t0 = time.time()
        with mock.patch.object(ctfagent, "HEDGE", 0.5):
            res = self.solve(self.chal(files=[self.file("}rewsna_kciuq{galf")]), script)
        self.assertEqual(res["flag"], "flag{quick_answer}")
        self.assertLess(time.time() - t0, 6)

    def test_a_wrong_flag_is_never_accepted_again_and_notes_carry_over(self):
        path = self.file("aa flag{first_layer} bb")
        one = self.solve(self.chal(files=[path]), lambda *a: call("submit_flag", flag="flag{first_layer}", how="strings"))
        self.assertEqual(one["flag"], "flag{first_layer}")
        os.remove(path)                                                      # the run keeps its own copy
        run, opts = ctfagent.reopen("c", wrong="flag{first_layer}")
        seen = []

        def script(p, m, msgs, tools):
            seen.append(msgs[1]["content"])
            if len(seen) == 3:
                run.stop()
            return call("submit_flag", flag="flag{first_layer}", how="again")
        res = self.solve(run, script)
        self.assertFalse(res["solved"])
        self.assertIn("refused these", seen[0])
        self.assertTrue(os.path.isfile(os.path.join(run.workspace, "data.txt")))
        self.assertIsNone(ctfagent.reopen("../../etc"))

    def test_a_long_conversation_is_cut_but_calls_keep_their_results(self):
        solve = ctfagent.Solve(self.chal(), lanes=1)
        solve.task = "t"
        lane = ctfagent.Lane(solve, 0, 0)
        lane.fresh()
        for i in range(60):
            lane.msgs.append({"role": "assistant", "content": "", "tool_calls": [
                {"id": f"id{i}", "type": "function", "function": {"name": "python", "arguments": json.dumps({"code": "x" * 4000})}}]})
            lane.msgs.append({"role": "tool", "tool_call_id": f"id{i}", "content": "y" * 9000})
        lane.trim("local")
        self.assertLess(sum(len(str(m)) for m in lane.msgs), ctfagent.BUDGET["local"] * 1.6)
        calls = {c["id"] for m in lane.msgs for c in m.get("tool_calls") or []}
        results = {m["tool_call_id"] for m in lane.msgs if m["role"] == "tool"}
        self.assertEqual(calls, results)
        for m in lane.msgs:
            for c in m.get("tool_calls") or []:
                json.loads(c["function"]["arguments"])

    def test_only_tools_that_are_here_are_named(self):
        bin_ = os.path.join(self.tmp.name, "bin")
        os.makedirs(bin_)
        for n in ("padbuster", "sstimap"):
            with open(os.path.join(bin_, n), "w") as fh:
                fh.write("#!/bin/sh\n")
            os.chmod(os.path.join(bin_, n), 0o755)
        self.assertIn("padbuster (CBC padding oracles", ctfagent.kit("crypto", bin_))
        self.assertNotIn("sage", ctfagent.kit("crypto", bin_))
        self.assertIn("sstimap", ctfagent.kit("web", bin_))
        self.assertEqual(ctfagent.kit("pwn", bin_), "")
        self.assertEqual(ctfagent.kit("no such kind", bin_), "")

    def test_the_box(self):
        box = ctfagent.Box(os.path.join(self.tmp.name, "w"), network=True)
        self.addCleanup(box.close)
        rc, out, _ = box.run("echo begun; sleep 9", timeout=1)
        self.assertIsNone(rc)
        self.assertIn("begun", out)                                          # output before the limit is kept
        self.assertEqual(box.run("head -c 300 /dev/urandom")[0], 0)          # binary output does no harm
        self.assertIn("nameserver", box.run("cat /etc/resolv.conf")[1])
        self.assertNotEqual(box.run(f"ls {os.path.expanduser('~/.ssh')} {os.path.expanduser('~/.agx')}")[0], 0)
        self.assertNotIn("_KEY", box.run("env")[1])
        rc, _, log = box.background("while :; do echo tick; sleep 0.2; done")
        self.assertIsNone(rc)
        self.assertIn("tick", box.run(f"cat {log}")[1])

    def test_files_cannot_be_written_outside_the_folder(self):
        solve = ctfagent.Solve(self.chal(), lanes=1)
        solve.task = "t"
        lane = ctfagent.Lane(solve, 0, 0)
        for p in ("../../evil", "/etc/evil", "/work/../../evil"):
            lane.tool("write_file", json.dumps({"path": p, "content": "x"}))
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "evil")))
        self.assertEqual(lane.tool("write_file", json.dumps({"path": "/work/a/b.py", "content": "x"})), "written")
        self.assertTrue(os.path.isfile(os.path.join(lane.dir, "a/b.py")))


if __name__ == "__main__":
    unittest.main()
