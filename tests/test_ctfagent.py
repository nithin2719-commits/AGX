"""The CTF solver's own logic with scripted models: no network, no real model."""
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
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

    def test_a_bare_value_is_a_flag_only_when_the_challenge_says_so(self):
        for words, verdict in (("Recover the key and get the flag.", "no"), ("The flag is the md5 of the file.", "yes"),
                               ("Find the password. Note: no flag format here", "yes"), ("The admin password is the flag", "yes")):
            j = ctfagent.Judge(words=words)
            j.output("key = 21394454789003874661441386357")
            self.assertEqual(j.check("21394454789003874661441386357")[0], verdict, words)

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
            with mock.patch.object(ctfagent, "ask", lambda p, m, msgs, tools=ctfagent.TOOLS, **kw: script(p, m, msgs, tools)), \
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
        said = threading.Event()

        def script(p, m, msgs, tools):
            time.sleep(0.05)
            if any("key is 7" in str(x.get("content")) for x in msgs[1:] if x["role"] == "user"):              # told by the other one
                return call("shell", command="tr a-z n-za-m < data.txt") if "tool" not in [x["role"] for x in msgs] \
                    else call("submit_flag", flag="flag{shared}", how="rot13")
            if not said.is_set():
                said.set()
                return call("note", text="key is 7")
            return call("shell", command="sleep 60") if any("key is 7" in str(x.get("tool_calls")) for x in msgs) else ("waiting", "", [])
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

    def test_with_no_model_at_all_the_standard_attacks_still_run(self):
        """No key and no network: a classic weakness is still found, and otherwise it says what is missing."""
        key = b"\x91\x05\xe2\x7c\x33"
        note = b"The night guard writes a note every evening. Tonight it says that flag{nobody_to_ask} is the word for the door."
        for text, flag in ((bytes(b ^ key[i % 5] for i, b in enumerate(note)).hex(), "flag{nobody_to_ask}"), ("nothing to see here", None)):
            lines, run = [], self.chal(files=[self.file(text)])
            with mock.patch.object(ctfagent, "lineup", lambda local=False: []):
                res = ctfagent.solve(run, verbose=lines.append)
            self.assertEqual(res["flag"] or None, flag, lines)
            self.assertEqual(any("add a free key" in x for x in lines), flag is None, lines)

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

    def test_a_third_model_is_asked_when_two_are_silent_and_a_prompt_one_goes_first(self):
        pool = [("fake", n) for n in ("one", "two", "three", "four")]

        def script(p, m, msgs, tools):
            if m != "three":
                time.sleep(8)
                return "too late", "", []
            return call("shell", command="rev data.txt") if len(msgs) < 3 else call("submit_flag", flag="flag{third_answer}", how="rev")
        t0 = time.time()
        with mock.patch.object(ctfagent, "HEDGE", 0.4), mock.patch.object(ctfagent, "lineup", lambda local=False: list(pool)):
            res = self.solve(self.chal(files=[self.file("}rewsna_driht{galf")]), script)
        self.assertEqual(res["flag"], "flag{third_answer}")
        self.assertLess(time.time() - t0, 6)
        solve = ctfagent.Solve(self.chal(), lanes=1)
        solve.pool = list(pool)
        lane = ctfagent.Lane(solve, 0)
        solve.took(pool[3], 2)
        solve.took(pool[1], 40)
        self.assertEqual(lane.other([pool[0]]), pool[3])
        solve.speed[pool[2]] = [5]
        self.assertEqual(lane.other([pool[0]]), pool[2])               # both are prompt: the stronger one
        self.assertEqual((solve.patience(pool[3]), solve.patience(pool[1]), solve.patience(pool[0])), (6, 12, 12))

    def test_a_solve_starts_with_what_agx_knows_about_its_models(self):
        pool = [("openrouter", "a:free"), ("nvidia", "b"), ("nvidia", "c")]
        with mock.patch.object(ctfagent, "lineup", return_value=pool), \
                mock.patch.object(providers, "cooling", side_effect=lambda p: 3600 if p == "openrouter" else 0), \
                mock.patch.object(providers, "resting", side_effect=lambda p, m: 600 if m == "c" else 0):
            solve = ctfagent.Solve(self.chal(), lanes=1)
        self.assertEqual(set(solve.rest), {pool[0], pool[2]})
        self.assertEqual(ctfagent.Lane(solve, 0).pick(), pool[1])

    def test_a_used_up_day_rests_all_free_models_of_that_provider(self):
        solve = ctfagent.Solve(self.chal(), lanes=1)
        a, b, c = solve.pool = [("openrouter", "a:free"), ("openrouter", "b:free"), ("nvidia", "c")]
        lane = ctfagent.Lane(solve, 0)
        with mock.patch.object(providers, "cool") as cool:
            lane.rested(a, providers.RateLimited("rate limited: free-models-per-day", 7200, daily=True))
        cool.assert_called_once_with("openrouter", 7200)                          # chats leave it alone as well
        self.assertAlmostEqual(solve.rest[a], solve.rest[b], delta=1)
        self.assertGreater(solve.rest[a], time.time() + 7000)
        self.assertNotIn(c, solve.rest)
        lane.rested(c, providers.RateLimited("rate limited: too many", 20))
        self.assertLess(solve.rest[c], time.time() + 60)

    def test_a_sleeping_model_is_found_out_at_the_start_but_a_dead_network_is_not_blamed_on_it(self):
        solve = ctfagent.Solve(self.chal(), lanes=1)
        solve.pool = [("nvidia", "good"), ("nvidia", "asleep"), ("openrouter", "counted")]
        asked, up = [], True

        def ask(p, m, msgs, tools=None, **kw):
            asked.append(m)
            if m == "asleep" or not up:
                time.sleep(0.2)
                raise providers.ProviderError("timed out")
            return "ready", "", []
        with mock.patch.object(ctfagent, "ask", ask):
            for t in solve.wake():
                t.join(5)
            self.assertEqual(sorted(asked), ["asleep", "good"])
            self.assertEqual(list(solve.rest), [("nvidia", "asleep")])
            solve.rest, up = {}, False
            for t in solve.wake():
                t.join(5)
        self.assertEqual(solve.rest, {})

    def test_nc_does_not_sit_on_a_silent_service(self):
        import socket
        srv = socket.socket()
        self.addCleanup(srv.close)
        srv.bind(("127.0.0.1", 0))
        srv.listen(5)
        port = srv.getsockname()[1]
        box = ctfagent.Box(os.path.join(self.tmp.name, "n"), network=True)
        self.addCleanup(box.close)
        with open(os.path.join(ctfagent.HERE, "ctfkit", "nc.py"), encoding="utf-8") as fh:
            quick = fh.read().replace("AFTER, NEVER = 2.5, 10.0", "AFTER, NEVER = 0.3, 1.0")
        with open(os.path.join(box.ws, "nc.py"), "w", encoding="utf-8") as fh:
            fh.write(quick)
        with mock.patch.object(ctfagent, "PRELUDE", ctfagent.PRELUDE.replace("/agx/ctfkit/nc.py", "/work/nc.py")):
            rc, out, _ = box.run(f"nc 127.0.0.1 {port} <<< hi", timeout=8)
            self.assertEqual(rc, 0)
            self.assertIn("went quiet", out)
            self.assertIsNone(box.run(f"nc -w 9 127.0.0.1 {port} <<< hi", timeout=2)[0])      # its own limit is kept
            self.assertIsNone(box.run("nc -lvn 127.0.0.1 0", timeout=2)[0])                    # and so is a listener

    def test_what_one_command_starts_is_there_for_the_next(self):
        box = ctfagent.Box(os.path.join(self.tmp.name, "k"), network=False)
        self.addCleanup(box.close)
        box.run("echo sid=1 > /tmp/cookies")
        self.assertEqual(box.run("cat /tmp/cookies")[1], "sid=1\n")
        box.run("cd /tmp; python3 -m http.server 8123 >/dev/null 2>&1 &\nsleep 1")
        self.assertIn("http.server 8123", " ".join(box.left))
        self.assertIn("sid=1", box.run("curl -s http://127.0.0.1:8123/cookies || python3 -c \"import urllib.request as u;"
                                       "print(u.urlopen('http://127.0.0.1:8123/cookies').read())\"")[1])
        self.assertEqual(box.run("pkill -f 'http.server 8123'; echo still here")[1], "still here\n")      # not its own shell
        self.assertEqual(box.left, [])

    def test_a_session_stays_open_between_calls(self):
        run = self.chal()
        solve = ctfagent.Solve(run, lanes=1)
        solve.task = "t"
        lane = ctfagent.Lane(solve, 0)
        self.addCleanup(lane.box.close)
        use = lambda **a: lane.tool("session", json.dumps(a))
        self.assertIn(">>>", use(action="open", command="python3 -i -q", wait=15))
        use(action="send", text="x = 6")
        self.assertIn("42", use(action="send", text="x * 7"))
        self.assertIn("'fl@g'", use(action="send", raw=True, text=r"'fl\x40g'\n"))
        self.assertIn("closed", use(action="close"))
        self.assertIn("no open session", use(action="send", text="1"))
        self.assertIn("error: say what to open", use(action="open"))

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
        lane = ctfagent.Lane(solve, 0)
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

    def test_where_no_sandbox_may_start_nothing_runs_and_the_reason_is_said(self):
        import agent
        said, run = [], self.chal()
        with mock.patch("agx_env.platforms.sandbox.problem", return_value="allow it once: sudo this-and-that"), \
                mock.patch.object(ctfagent.Solve, "first_look", side_effect=AssertionError("it went on")), \
                mock.patch.object(ctfagent, "Lane", side_effect=AssertionError("a model was asked")):
            self.assertFalse(ctfagent.Solve(run, lanes=1, verbose=said.append).solve().get("flag"))
            code = agent.run_code("python", "print(6 * 7)")
        self.assertIn("Allow it once: sudo this-and-that", " ".join(map(str, said)))
        self.assertIn("Allow it once: sudo this-and-that", code["error"])
        self.assertNotIn("stdout", code)

    def test_the_command_that_allows_a_sandbox_can_be_copied(self):
        import io

        import agx
        import agxctf
        from agx_env.platforms import sandbox
        from rich.console import Console
        from rich.theme import Theme
        out = Console(file=io.StringIO(), width=60, theme=Theme(agx.THEME))
        with mock.patch.object(sandbox, "problem", return_value="allow it once: " + sandbox.UBUNTU_ALLOW), mock.patch.object(agx, "con", out):
            self.assertEqual(agxctf.demo(agx), 1)
        self.assertIn(sandbox.UBUNTU_ALLOW, out.file.getvalue())            # not broken into lines, so it works when it is pasted

    def test_the_box_starts_where_systemd_does_not_answer_or_is_old(self):
        bin_ = os.path.join(self.tmp.name, "bin")
        os.makedirs(bin_)
        said = os.path.join(self.tmp.name, "asked")
        refuses = "exit 1"                                                           # a container, WSL, a login without a session
        old = 'for a; do [ "$a" = OOMPolicy=continue ] && exit 1; done; while [ "${1#-}" != "$1" ]; do [ "$1" = -p ] && shift; shift; done; exec "$@"'
        for name, does, limits in (("nobody answers", refuses, 0), ("Ubuntu 22.04", old, 2)):
            with open(os.path.join(bin_, "systemd-run"), "w") as fh:
                fh.write(f'#!/bin/bash\necho "$*" >> {said}\n{does}\n')
            os.chmod(os.path.join(bin_, "systemd-run"), 0o755)
            with self.subTest(name), mock.patch.object(ctfagent, "_LIMIT", []), \
                    mock.patch.dict(os.environ, {"PATH": bin_ + ":" + os.environ["PATH"]}):
                box = ctfagent.Box(os.path.join(self.tmp.name, name.replace(" ", "")), network=False)
                self.addCleanup(box.close)
                self.assertEqual(box.run("echo it runs")[:2], (0, "it runs\n"))
                self.assertEqual(ctfagent.memory_limit().count("-p"), limits)
        with open(said) as fh:
            self.assertIn("bwrap", fh.read())                                        # the old one was really used for the sandbox

    def test_the_script_that_solved_it_is_kept_when_it_works_alone(self):
        path = os.path.join(self.tmp.name, "n.txt")
        with open(path, "w") as fh:
            fh.write("ZmxhZ3t3b3JrZWRfb3V0X2Zyb21fdGhlX2ZpbGV9")
        good = "import base64\nprint(base64.b64decode(open('n.txt').read()).decode())"
        leans = "print(open('left.txt').read())"                                  # needs a file that only this run has
        for scripts, kept in (([good, leans], good), ([leans], None)):
            run = self.chal(files=[path], description="find it")
            run.ingest()
            ctfagent.remember(run)
            s = ctfagent.Solve(run, lanes=1)
            s.task, s.flag = "t", "flag{worked_out_from_the_file}"
            lane = ctfagent.Lane(s, 0)
            self.addCleanup(lane.box.close)
            lane.tool("shell", json.dumps({"command": "base64 -d n.txt > left.txt"}))
            for code in scripts:
                self.assertIn(s.flag, lane.tool("python", json.dumps({"code": code})))
            s.over.set()                                                           # as it is when a flag was confirmed
            s.keep_script()
            self.assertEqual((s.bb.poc_cmd or None, s.bb.poc_verified), (kept, bool(kept)))
            self.assertEqual(os.path.exists(os.path.join(run.dir, "solve.py")), bool(kept))
            shutil.rmtree(run.dir)

    def test_a_script_that_ends_with_a_value_shows_it(self):
        s = ctfagent.Solve(self.chal(), lanes=1)
        s.task = "t"
        lane = ctfagent.Lane(s, 0)
        self.addCleanup(lane.box.close)
        py = lambda code: lane.tool("python", json.dumps({"code": code}))
        self.assertIn("\n42", py("x = 6\nx * 7"))
        self.assertIn("(no output)", py("x = 1\nNone"))
        self.assertEqual(py("print('once')").count("once"), 1)
        self.assertRegex(py("a = 1\n\nboom()"), r'File "s\d+\.py", line 3')
        self.assertRegex(py("a = (\n"), r"s\d+\.py")
        self.assertIn("[1, 4, 9]", py("from multiprocessing import Pool\ndef f(x): return x*x\nif __name__ == '__main__':\n    print(Pool(2).map(f, [1,2,3]))"))

    def test_a_flag_worked_out_by_hand_is_proven_in_a_clean_sandbox(self):
        path = os.path.join(self.tmp.name, "chal.txt")
        with open(path, "w") as fh:
            fh.write("user@tS_u0y_ll1w{BTH and NG5kX3kwdVJfR3IwdU5kISF9")
        run = self.chal(files=[path], description="find it")
        run.ingest()
        ctfagent.remember(run)
        s = ctfagent.Solve(run, lanes=1)
        with open(path) as fh:
            s.judge.handout = fh.read()
        s.task = "t"
        lane = ctfagent.Lane(s, 0)
        self.addCleanup(lane.box.close)
        flag = "HTB{w1ll_y0u_St4nd_y0uR_Gr0uNd!!}"
        lane.tool("python", json.dumps({"code": f"open('note','w').write('{flag}'); print('{flag}')"}))
        go = lambda proof="", f=flag: lane.tool("submit_flag", json.dumps({"flag": f, "how": "h", "proof": proof}))
        self.assertIn("`proof`", go())
        self.assertIn("written in it", go(f"print('{flag}')"))
        self.assertIn("written in it", go("print('HTB{w1ll_y0u_'+'St4nd_y0uR_'+'Gr0uNd!!}')"))
        self.assertIn("written in it", go(f"print(bytes.fromhex('{flag.encode().hex()}').decode())"))
        self.assertIn("written in it", go(f"print(bytes({list(flag.encode())}).decode())"))
        self.assertIn("did not print", go("print(open('note').read())"))                    # what it wrote before is not there
        good = ("import re,base64; t=open('chal.txt').read(); a,b=re.search(r'@(\\S+) and (\\S+)',t).groups()\n"
                "print(a[::-1]+base64.b64decode(b).decode())").replace("\\\\", "\\")
        self.assertIn("did not print", go(good, "HTB{something_else_entirely}"))
        self.assertEqual(go(good), "confirmed")
        self.assertEqual(s.flag, flag)

    def test_a_sealed_solver_reaches_its_service_and_nothing_else(self):
        import socket
        import threading
        path = os.path.join(self.tmp.name, "svc")
        door = socket.socket(socket.AF_UNIX)
        door.bind(path)
        door.listen(4)
        self.addCleanup(door.close)

        def serve():
            while True:
                try:
                    c = door.accept()[0]
                except OSError:
                    return
                with c:
                    c.sendall(b"hello " + c.recv(100))
        threading.Thread(target=serve, daemon=True).start()
        other = socket.create_server(("127.0.0.1", 0))                       # something else on this computer
        self.addCleanup(other.close)
        solve = ctfagent.Solve(self.chal(), lanes=1, sealed={4321: path})
        self.assertFalse(solve.network)
        box = solve.open_box(os.path.join(self.tmp.name, "w"), True)
        self.addCleanup(box.close)
        self.assertIn("hello abc", box.run("printf abc | timeout 5 bash -c 'exec 3<>/dev/tcp/127.0.0.1/4321; cat >&3; head -c 9 <&3'", 10)[1])
        self.assertNotEqual(box.run(f"exec 3<>/dev/tcp/127.0.0.1/{other.getsockname()[1]}", 10)[0], 0)
        self.assertNotEqual(box.run("timeout 4 bash -c 'exec 3<>/dev/tcp/1.1.1.1/53'", 10)[0], 0)
        solve.task = "t"
        lane = ctfagent.Lane(solve, 0)
        for tool in ("web_search", "catcher"):
            self.assertIn("not available", lane.tool(tool, json.dumps({"query": "x", "action": "new"})))
        self.assertIn("no internet", solve.brief())

    def test_files_cannot_be_written_outside_the_folder(self):
        solve = ctfagent.Solve(self.chal(), lanes=1)
        solve.task = "t"
        lane = ctfagent.Lane(solve, 0)
        for p in ("../../evil", "/etc/evil", "/work/../../evil"):
            lane.tool("write_file", json.dumps({"path": p, "content": "x"}))
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "evil")))
        self.assertEqual(lane.tool("write_file", json.dumps({"path": "/work/a/b.py", "content": "x"})), "written")
        self.assertTrue(os.path.isfile(os.path.join(lane.dir, "a/b.py")))


if __name__ == "__main__":
    unittest.main()
