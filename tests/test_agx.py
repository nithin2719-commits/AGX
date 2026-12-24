"""Offline tests for AGX: nothing here touches the network or a model.

Run:  python3 -m unittest discover -s tests -v
"""
import base64, os, struct, sys, unittest, zlib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import api, images, providers  # noqa: E402


def png(w, h):
    """A tiny real PNG of the given size."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    raw = b"".join(b"\x00" + b"\x00\x00\x00" * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


class Images(unittest.TestCase):
    def test_sizes_fit_flux(self):
        for aspect, (w, h) in images.ASPECTS.items():
            self.assertLessEqual(w * h, 1_062_400, aspect)
            self.assertEqual((w % 64, h % 64), (0, 0), aspect)

    def test_dims_and_sniff(self):
        raw = png(13, 7)
        self.assertEqual(images._dims(raw), (13, 7))
        self.assertEqual(images._sniff(raw), "png")
        self.assertEqual(images._sniff(b"GIF89a"), "")

    def test_webp_dims(self):
        # an extended (VP8X) WebP header for a 1344 x 768 picture
        raw = b"RIFF" + b"\0" * 4 + b"WEBPVP8X" + b"\0" * 8 + (1343).to_bytes(3, "little") + (767).to_bytes(3, "little")
        self.assertEqual(images._dims(raw), (1344, 768))
        self.assertEqual(images._sniff(raw), "webp")

    def test_nearest_aspect(self):
        self.assertEqual(images.nearest_aspect(1920, 1080), "16:9")
        self.assertEqual(images.nearest_aspect(1080, 1920), "9:16")
        self.assertEqual(images.nearest_aspect(0, 0), "1:1")

    def test_media_names_cannot_escape(self):
        for bad in ("../config.env", "..%2Fconfig.env", "x.jpg", "/etc/passwd", ""):
            self.assertIsNone(images.path_for(bad), bad)

    def test_engines_listed(self):
        ids = [e["id"] for e in images.engines()]
        self.assertIn("pollinations", ids)
        self.assertTrue(next(e for e in images.engines() if e["id"] == "pollinations")["ready"])


class Api(unittest.TestCase):
    def test_route_aliases(self):
        self.assertEqual(api.route("agx/auto", False)[0], "big")
        self.assertEqual(api.route("auto", True)[0], "vision")
        self.assertEqual(api.route("agx/small", False)[0], "small")
        self.assertEqual(api.route("small", True)[0], "vision")

    def test_unknown_model(self):
        with self.assertRaises(api.ApiError) as e:
            api.route("no-such-model", False)
        self.assertEqual(e.exception.code, 404)

    def test_clean_messages(self):
        url = "data:image/png;base64," + base64.b64encode(png(4, 4)).decode()
        msgs, has_image = api.clean([
            {"role": "developer", "content": "be brief"},
            {"role": "tool", "content": "ignored"},
            {"role": "user", "content": [{"type": "text", "text": "what is this?"},
                                         {"type": "image_url", "image_url": {"url": url}}]},
        ])
        self.assertTrue(has_image)
        self.assertEqual([m["role"] for m in msgs], ["system", "user"])
        self.assertIsInstance(msgs[-1]["content"], list)

    def test_clean_needs_a_user(self):
        with self.assertRaises(api.ApiError):
            api.clean([{"role": "assistant", "content": "hi"}])
        with self.assertRaises(api.ApiError):
            api.clean([])

    def test_bad_image_url(self):
        with self.assertRaises(api.ApiError):
            api.clean([{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "file:///etc/passwd"}}]}])


class ReviewFixes(unittest.TestCase):
    """Issues found in a review with Antigravity."""

    def test_image_urls_cannot_reach_private_addresses(self):
        for url in ("http://127.0.0.1:8765/v1/models", "http://localhost/x.png", "http://10.0.0.5/a.png",
                    "http://169.254.169.254/latest/meta-data", "http://100.101.102.103/a.png",
                    "http://[::1]/a.png", "ftp://example.com/a.png"):
            with self.assertRaises(api.ApiError, msg=url):
                api._data_url(url)

    def test_data_urls_are_checked(self):
        good = "data:image/png;base64," + base64.b64encode(png(3, 3)).decode()
        self.assertTrue(api._data_url(good).startswith("data:image/png;base64,"))
        for bad in ("data:image/png;base64,not*base64", "data:text/html;base64,PGgxPg==",
                    "data:image/png;base64," + base64.b64encode(b"hello").decode()):
            with self.assertRaises(api.ApiError, msg=bad[:40]):
                api._data_url(bad)

    def test_long_chats_keep_their_instructions(self):
        msgs = [{"role": "system", "content": "speak like a pirate"}]
        msgs += [{"role": "user" if i % 2 == 0 else "assistant", "content": f"m{i}"} for i in range(80)]
        msgs.append({"role": "user", "content": "last"})
        out, _ = api.clean(msgs)
        self.assertEqual(out[0], {"role": "system", "content": "speak like a pirate"})
        self.assertEqual(out[-1]["content"], "last")

    def test_only_user_pictures_count(self):
        url = "data:image/png;base64," + base64.b64encode(png(2, 2)).decode()
        _, has = api.clean([{"role": "assistant", "content": [{"type": "image_url", "image_url": {"url": url}}]},
                            {"role": "user", "content": "describe it"}])
        self.assertFalse(has)

    def test_agx_prefixed_exact_models(self):
        # OVHcloud needs no key or binary, so this holds on any machine
        tier, prefer, label = api.route("agx/ovh/Mistral-Small-3.2-24B-Instruct-2506", False)
        self.assertEqual(prefer, ("ovh", "Mistral-Small-3.2-24B-Instruct-2506"))


class OpenCode(unittest.TestCase):
    def test_prompt_folds_the_chat(self):
        url = "data:image/png;base64," + base64.b64encode(png(2, 2)).decode()
        prompt, imgs = providers._oc_prompt([
            {"role": "system", "content": "Be terse."},
            {"role": "user", "content": "My name is Ada."},
            {"role": "assistant", "content": "Hello Ada."},
            {"role": "user", "content": [{"type": "text", "text": "What is my name?"},
                                         {"type": "image_url", "image_url": {"url": url}}]},
        ])
        self.assertIn("Be terse.", prompt)
        self.assertIn("User: My name is Ada.", prompt)
        self.assertTrue(prompt.rstrip().endswith("What is my name?"))
        self.assertEqual(len(imgs), 1)
        self.assertEqual(imgs[0][0], "image/png")

    def test_chat_agent_keeps_bash_listed(self):
        # Zen refuses a request whose agent lost a tool; bash must stay a pattern.
        self.assertIsInstance(providers.OC_DENY["bash"], dict)
        self.assertEqual(providers.OC_DENY["bash"]["*"], "deny")
        self.assertEqual(providers.OC_DENY["external_directory"], "deny")
        self.assertEqual(providers.OC_DENY["edit"], "deny")


class Routing(unittest.TestCase):
    def test_slow_models_are_noted(self):
        key = ("unit", "slow-model")
        providers.note_latency(*key, 99)
        try:
            self.assertTrue(providers.slow(*key))
            providers.note_latency(*key, 1)            # averages down
            self.assertAlmostEqual(providers.latency(*key)["ttft"], 50.0)
        finally:
            d = providers._load("latency.json", {})
            d.pop("unit/slow-model", None)
            providers._save("latency.json", d)

    def test_every_provider_has_every_tier(self):
        for prov, cfg in providers.PROVIDERS.items():
            self.assertEqual(set(cfg["tiers"]), set(providers.TIERS), prov)


@unittest.skipUnless(__import__("importlib").util.find_spec("rich"), "rich is not installed")
class Terminal(unittest.TestCase):
    def setUp(self):
        import agx
        self.agx = agx

    def test_parse_img_flags(self):
        prompt, o = self.agx.parse_img("a fox in snow --wide --dev -n 2 --seed 7 --enhance".split())
        self.assertEqual(prompt, "a fox in snow")
        self.assertEqual((o["aspect"], o["engine"], o["n"], o["seed"], o["enhance"]),
                         ("16:9", "flux2-dev", 2, 7, True))
        self.assertEqual(self.agx.parse_img(["cat", "--9:16"])[1]["aspect"], "9:16")

    def test_fit_tail_reopens_code(self):
        text = "intro\n```python\n" + "\n".join(f"x = {i}" for i in range(50)) + "\n"
        tail = self.agx._fit_tail(text, 10, 80)
        self.assertTrue(tail.startswith("```"))
        self.assertIn("x = 49", tail)

    def test_short_model(self):
        self.assertEqual(self.agx.short_model("nvidia/nvidia/nemotron-3-ultra", True), "nemotron-3-ultra via nvidia")
        self.assertEqual(self.agx.short_model("opencode/big-pickle"), "big-pickle")

    def test_logo_frames(self):
        import agxui
        for t in (None, 0.0, 0.2, 0.7, 1.4):
            grid = agxui.Logo().frame(t)
            self.assertEqual(len(grid), 8)
            self.assertTrue(all(len(r) == 28 for r in grid))


@unittest.skipUnless(os.path.isdir("/run/systemd/system"),
                     "the launcher only uses systemd on a systemd host; process mode (no systemd) is "
                     "tested live in tests/agx4/cross_platform/test_agx401_lifecycle.py")
class UpDown(unittest.TestCase):
    """agx up / down / restart, answered by the bash launcher against a fake systemctl."""
    FAKE = r"""#!/usr/bin/env bash
