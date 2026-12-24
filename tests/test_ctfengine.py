"""End-to-end and unit tests for ctfengine.py - the Daybreak CTF solver loop.

The three synthetic challenges are solved by a *scripted* agent that only issues
generic solving commands (double-base64 + brute single-byte XOR, compile+strings,
auto-triage) - it never contains the flag. The flag is extracted by the engine's
machine oracle from the REAL sandboxed command output, which is the whole point:
no guessing, no hints. The sandbox is AGX's real bubblewrap sandbox, so these
exercise actual command execution with the network unshared.
"""
import base64
import os
import shutil
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import ctfengine
import mcpclient
from agx_env.platforms.sandbox import sandbox_capabilities, build_bwrap_argv

HAVE_BWRAP = sandbox_capabilities().get("os_namespace_sandbox", False)
WIRED = set(mcpclient.load())                     # the tool servers of whoever runs this


def _run(tmp, **kw):
    """A CTFRun rooted in a throwaway runs-dir so tests never touch ~/ctf_runs."""
    ctfengine.RUNS_ROOT = tmp
    return ctfengine.CTFRun(**kw)


class TestRouter(unittest.TestCase):
    def test_picks_installed_only_in_priority_order(self):
        names = ["hf.co/mradermacher/VulnLLM-R-7B-GGUF:Q4_K_M",
                 "eriktonon/qwen3-coder-uncensored:30b-a3b", "hermes3:8b"]
        picks = ctfengine.route("pwn", names=names)
        self.assertEqual(picks[0], "hf.co/mradermacher/VulnLLM-R-7B-GGUF:Q4_K_M")
        self.assertTrue(all(p in names for p in picks))

    def test_graceful_fallback_when_no_specialist(self):
        picks = ctfengine.route("rev", names=["hermes3:8b"])
        self.assertIn("hermes3:8b", picks)            # falls back, never empty

    def test_empty_when_nothing_installed(self):
        self.assertEqual(ctfengine.route("web", names=[]), [])

    def test_escalation_only_heavies(self):
        names = ["nemotron-3-nano:30b", "hermes3:8b"]
        self.assertEqual(ctfengine.route("web", names=names, escalate=True), ["nemotron-3-nano:30b"])

    def test_fallback_ranks_coder_ahead_of_chat_recency(self):
        names = ["dolphin3:8b", "hermes3:8b", "huihui_ai/qwen2.5-coder-abliterate:7b"]
        picks = ctfengine.route("web", names=names)
        self.assertEqual(picks[0], "huihui_ai/qwen2.5-coder-abliterate:7b")
        self.assertEqual(picks[-1], "dolphin3:8b")



class TestOracleZeroGuess(unittest.TestCase):
    def test_rejects_guess_accepts_evidence(self):
        o = ctfengine.Oracle()
        o.add_evidence("boring log line, nothing here")
        self.assertFalse(o.verify("flag{made_up_guess}"))      # not in evidence -> reject
        o.add_evidence("...server said flag{real_from_output} ok")
        self.assertTrue(o.verify("flag{real_from_output}"))    # in evidence -> accept
        self.assertFalse(o.verify("flag{made_up_guess}"))      # still rejected
        self.assertFalse(o.verify("not-a-flag"))               # wrong format -> reject

    def test_harvest_only_flag_format(self):
        o = ctfengine.Oracle()
        o.add_evidence("junk {not a flag} more flag{harvested_ok} tail")
        self.assertIn("flag{harvested_ok}", o.harvest())

    def test_prefers_known_prefix_over_brute_force_noise(self):
        # Regression: a brute-force decode sprays printable garbage that also
        # matches the generic flag format; the real flag must still win.
        o = ctfengine.Oracle()
        o.add_evidence("zZD{x~Y#Zx }\n9k2{garbage_x}\nflag{the_real_one}\nAb3{more junk}")
        self.assertEqual(o.harvest()[0], "flag{the_real_one}")
        self.assertTrue(o.verify("flag{the_real_one}"))

    def test_generic_rejects_unknown_prefix_garbage(self):
        # Regression (caught in a live cloud run): brute-force garbage that
        # matches the generic format but has no known CTF prefix is NOT a flag,
        # even though it is present in evidence.
        o = ctfengine.Oracle()
        o.add_evidence("brute output: zZD{x\\~Y#Zx } and 9k2{junk}")
        self.assertFalse(o.verify("zZD{x\\~Y#Zx }"))
        self.assertFalse(o.verify("9k2{junk}"))

    def test_specific_format_trusts_any_prefix(self):
        o = ctfengine.Oracle(r"(CUSTOM\{[^}]+\})")
        o.add_evidence("the answer is CUSTOM{weird_prefix_ok}")
        self.assertTrue(o.verify("CUSTOM{weird_prefix_ok}"))