echo "$*" >> "$FAKE_LOG"
case "$2" in
  list-unit-files) printf 'agent-proxy.service enabled enabled\nagent-cycle.timer enabled enabled\n' ;;
  list-units) printf 'agent-proxy.service loaded active running P\nagent-claude.service loaded activating start C\n' ;;
  is-active) echo active ;;
  show) echo '{ argv[]=/x --port 8791 ; }' ;;
  list-timers) echo '[{"next":9999999999000000,"unit":"agent-cycle.timer"}]' ;;
esac
"""

    def agx(self, cmd):
        import subprocess, tempfile
        d = tempfile.mkdtemp()
        sc = os.path.join(d, "systemctl")
        with open(sc, "w") as f:
            f.write(self.FAKE)
        os.chmod(sc, 0o755)
        log = os.path.join(d, "log")
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        r = subprocess.run(["bash", os.path.join(here, "agx"), cmd], capture_output=True, text=True,
                           env={**os.environ, "PATH": d + ":" + os.environ["PATH"], "FAKE_LOG": log})
        with open(log) as f:
            calls = [c.split()[1:] for c in f.read().splitlines() if c.split()[1] in ("start", "stop", "restart")]
        return r, calls

    def test_up_starts_every_enabled_unit(self):
        r, calls = self.agx("up")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(calls, [["start", "agent-proxy.service", "agent-cycle.timer"]])
        self.assertIn("http://localhost:8791", r.stdout)
        self.assertIn("next: cycle in", r.stdout)

    def test_down_stops_timers_first_and_a_running_agent(self):
        r, calls = self.agx("down")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(calls, [["stop", "agent-cycle.timer", "agent-proxy.service", "agent-claude.service"]])
        self.assertIn("stopped the claude agent mid-run", r.stdout)

    def test_restart_keeps_the_timers(self):
        r, calls = self.agx("restart")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(calls, [["restart", "agent-proxy.service"], ["start", "agent-cycle.timer"]])


if __name__ == "__main__":
    unittest.main()