@unittest.skipUnless(HAVE_BWRAP, "bubblewrap required for sandboxed e2e tests")
class TestSandbox(unittest.TestCase):
    def test_network_is_unshared_by_default(self):
        argv = build_bwrap_argv("/tmp", "true", allow_network=False)
        self.assertIn("--unshare-net", argv)
        self.assertNotIn("--unshare-net", build_bwrap_argv("/tmp", "true", allow_network=True))

    def test_poc_output_becomes_verifiable_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = _run(tmp, challenge_id="poc", category="misc")
            r = run.exec_step("rev <<< '}xobdnas_ni_detareneg_cop{galf :foorp'")
            self.assertEqual(r.rc, 0)
            self.assertEqual(run.check_flag("flag{poc_generated_in_sandbox}"),
                             "flag{poc_generated_in_sandbox}")
            self.assertTrue(r.sandboxed)


@unittest.skipUnless(HAVE_BWRAP, "bubblewrap required for sandboxed e2e tests")
class TestSyntheticEndToEnd(unittest.TestCase):
    def test_crypto_base64_xor(self):
        flag = "flag{x0r_and_double_b64}"
        xored = bytes(b ^ 0x42 for b in flag.encode())
        cipher = base64.b64encode(base64.b64encode(xored))
        with tempfile.TemporaryDirectory() as tmp:
            run = _run(tmp, challenge_id="crypto1", category="crypto",
                       description="decode the ciphertext")
            with open(os.path.join(run.workspace, "cipher.txt"), "wb") as fh:
                fh.write(cipher)
            # Scripted agent: double-b64-decode then brute every single-byte XOR
            # key, printing only clean-ascii results. No key is hinted.
            def act(r, obs):
                cmd = ("python3 -c \"import base64;"
                       "d=base64.b64decode(base64.b64decode(open('cipher.txt','rb').read().strip()));"
                       "[print(bytes(c^k for c in d).decode()) for k in range(256) "
                       "if (lambda x: b'{' in x and b'}' in x and all(32<=c<127 for c in x))(bytes(c^k for c in d))]\"")
                return {"commands": [cmd], "hypothesis": "layered base64 then single-byte XOR"}
            res = run.solve(act)
            self.assertTrue(res["solved"], "crypto challenge not solved")
            self.assertEqual(res["flag"], flag)
            self.assertTrue(os.path.exists(res["report"]))

    def test_rev_strings_in_binary(self):
        csrc = (
            "#include <stdio.h>\n#include <stdlib.h>\n#include <string.h>\n"
            "int main(int c,char**v){\n"
            "  char exp[]={0x74,0x6f,0x70,0x5f,0x73,0x65,0x63,0};\n"
            "  const char *f=\"flag{r3v_str1ngs_recovery}\";\n"
            "  if(c>1 && strcmp(v[1],exp)==0){printf(\"Correct: %s\\n\", f);}\n"
            "  else if(getenv(\"DUMP\")){printf(\"%s\\n\", f);}\n"
            "  else printf(\"nope\\n\");\n"
            "  return 0;\n}\n")
        with tempfile.TemporaryDirectory() as tmp:
            run = _run(tmp, challenge_id="rev1", category="rev",
                       description="crackme: input is compared to a hardcoded array")
            with open(os.path.join(run.workspace, "chall.c"), "w") as fh:
                fh.write(csrc)
            def act(r, obs):
                # Generic rev triage: build it, then pull readable strings.
                return {"commands": ["gcc -O0 chall.c -o chall 2>&1",
                                     "strings -n 6 chall | grep -i 'flag{'"],
                        "hypothesis": "flag literal likely sits in .rodata"}
            res = run.solve(act)
            self.assertTrue(res["solved"], "rev challenge not solved")
            self.assertEqual(res["flag"], "flag{r3v_str1ngs_recovery}")

    def test_forensics_pcap_payload(self):
        flag = "flag{pcap_payload_found}"
        # Minimal libpcap: 24-byte global header + one Ethernet record whose
        # payload carries the flag. Auto-triage `strings` + `tshark` run at INGEST.
        gh = struct.pack("<IHHiIII", 0xa1b2c3d4, 2, 4, 0, 0, 65535, 1)
        payload = b"GET /?q=" + flag.encode() + b" HTTP/1.1\r\nHost: ctf\r\n\r\n"
        rec = struct.pack("<IIII", 0, 0, len(payload), len(payload)) + payload
        with tempfile.TemporaryDirectory() as tmp:
            pcap = os.path.join(tmp, "capture.pcap")
            with open(pcap, "wb") as fh:
                fh.write(gh + rec)
            run = _run(tmp + "/runs", challenge_id="forensics1", category="forensics",
                       description="a captured request", files=[pcap])
            # No agent command needed: ingest's triage strings-dump is evidence.
            res = run.solve(lambda r, o: {"stop": True})
            self.assertTrue(res["solved"], "forensics challenge not solved by triage")
            self.assertEqual(res["flag"], flag)
            if shutil.which("tshark"):                       # without it, strings alone still finds the flag
                self.assertTrue(any("tshark -r capture.pcap" in t for t in run.bb.triage))


class TestDeadEndTracking(unittest.TestCase):
    @unittest.skipUnless(HAVE_BWRAP, "bubblewrap required")
    def test_failed_command_marked_dead_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = _run(tmp, challenge_id="dead", category="misc")
            run.exec_step("this_command_does_not_exist_xyz")
            self.assertTrue(run.bb.is_dead_end("this_command_does_not_exist_xyz"))

    @unittest.skipUnless(HAVE_BWRAP, "bubblewrap required")
    def test_duplicate_rc0_skipped_and_stops_spinning(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = _run(tmp, challenge_id="nodup", category="misc", max_steps=10)
            turns = {"n": 0}
            def loop_act(r, obs):
                turns["n"] += 1
                return {"commands": ["echo hello"], "hypothesis": "repeat same rc=0 cmd"}
            res = run.solve(loop_act)
            self.assertFalse(res["solved"])
            self.assertEqual(run.bb.steps, 1)  # executed only ONCE despite multiple turns
            self.assertLessEqual(turns["n"], 4)  # anti-spin stopped cleanly at 3 dup turns

    def test_empty_planner_turns_stop_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = _run(tmp, challenge_id="empty", category="misc", max_steps=10)
            turns = {"n": 0}
            def blank_act(r, obs):
                turns["n"] += 1
                return {}
            res = run.solve(blank_act)
            self.assertFalse(res["solved"])
            self.assertEqual(run.bb.steps, 0)
            self.assertEqual(turns["n"], 3)



class TestControlsAndIO(unittest.TestCase):
    def test_pause_resume_stop_and_escalate_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = _run(tmp, challenge_id="ctrl1", category="misc", name="Control Test")
            run.pause()
            self.assertTrue(run.bb.paused)
            self.assertEqual(run.bb.phase, "PAUSED")
            run.resume()
            self.assertFalse(run.bb.paused)
            run.request_escalate()
            self.assertTrue(run._escalate_ev.is_set())
            run.stop()
            self.assertTrue(run._wait_if_paused())

    def test_safe_state_report_and_traversal_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = ctfengine.RUNS_ROOT
            ctfengine.RUNS_ROOT = tmp
            try:
                run = ctfengine.CTFRun("safe_run", category="crypto", name="Safe Run")
                run.finish("flag{report_ok}")
                st = ctfengine.load_state("safe_run")
                self.assertIsNotNone(st)
                self.assertTrue(st["solved"])
                self.assertTrue(st["report_ready"])
                self.assertIn("flag{report_ok}", ctfengine.read_report("safe_run") or "")
                runs = ctfengine.list_runs(5)
                self.assertEqual(runs[0]["id"], "safe_run")
                # Traversal attempts must be rejected
                self.assertIsNone(ctfengine.read_report("../etc/passwd"))
                self.assertIsNone(ctfengine.load_state("../../secret"))
            finally:
                ctfengine.RUNS_ROOT = old

    def test_capabilities_reports_cai_and_staged_tools(self):
        caps = ctfengine.capabilities()
        self.assertIn("cai", caps)
        self.assertIn("staged_tools", caps)
        self.assertIn("mcp_subsets", caps)
        self.assertIn("active_mcp", caps)
        ids = {t["id"] for t in caps["staged_tools"]}
        # volatility-mcp was patched for Linux & verified live (18 tools), so no longer staged.
        self.assertNotIn("volatility-mcp", ids)
        for req in ("IDA", "Burp Pro", "BloodHound CE", "Metasploit", "Sliver", "pentagi", "shannon", "r2mcp"):
            self.assertIn(req, ids)


class TestCookedFeatures(unittest.TestCase):
    def test_smart_slice_keeps_head_and_tail(self):
        text = "HEAD_MARKER " + ("x" * 2000) + " TAIL_MARKER"
        out = ctfengine._smart_slice(text, 400)
        self.assertIn("HEAD_MARKER", out)
        self.assertIn("TAIL_MARKER", out)
        self.assertIn("truncated", out)

    def test_is_stalled_detects_repeated_output_and_failures(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = _run(tmp, challenge_id="stall1", category="crypto")
            for i in range(3):
                r.bb.attempts.append({"cmd": f"c{i}", "rc": 1, "stdout_sha": "abc", "summary": ""})
            self.assertTrue(r.is_stalled())
            r.bb.attempts = [{"cmd": "a", "rc": 0, "stdout_sha": "1", "summary": ""},
                             {"cmd": "b", "rc": 0, "stdout_sha": "2", "summary": ""},
                             {"cmd": "c", "rc": 0, "stdout_sha": "3", "summary": ""}]
            self.assertFalse(r.is_stalled())

    def test_planner_ctx_keeps_triage_dead_ends_and_pivot_hint(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = _run(tmp, challenge_id="ctx1", category="forensics")
            r.bb.triage = ["$ file x\nPCAP capture file"]
            r.bb.dead_end_cmds = ["bad_cmd_1"]
            ctx = ctfengine._planner_ctx(r, {"stalled": True})
            self.assertTrue(ctx["triage_summary"])
            self.assertIn("bad_cmd_1", ctx["dead_end_cmds"])
            self.assertIn("pivot_hint", ctx)
            self.assertIn("playbook", ctx)

    @unittest.skipUnless(HAVE_BWRAP, "bubblewrap required")
    def test_verify_poc_requires_clean_exit_and_real_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = _run(tmp, challenge_id="poc1", category="crypto")
            self.assertIsNone(r.verify_poc("echo flag{bad_rc} && exit 1"))
            self.assertFalse(r.bb.poc_verified)
            f = r.verify_poc("rev <<< '}deifirev_orper_cop{galf'")
            self.assertEqual(f, "flag{poc_repro_verified}")
            self.assertTrue(r.bb.poc_verified)
            self.assertEqual(r.bb.poc_cmd, "rev <<< '}deifirev_orper_cop{galf'")

    @unittest.skipUnless(HAVE_BWRAP, "bubblewrap required")
    def test_parallel_race_mode_winner_stops_loser(self):
        with tempfile.TemporaryDirectory() as tmp:
            parent = _run(tmp, challenge_id="race1", category="crypto", max_steps=6)
            a_calls = {"n": 0}
            def slow_a(sub, obs):
                a_calls["n"] += 1
                time.sleep(0.35)
                return {"commands": ["echo nope"], "hypothesis": "slow wrong branch"}
            def fast_b(sub, obs):
                return {"commands": ["rev <<< '}now_b_hcnarb_ecar{galf'"],
                        "hypothesis": "fast decoder branch"}
            import time
            res = ctfengine.race_solve(parent, act_a=slow_a, act_b=fast_b)
            self.assertTrue(res["solved"])
            self.assertEqual(res["winner"], "B")
            self.assertEqual(res["flag"], "flag{race_branch_b_won}")
            self.assertLessEqual(a_calls["n"], 2)
            self.assertTrue(os.path.isfile(res["report"]))
            self.assertEqual(os.listdir(tmp), ["race1"])

    @unittest.skipUnless(WIRED >= {"volatility-mcp", "hashcat-mcp"}, "needs these tool servers in ~/.agx/mcp.json")
    def test_active_mcp_servers_filters_to_wired(self):
        active = ctfengine.active_mcp_servers("forensics")
        self.assertIn("volatility-mcp", active)
        self.assertIn("hashcat-mcp", active)
        self.assertNotIn("wireshark", active)  # preset not installed in ~/.agx/mcp.json

    def test_parse_decision_extracts_mcp_calls(self):
        raw = '{"hypothesis":"check","commands":["ls"],"mcp_calls":[{"server":"cve-mcp","tool":"ping","args":{}}]}'
        d = ctfengine._parse_decision(raw, "t", lambda *_: None)
        self.assertEqual(len(d["mcp_calls"]), 1)
        self.assertEqual(d["mcp_calls"][0]["server"], "cve-mcp")

    @unittest.skipUnless(HAVE_BWRAP and ctfengine.ctf_venv_info()["ready"], "bwrap + ~/tools/venv required")
    def test_ctf_venv_z3_and_aes_inside_isolated_bwrap(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = _run(tmp, challenge_id="z3aes", category="crypto")
            script = (
                "import z3; from Crypto.Cipher import AES; "
                "x = z3.Int('x'); s = z3.Solver(); s.add(x * 7 + 3 == 94); assert s.check() == z3.sat; "
                "k = bytes([s.model()[x].as_long()]) * 16; "
                "pt = b'fl' + b'ag{z3_aes_in_bwrap}'; "
                "ct = AES.new(k, AES.MODE_ECB).encrypt(pt.ljust(32, b' ')); "
                "dec = AES.new(k, AES.MODE_ECB).decrypt(ct).strip().decode(); "
                "print(dec)"
            )
            res = r.exec_step(f'$CTF_PY -c "{script}"')
            self.assertEqual(res.rc, 0, f"stderr: {res.stderr}")
            self.assertTrue(res.sandboxed)
            self.assertEqual(r.check_flag(), "flag{z3_aes_in_bwrap}")

    def test_spelling_a_flag_out_in_the_command_proves_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = _run(tmp, challenge_id="echo", category="misc", description="the format is flag{...}")
            r.ingest()
            r.exec_step("echo flag{i_made_this_up}")
            self.assertIsNone(r.check_flag())

    @unittest.skipUnless("volatility-mcp" in WIRED, "needs this tool server in ~/.agx/mcp.json")
    def test_exec_mcp_live_call_and_scoping(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = _run(tmp, challenge_id="mcp1", category="forensics")
            # Disallowed / unconfigured server must be blocked AND marked dead-end.
            bad = r.exec_mcp("wireshark", "ping", {})
            self.assertFalse(bad["ok"])
            self.assertTrue(r.bb.is_dead_end("mcp:wireshark.ping"))
            # Real live MCP call to volatility-mcp ping.
            good = r.exec_mcp("volatility-mcp", "ping", {})
            self.assertTrue(good["ok"], f"volatility-mcp ping failed: {good}")
            self.assertTrue(good.get("text"))

    @unittest.skipUnless("nuclei-mcp" in WIRED, "needs this tool server in ~/.agx/mcp.json")
    def test_active_mcp_schemas_returns_exact_tool_names(self):
        schemas = ctfengine.active_mcp_schemas("web")
        self.assertIn("nuclei-mcp", schemas)
        self.assertIn("nuclei_scan(target)", schemas["nuclei-mcp"])
        self.assertIn("basic_scan(target)", schemas["nuclei-mcp"])

    def test_serialize_ctx_always_valid_json_and_earlier_cmds(self):
        import json as _json
        with tempfile.TemporaryDirectory() as tmp:
            r = _run(tmp, challenge_id="ctx2", category="rev")
            r.bb.triage = ["T" * 1500 for _ in range(8)]
            r.bb.attempts = [
                {"cmd": f"cmd_{i}", "rc": 0, "stdout_sha": "a", "summary": "S" * 800, "log_path": f".logs/cmd_{i:03d}.log"}
                for i in range(1, 22)
            ]
            ctx = ctfengine._planner_ctx(r, r._obs())
            self.assertIn("earlier_cmds", ctx)
            self.assertEqual(ctx["earlier_cmds"][0]["n"], 3)
            self.assertEqual(ctx["earlier_cmds"][-1]["n"], 16)
            blob = ctfengine._serialize_ctx(ctx, limit=8500)
            parsed = _json.loads(blob)
            self.assertIn("recent_attempts", parsed)

    def test_find_elf_main_addr_pie_and_non_pie(self):
        pie = " 104e: 48 8d 3d f4 00 00 00  lea rdi,[rip+0xf4]  # 1149 <main>\n 1055: call __libc_start_main@plt\n"
        nonpie = " 401050: bf 56 11 40 00  mov edi,0x401156\n 401055: call __libc_start_main@plt\n"
        self.assertEqual(ctfengine.CTFRun._find_elf_main_addr(pie), "1149")
        self.assertEqual(ctfengine.CTFRun._find_elf_main_addr(nonpie), "401156")

    @unittest.skipUnless(HAVE_BWRAP, "bubblewrap required")
    def test_ingest_disassembles_stripped_elf_main(self):
        import shutil, subprocess
        if not shutil.which("gcc") or not shutil.which("objdump"):
            self.skipTest("gcc/objdump required")
        csrc = (
            "#include <string.h>\n"
            "static unsigned char e[]={1,2,3,4,5,6,7,8,9,10};\n"
            "int main(int c,char**v){return (c>1 && strlen(v[1])==sizeof(e) && v[1][0]==(e[0]^0x5a))?0:1;}\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            src, binp = os.path.join(tmp, "m.c"), os.path.join(tmp, "m")
            with open(src, "w", encoding="utf-8") as fh:
                fh.write(csrc)
            subprocess.check_call(["gcc", "-O0", "-s", src, "-o", binp])
            r = _run(tmp + "/runs", challenge_id="elf_main", category="rev", files=[binp])
            r.ingest()
            self.assertTrue(
                any("--start-address=" in t and "0xa" in t and "0x5a" in t for t in r.bb.triage),
                f"main() disasm missing from triage: {r.bb.triage[-2:]}")



class TestAutoPeel(unittest.TestCase):
    def test_peels_b64_hex_xor_onion_deterministically(self):
        flag = "flag{onion_b64_hex_xor}"
        ct = base64.b64encode(bytes(b ^ 0x37 for b in flag.encode()).hex().encode())
        o = ctfengine.Oracle()
        res = ctfengine.auto_peel(ct, oracle=o)
        self.assertTrue(any(f.get("flag") == flag for f in res), f"missed onion: {res}")
        self.assertTrue(o.verify(flag))

    def test_peels_gzip_and_base64(self):
        import gzip
        flag = "flag{gzip_inside_b64}"
        ct = base64.b64encode(gzip.compress(flag.encode()))
        o = ctfengine.Oracle()
        res = ctfengine.auto_peel(ct, oracle=o)
        self.assertTrue(any(f.get("flag") == flag for f in res), f"missed gzip+b64: {res}")

    def test_peels_reverse_and_rot13(self):
        import codecs
        flag = "flag{rot13_rev_peel}"
        ct = codecs.encode(flag, "rot_13")[::-1].encode()
        o = ctfengine.Oracle()
        res = ctfengine.auto_peel(ct, oracle=o)
        self.assertTrue(any(f.get("flag") == flag for f in res), f"missed rev+rot13: {res}")

    def test_random_bytes_no_false_positive_flag(self):
        noise = bytes((i * 73 + 19) % 256 for i in range(128))
        o = ctfengine.Oracle()
        res = ctfengine.auto_peel(noise, oracle=o)
        self.assertFalse(any(f.get("flag") for f in res))

    @unittest.skipUnless(HAVE_BWRAP, "bubblewrap required")
    def test_ingest_auto_peel_solves_onion_without_llm(self):
        flag = "flag{zero_llm_triage_win}"
        ct = base64.b64encode(base64.b64encode(bytes(b ^ 0x55 for b in flag.encode())))
        with tempfile.TemporaryDirectory() as tmp:
            f = os.path.join(tmp, "onion.txt")
            with open(f, "wb") as fh:
                fh.write(ct)
            r = _run(tmp + "/runs", challenge_id="onion1", category="crypto", files=[f])
            out = r.solve(lambda *_: {"stop": True})
            self.assertTrue(out["solved"])
            self.assertEqual(out["flag"], flag)
            self.assertTrue(r.bb.discoveries)
            with open(out["report"], encoding="utf-8") as rfh:
                self.assertIn("Discoveries", rfh.read())

    @unittest.skipUnless(HAVE_BWRAP, "bubblewrap required")
    def test_ingest_auto_peel_solves_pcap_gzip_b64(self):
        import gzip
        flag = "flag{gzip_b64_inside_pcap}"
        enc = base64.b64encode(gzip.compress(flag.encode()))
        gh = struct.pack("<IHHiIII", 0xa1b2c3d4, 2, 4, 0, 0, 65535, 1)
        payload = b"GET /?data=" + enc + b" HTTP/1.1\r\nHost: lab\r\n\r\n"
        rec = struct.pack("<IIII", 0, 0, len(payload), len(payload)) + payload
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "traffic.pcap")
            with open(p, "wb") as fh:
                fh.write(gh + rec)
            r = _run(tmp + "/runs", challenge_id="pcap_gz", category="forensics", files=[p])
            out = r.solve(lambda *_: {"stop": True})
            self.assertTrue(out["solved"], f"missed gzip+b64 in pcap: {r.bb.discoveries}")
            self.assertEqual(out["flag"], flag)

    def test_parse_objdump_sections_ignores_hexlike_ascii(self):
        sample = (
            "Contents of section .data:\n"
            " 4020 64656164 20626565  dead bee        \n"
        )
        secs = ctfengine.CTFRun._parse_objdump_sections(sample)
        self.assertEqual(secs, [(".data", b"dead bee")])

    @unittest.skipUnless(HAVE_BWRAP, "bubblewrap required")
    def test_elf_stripped_data_section_xor_peel(self):
        import shutil, subprocess
        if not shutil.which("gcc") or not shutil.which("objdump"):
            self.skipTest("gcc/objdump required")
        flag = "flag{stripped_elf_xor_peel}"
        key = 0x57
        arr = ",".join(f"0x{b ^ key:02x}" for b in flag.encode())
        csrc = (
            "#include <stdio.h>\n#include <string.h>\n"
            f"static unsigned char enc[] = {{{arr}}};\n"
            "int main(int argc, char **argv) {\n"
            "  char buf[64];\n"
            "  if (argc < 2) return 1;\n"
            "  size_t n = strlen(argv[1]);\n"
            "  if (n != sizeof(enc)) return 1;\n"
            f"  for (size_t i = 0; i < n; i++) buf[i] = argv[1][i] ^ 0x{key:02x};\n"
            "  if (memcmp(buf, enc, n) == 0) puts(\"OK\");\n"
            "  return 0;\n}\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "crack.c")
            binp = os.path.join(tmp, "crack")
            with open(src, "w", encoding="utf-8") as fh:
                fh.write(csrc)
            subprocess.check_call(["gcc", "-O0", "-s", src, "-o", binp])
            raw_strings = subprocess.check_output(["strings", binp], text=True)
            self.assertNotIn("flag{", raw_strings)
            r = _run(tmp + "/runs", challenge_id="elf_xor1", category="rev", files=[binp])
            out = r.solve(lambda *_: {"stop": True})
            self.assertTrue(out["solved"], f"missed stripped ELF XOR: {r.bb.discoveries}")
            self.assertEqual(out["flag"], flag)
            self.assertTrue(any(":.data" in d and flag in d for d in r.bb.discoveries))
            self.assertTrue(any("ELF:" in d and "stripped" in d for d in r.bb.discoveries))


class TestPassiveReconAndContainers(unittest.TestCase):
    def test_auto_peel_base85_and_base64url(self):
        f1 = "flag{b85_layer_peeled_ok}"
        o1 = ctfengine.Oracle()
        r1 = ctfengine.auto_peel(base64.b85encode(f1.encode()), oracle=o1)
        self.assertTrue(any(x.get("flag") == f1 for x in r1), f"missed b85: {r1}")

        o2 = ctfengine.Oracle()
        f2b = "flag{url_safe_~test~_ok}"
        tok2 = base64.urlsafe_b64encode(bytes([0xfb, 0xff]) + f2b.encode()).rstrip(b"=")
        r2 = ctfengine.auto_peel(tok2, oracle=o2)
        self.assertTrue(any(x.get("flag") == f2b for x in r2), f"missed b64url: {r2}")

    def test_extract_web_clues_and_jwt_oracle(self):
        hdr = base64.urlsafe_b64encode(b'{"alg":"HS256","typ":"JWT"}').rstrip(b"=").decode()
        pay = base64.urlsafe_b64encode(b'{"user":"guest","secret":"flag{jwt_claim_found}"}').rstrip(b"=").decode()
        jwt = f"{hdr}.{pay}.sig"
        txt = (
            "Set-Cookie: session=abc\n"
            "X-Content-Type-Options: nosniff\n"
            "User-agent: *\nDisallow: /vault-99\n"
            "<!-- dev note: check /admin-bak -->\n"
            "<script>fetch(\"/api/v1/flag\")</script>\n"
            f"Authorization: Bearer {jwt}\n"
        )
        o = ctfengine.Oracle()
        clues = ctfengine.extract_web_clues(txt, oracle=o)
        joined = "\n".join(clues)
        self.assertIn("/vault-99", joined)
        self.assertIn("/admin-bak", joined)
        self.assertIn("/api/v1/flag", joined)
        self.assertIn("Set-Cookie: session=abc", joined)
        self.assertNotIn("X-Content-Type-Options", joined)
        self.assertTrue(o.verify("flag{jwt_claim_found}"))

    def test_strip_curl_meter_keeps_real_errors(self):
        noisy = (
            "  % Total    % Received % Xferd  Average Speed   Time    Time     Time  Current\n"
            "                                 Dload  Upload   Total   Spent    Left  Speed\n"
            "100    42  100    42    0     0   1234      0 --:--:-- --:--:-- --:--:--  1234\n"
            "curl: (7) Failed to connect to 127.0.0.1 port 9"
        )
        cleaned = ctfengine._strip_curl_meter(noisy)
        self.assertNotIn("% Total", cleaned)
        self.assertIn("Failed to connect", cleaned)

    @unittest.skipUnless(HAVE_BWRAP, "bubblewrap required")
    def test_png_trailer_zip_and_sqlite_ingest(self):
        import sqlite3, zipfile
        # 1. PNG with base64 flag appended after IEND
        f_png = "flag{png_trailer_carved}"
        png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\x00IEND\xaeB`\x82" + base64.b64encode(f_png.encode())
        # 2. ZIP with base64 flag inside unencrypted entry
        f_zip = "flag{zip_member_peeled}"
        # 3. SQLite DB with flag in table row
        f_db = "flag{sqlite_row_found}"
        with tempfile.TemporaryDirectory() as tmp:
            pp = os.path.join(tmp, "pic.png")
            with open(pp, "wb") as fh:
                fh.write(png_bytes)
            r1 = _run(tmp + "/r1", challenge_id="png1", category="forensics", files=[pp])
            out1 = r1.solve(lambda *_: {"stop": True})
            self.assertTrue(out1["solved"], f"missed PNG trailer: {r1.bb.discoveries}")
            self.assertEqual(out1["flag"], f_png)

            zp = os.path.join(tmp, "bundle.zip")
            with zipfile.ZipFile(zp, "w") as zf:
                zf.writestr("note.txt", base64.b64encode(f_zip.encode()))
            r2 = _run(tmp + "/r2", challenge_id="zip1", category="forensics", files=[zp])
            out2 = r2.solve(lambda *_: {"stop": True})
            self.assertTrue(out2["solved"], f"missed ZIP member: {r2.bb.discoveries}")
            self.assertEqual(out2["flag"], f_zip)

            dp = os.path.join(tmp, "app.db")
            con = sqlite3.connect(dp)
            con.execute("CREATE TABLE secrets (k TEXT, v TEXT)")
            con.execute("INSERT INTO secrets VALUES ('main', ?)", (f_db,))
            con.commit()
            con.close()
            r3 = _run(tmp + "/r3", challenge_id="db1", category="forensics", files=[dp])
            out3 = r3.solve(lambda *_: {"stop": True})
            self.assertTrue(out3["solved"], f"missed SQLite row: {r3.bb.triage}")
            self.assertEqual(out3["flag"], f_db)
            self.assertTrue(any("sqlite3 schema app.db" in t for t in r3.bb.triage))

    @unittest.skipUnless(HAVE_BWRAP, "bubblewrap required")
    def test_ingest_http_auto_triage_and_web_clues(self):
        import http.server, socketserver, threading
        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                if self.path == "/":
                    body = b"<html><!-- hint: check robots --><body>hi</body></html>"
                elif self.path == "/robots.txt":
                    body = b"User-agent: *\nDisallow: /secret-vault-42\n"
                else:
                    self.send_response(404); self.end_headers(); return
                self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers(); self.wfile.write(body)
        srv = socketserver.TCPServer(("127.0.0.1", 0), H)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                r = _run(tmp, challenge_id="http_triage", category="web",
                         target=f"http://127.0.0.1:{port}/")
                r.ingest()
                joined = "\n".join(r.bb.discoveries)
                self.assertIn("/secret-vault-42", joined, f"missing robots clue: {r.bb.discoveries}")
                self.assertIn("check robots", joined, f"missing html comment: {r.bb.discoveries}")
        finally:
            srv.shutdown()
            srv.server_close()

    def test_ollama_chat_disables_think_and_falls_back(self):
        import io, json as _json, unittest.mock as mock
        captured = {}
        class _Resp(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *a): self.close()
        def fake_open(req, timeout=120):
            captured["body"] = _json.loads(req.data.decode())
            return _Resp(_json.dumps({"message": {"content": "", "thinking": '{"commands":["ls"]}'}}).encode())
        with mock.patch("urllib.request.urlopen", side_effect=fake_open):
            out = ctfengine._ollama_chat("huihui_ai/qwen3-abliterated:8b", [{"role": "user", "content": "hi"}])
        self.assertIs(captured["body"]["think"], False)
        self.assertEqual(captured["body"]["format"], "json")
        self.assertEqual(out, '{"commands":["ls"]}')

    def test_auto_peel_rolling_xor_and_caesar(self):
        for label, enc_fn in (
            ("plus", lambda b, i: b ^ ((0x31 + i) & 0xFF)),
            ("minus", lambda b, i: b ^ ((0x99 - i) & 0xFF)),
            ("ixor", lambda b, i: b ^ (0x44 ^ (i & 0xFF))),
        ):
            flag = f"flag{{roll_{label}_ok}}"
            ct = bytes(enc_fn(b, i) for i, b in enumerate(flag.encode()))
            o = ctfengine.Oracle()
            res = ctfengine.auto_peel(ct, oracle=o)
            self.assertTrue(any(x.get("flag") == flag for x in res), f"missed {label}: {res}")
        # Caesar +7 (decode shift is +19)
        flag_c = "flag{caesar_shift_ok}"
        enc_c = "".join(
            chr((ord(ch) - 97 + 7) % 26 + 97) if "a" <= ch <= "z" else ch
            for ch in flag_c
        )
        oc = ctfengine.Oracle()
        rc = ctfengine.auto_peel(enc_c.encode(), oracle=oc)
        self.assertTrue(any(x.get("flag") == flag_c for x in rc), f"missed caesar: {rc}")

    @unittest.skipUnless(HAVE_BWRAP, "bubblewrap required")
    def test_utf16le_and_pcap_tcp_stream_ingest(self):
        flag = "flag{utf16le_strings_win}"
        with tempfile.TemporaryDirectory() as tmp:
            fp = os.path.join(tmp, "wide.bin")
            with open(fp, "wb") as fh:
                fh.write(b"\x00\x00\xff\xfe" + flag.encode("utf-16-le") + b"\x00\x00")
            r = _run(tmp + "/runs", challenge_id="u16", category="forensics", files=[fp])
            out = r.solve(lambda *_: {"stop": True})
            self.assertTrue(out["solved"], f"missed UTF-16LE flag: {r.bb.triage}")
            self.assertEqual(out["flag"], flag)

    @unittest.skipUnless(HAVE_BWRAP, "bubblewrap required")
    def test_auto_mode_escalates_and_reuses_ingest(self):
        import unittest.mock as mock
        ingest_calls = {"n": 0}
        models_used: list[str] = []
        with tempfile.TemporaryDirectory() as tmp:
            r = _run(tmp, challenge_id="auto_ladder", category="rev", max_steps=12)
            orig_ingest = r.ingest
            def wrapped_ingest():
                ingest_calls["n"] += 1
                return orig_ingest()
            r.ingest = wrapped_ingest
            def fake_cloud(msgs):
                return '{"hypothesis":"solved in cloud","commands":["base64 -d <<< ZmxhZ3thdXRvX3N0YWdlM193aW59"],"stop":false}'
            def fake_ollama(m, msgs, **kw):
                models_used.append(m)
                return '{"hypothesis":"local stuck","commands":[],"stop":false}'
            with mock.patch("ctfengine._ollama_chat", side_effect=fake_ollama), \
                 mock.patch("ctfengine.unload", return_value=True), \
                 mock.patch("ctfengine.route", return_value=["m1:7b", "m2:8b"]):
                res = ctfengine.autosolve(r, mode="auto", cloud_call=fake_cloud)
            self.assertTrue(res["solved"])
            self.assertEqual(res["flag"], "flag{auto_stage3_win}")
            self.assertEqual(ingest_calls["n"], 1)
            self.assertIn("m1:7b", models_used)
            self.assertIn("m2:8b", models_used)
            self.assertTrue(r.bb.escalated)


if __name__ == "__main__":
    unittest.main(verbosity=2)





