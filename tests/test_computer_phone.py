"""Offline tests for the Computer page controls, the terminal's QR drawing and
image-engine words, and the image engines added on Hugging Face Spaces."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
sys.argv = ["agx"]

import agx  # noqa: E402
import images  # noqa: E402
import workspace  # noqa: E402

try:
    import PIL  # noqa: F401
    HAVE_PILLOW = True
except ImportError:
    HAVE_PILLOW = False          # the wallpaper and cover features need it, and requirements.txt does not list it


class ComputerControls(unittest.TestCase):
    def run_with(self, body):
        calls = []
        fake = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch("subprocess.run", lambda args, **k: calls.append(args) or fake):
            res = workspace.computer_do(body)
        return res, calls

    def test_only_fixed_commands_run(self):
        res, calls = self.run_with({"op": "rm -rf /"})
        self.assertFalse(res["ok"])
        self.assertEqual(calls, [])

    def test_values_are_clamped_numbers(self):
        _, calls = self.run_with({"op": "volume", "value": 400})
        self.assertEqual(calls[0][-1], "100%")
        _, calls = self.run_with({"op": "brightness", "value": -5})
        self.assertEqual(calls[0][-1], "1%")

    def test_lock_says_whether_it_is_locked(self):
        for ok, said in ((True, "Locked"), (False, "hyprlock did not come up, so the screen is not locked")):
            with mock.patch.object(workspace, "lock_screen", return_value=(ok, said)):
                self.assertEqual(workspace.computer_do({"op": "lock"}), {"ok": ok, "msg": said})

    def test_sound_and_music_are_turned_on_or_off_not_the_other_way_round(self):
        for body, last in (({"op": "mute", "value": 1}, "1"), ({"op": "mute", "value": 0}, "0"), ({"op": "mute"}, "toggle"),
                           ({"op": "pause"}, "pause"), ({"op": "resume"}, "play"), ({"op": "play"}, "play-pause")):
            _, calls = self.run_with(body)
            self.assertEqual(calls[0][-1], last, body)

    def test_state_has_the_readings(self):
        d = workspace.computer_state()
        for k in ("host", "uptime", "mem", "disk", "volume", "procs"):
            self.assertIn(k, d)
        self.assertGreater(d["mem"]["total"], 0)

    def test_steps_are_clamped_and_signed(self):
        _, calls = self.run_with({"op": "volume", "step": -5})
        self.assertEqual(calls[0][-1], "5%-")
        _, calls = self.run_with({"op": "volume", "step": 900})
        self.assertEqual(calls[0][-1], "100%+")
        self.assertIn("1.0", calls[0])                             # and never past full
        _, calls = self.run_with({"op": "brightness", "step": 10})
        self.assertEqual(calls[0][:2], ["brightnessctl", "-q"])
        self.assertEqual(calls[0][-1], "10%+")

    def test_screenshot_lands_across_filesystems(self):
        with tempfile.TemporaryDirectory() as d:
            shot = os.path.join(d, "shot.png")
            with open(shot, "wb") as sf:
                sf.write(b"png")
            import errno
            def no_cross(a, b):
                raise OSError(errno.EXDEV, "Invalid cross-device link")
            with mock.patch.object(workspace, "SHOT", os.path.join(d, "shots", "latest.png")), \
                    mock.patch("wabot.desktop_screenshot", return_value=(shot, None)), \
                    mock.patch("os.rename", no_cross):
                res = workspace.computer_do({"op": "shot"})
            self.assertTrue(res["ok"], res)
            self.assertTrue(os.path.exists(os.path.join(d, "shots", "latest.png")))

    def test_lite_reading_skips_the_process_list(self):
        calls = []
        real = workspace._run
        with mock.patch.object(workspace, "_run", lambda args, **k: calls.append(args[0]) or real(args, **k)):
            d = workspace.computer_state({"lite": True})
        self.assertNotIn("top", calls)
        self.assertEqual(d["procs"], [])
        self.assertIn("battery", d)


@unittest.skipUnless(HAVE_PILLOW, "needs Pillow (not in requirements.txt)")
class Wallpaper(unittest.TestCase):
    """The glass look: the desktop's wallpaper, made small once, and its colours."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.hyde = os.path.join(self.tmp.name, "hyde")
        os.makedirs(self.hyde)
        from PIL import Image
        self.src = os.path.join(self.tmp.name, "forest.png")
        Image.new("RGB", (3840, 2160), (30, 110, 60)).save(self.src)
        os.symlink(self.src, os.path.join(self.hyde, "wall.set"))
        for k, v in (("HYDE_CACHE", self.hyde), ("WALL_DIR", os.path.join(self.tmp.name, "wall"))):
            p = mock.patch.object(workspace, k, v)
            p.start()
            self.addCleanup(p.stop)

    def test_wallbash_colours_win(self):
        with open(os.path.join(self.hyde, "wall.dcol"), "w") as f:
            f.write('dcol_mode="dark"\ndcol_pry1="123C2B"\ndcol_1xa5="65A38A"\ndcol_1xa7="9AE6C7"\n'
                    'dcol_1xa9="CCFFEA"\ndcol_2xa7="9AE6CF"\n')
        d = workspace.wall_state()
        self.assertTrue(d["has"])
        self.assertEqual(d["name"], "forest")
        self.assertEqual(d["palette"]["accent"], "9AE6C7")
        self.assertEqual(d["palette"]["tint"], "123C2B")
        self.assertEqual(d["palette"]["mode"], "dark")

    def test_without_wallbash_the_image_gives_an_accent(self):
        pal = workspace.wall_state()["palette"]
        r, g, b = (int(pal["accent"][i:i + 2], 16) for i in (0, 2, 4))
        self.assertGreater(g, r)                            # a green wallpaper, a green accent
        self.assertGreater(g, 150)                          # lifted so it reads on dark glass

    def test_image_is_shrunk_once_and_old_ones_go(self):
        from PIL import Image
        first = workspace.wall_image()
        with Image.open(first) as im:
            self.assertEqual(im.size, (workspace.WALL_MAX, 1440))
        self.assertEqual(workspace.wall_image(), first)     # cached
        Image.new("RGB", (800, 600), (200, 40, 40)).save(self.src)
        os.utime(self.src, ns=(1, 1))
        second = workspace.wall_image()
        self.assertNotEqual(second, first)
        self.assertEqual(os.listdir(os.path.dirname(second)), [os.path.basename(second)])

    def test_no_wallpaper(self):
        os.remove(os.path.join(self.hyde, "wall.set"))
        with mock.patch.object(workspace, "_run", return_value=""):
            self.assertEqual(workspace.wall_state(), {"ok": True, "has": False, "k": ""})
            self.assertIsNone(workspace.wall_image())


@unittest.skipUnless(HAVE_PILLOW, "needs Pillow (not in requirements.txt)")
class Cover(unittest.TestCase):
    """The playing track's cover: a web one passes through, one on disk goes via /art.jpg."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.object(workspace, "ART_DIR", os.path.join(self.tmp.name, "art"))
        p.start()
        self.addCleanup(p.stop)
        from PIL import Image
        self.src = os.path.join(self.tmp.name, "a cover.png")
        Image.new("RGB", (1200, 1200), (200, 60, 90)).save(self.src)

    def test_web_cover_passes_through(self):
        m = workspace._media("Playing\tDaft Punk\tVeridis Quo\thttps://i.scdn.co/image/ab67")
        self.assertEqual(m, {"status": "Playing", "artist": "Daft Punk", "title": "Veridis Quo", "art": "https://i.scdn.co/image/ab67"})

    def test_cover_on_disk_goes_through_art_jpg(self):
        url = "file://" + self.src.replace(" ", "%20")
        self.assertTrue(workspace._media(f"Paused\tA\tB\t{url}")["art"].startswith("/art.jpg?v="))
        self.assertNotIn("art", workspace._media("Paused\tA\tB\tfile:///nope/missing.png"))
        self.assertNotIn("art", workspace._media("Paused\tA\tB\t"))
        self.assertIsNone(workspace._media(""))
        from PIL import Image
        with mock.patch.object(workspace, "_run", return_value=url):
            out = workspace.art_image()
        with Image.open(out) as im:
            self.assertEqual(im.size, (workspace.ART_MAX, workspace.ART_MAX))

    def test_art_image_only_serves_pictures_from_files(self):
        with mock.patch.object(workspace, "_run", return_value="https://i.scdn.co/image/ab67"):
            self.assertIsNone(workspace.art_image())
        with mock.patch.object(workspace, "_run", return_value="file://" + self.tmp.name):
            self.assertIsNone(workspace.art_image())          # a folder, not a file
        notes = os.path.join(self.tmp.name, "notes.txt")
        with open(notes, "w") as f:
            f.write("not a picture")
        with mock.patch.object(workspace, "_run", return_value="file://" + notes), self.assertRaises(Exception):
            workspace.art_image()                             # PIL refuses; /art.jpg answers 404


class Weather(unittest.TestCase):
    """The deck's weather: wttr.in at most every 20 minutes, the last reading when it is down."""
    J1 = {"current_condition": [{"temp_C": "23", "FeelsLikeC": "25", "weatherCode": "176", "humidity": "88",
                                 "windspeedKmph": "9", "weatherDesc": [{"value": "Patchy rain nearby "}]}],
          "nearest_area": [{"areaName": [{"value": "Lisbon"}]}],
          "weather": [{"maxtempC": "29", "mintempC": "21", "astronomy": [{"sunrise": "06:05 AM", "sunset": "05:58 PM"}]}]}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.object(workspace, "WEATHER_FILE", os.path.join(self.tmp.name, "weather.json"))
        p.start()
        self.addCleanup(p.stop)

    def _answer(self, body):
        r = mock.MagicMock()
        r.__enter__.return_value.read.return_value = body
        return r

    def test_reads_and_keeps_it(self):
        import json as j
        with mock.patch("urllib.request.urlopen", return_value=self._answer(j.dumps(self.J1).encode())) as get:
            d = workspace.weather()
            again = workspace.weather()
        self.assertEqual(get.call_count, 1)                   # the second one came from the file
        self.assertTrue(d["ok"])
        self.assertEqual((d["temp"], d["feels"], d["code"], d["place"], d["desc"]), (23, 25, 176, "Lisbon", "Patchy rain nearby"))
        self.assertEqual((d["low"], d["high"], d["sunset"]), (21, 29, "05:58 PM"))
        self.assertEqual(again["temp"], 23)

    def test_down_gives_the_last_reading_or_says_so(self):
        import json as j, time as t
        with mock.patch("urllib.request.urlopen", side_effect=OSError("offline")):
            self.assertFalse(workspace.weather()["ok"])
        with open(workspace.WEATHER_FILE, "w") as f:
            j.dump(dict(workspace._weather_parse(self.J1), at=t.time() - 3600), f)
        with mock.patch("urllib.request.urlopen", side_effect=OSError("offline")):
            d = workspace.weather()
        self.assertTrue(d["ok"] and d["stale"])
        self.assertEqual(d["temp"], 23)


class DroppedFiles(unittest.TestCase):
    def test_pdf_text_refuses_what_is_not_a_pdf(self):
        import base64
        self.assertFalse(workspace.pdf_text({"data": "!!!"})["ok"])
        self.assertFalse(workspace.pdf_text({"data": base64.b64encode(b"hello").decode()})["ok"])

    def test_pdf_text_reads_with_pdftotext(self):
        import base64
        fake = mock.Mock(returncode=0, stdout=b"Page one\fPage two", stderr=b"")
        with mock.patch("subprocess.run", return_value=fake) as run:
            r = workspace.pdf_text({"data": base64.b64encode(b"%PDF-1.7 ...").decode()})
        self.assertEqual(run.call_args[0][0][:2], ["pdftotext", "-layout"])
        self.assertEqual((r["ok"], r["pages"]), (True, 2))

    def test_saved_chats_keep_files_within_limits(self):
        import agent
        with tempfile.TemporaryDirectory() as d, mock.patch.object(agent, "CHATS", d):
            rec = agent.save_chat({"id": "test1", "log": [{"role": "user", "content": "", "files": [
                {"name": "a.py", "size": 9, "text": "x" * 70_000, "extra": 1}] * 12}]})
        files = rec["log"][0]["files"]
        self.assertEqual(len(files), 10)
        self.assertEqual(len(files[0]["text"]), 60_000)
        self.assertNotIn("extra", files[0])


class TerminalBits(unittest.TestCase):
    def test_qr_text_is_square_with_a_light_border(self):
        rows = ["1" * 21] * 21
        txt = agx.qr_text(rows, quiet=2)
        lines = txt.split("\n")
        self.assertEqual(len(lines[0]), 25)                 # 21 modules + 2 quiet on each side
        self.assertEqual(len(lines), 13)                    # two module rows per line, rounded up
        self.assertTrue(set(lines[0]) <= {"█", "▀"})        # the quiet zone is lit (light)
        self.assertIn(" ", lines[2])                        # dark modules are left dark

    def test_engine_words(self):
        for word, engine in (("--krea", "krea"), ("--turbo", "sd-turbo"), ("--sd", "sd35"), ("--hidream", "hidream")):
            _, opt = agx.parse_img(["a", "fox", word])
            self.assertEqual(opt["engine"], engine, word)
            self.assertIn(engine, images.ENGINES)

    def test_segments_fill_in_proportion(self):
        self.assertEqual(agx._segs(50, n=10).count("▰"), 5)
        self.assertEqual(agx._segs(1, n=10).count("▰"), 1)  # anything above zero shows
        self.assertEqual(agx._segs(0, n=10).count("▰"), 0)


class SpaceEngines(unittest.TestCase):
    def test_every_space_engine_builds_its_inputs(self):
        for e, spec in images.ENGINES.items():
            if spec["provider"] == "hf-space" and spec.get("args"):
                data = spec["args"]("a fox", 1024, 768, 7)
                self.assertIn("a fox", data, e)

    def test_remix_edits_with_kontext_first(self):
        png = (b"\x89PNG\r\n\x1a\n" + b"\0" * 8 + b"IHDR" + (64).to_bytes(4, "big") + (64).to_bytes(4, "big") + b"\0" * 40)
        url = "data:image/png;base64," + __import__("base64").b64encode(png).decode()
        with mock.patch.object(images, "edit", return_value={"engine": "kontext"}) as ed, \
                mock.patch.object(images.providers, "chat", side_effect=AssertionError("no redraw when the edit works")):
            self.assertEqual(images.remix(url, "make it night")["engine"], "kontext")
        ed.assert_called_once()

    def test_remix_falls_back_to_describe_and_redraw(self):
        png = b"\x89PNG\r\n\x1a\n" + b"\0" * 60
        url = "data:image/png;base64," + __import__("base64").b64encode(png).decode()
        with mock.patch.object(images, "edit", side_effect=images.ProviderError("HTTP 429: quota")), \
                mock.patch.object(images.providers, "chat", return_value=("a night scene", "x/y")), \
                mock.patch.object(images, "generate", return_value={"engine": "flux-fast"}) as gen:
            self.assertEqual(images.remix(url, "make it night")["engine"], "flux-fast")
        gen.assert_called_once()


class ComputerTool(unittest.TestCase):
    def test_power_needs_a_yes(self):
        import agent
        asked = []
        with mock.patch.object(workspace, "computer_do", side_effect=AssertionError("must not run")):
            r = agent.computer({"action": "poweroff"}, approve=lambda k, a: asked.append((k, a)) or False)
        self.assertIn("error", r)
        self.assertEqual(asked, [("computer", {"action": "poweroff"})])
        with mock.patch.object(workspace, "computer_do", side_effect=AssertionError("must not run")):
            self.assertIn("error", agent.computer({"action": "reboot"}, approve=None))

    def test_everyday_controls_need_no_yes(self):
        import agent
        with mock.patch.object(workspace, "computer_do", return_value={"ok": True}) as do:
            agent.computer({"action": "volume", "value": 30}, approve=None)
            agent.computer({"action": "play_pause"}, approve=None)
        # the agent's calls carry _actor so workspace.computer_do can attribute them in the audit log
        self.assertEqual(do.call_args_list[0].args[0], {"op": "volume", "value": 30, "_actor": "agent"})
        self.assertEqual(do.call_args_list[1].args[0], {"op": "play", "_actor": "agent"})

    def test_routines_never_get_it(self):
        import agent
        self.assertNotIn("computer", agent.UNATTENDED)
        self.assertIn("computer", workspace.WEB_TOOLS)

    def test_phone_tries_the_fast_models_first(self):
        import agent
        fake = [("nvidia", "nvidia/nemotron-3-ultra-550b-a55b"), ("nvidia", "nvidia/nemotron-3.5-super-vl-120b-a12b")]
        with mock.patch.object(agent.providers, "ready", return_value=True), \
                mock.patch.object(agent.providers, "cooling", return_value=False), \
                mock.patch.object(agent.providers, "resting", return_value=False), \
                mock.patch.object(agent.providers, "models", return_value=[m for _, m in fake]):
            self.assertEqual(agent.tool_models(quick=True)[0][1], "nvidia/nemotron-3.5-super-vl-120b-a12b")
            self.assertEqual(agent.tool_models()[0][1], "nvidia/nemotron-3-ultra-550b-a55b")


class FreeUpSpace(unittest.TestCase):
    """The Computer page's Free up space card: only known cache folders can be
    emptied, and emptying keeps the folder itself."""

    def test_only_listed_caches_can_be_emptied(self):
        for key in ("pacman", "journal", "../etc", "", "home"):
            self.assertFalse(workspace.space_clean({"key": key})["ok"], key)

    def test_empties_contents_keeps_the_folder(self):
        with tempfile.TemporaryDirectory() as d:
            cache = os.path.join(d, "yay")
            os.makedirs(os.path.join(cache, "pkg", "src"))
            with open(os.path.join(cache, "pkg", "src", "a.tar"), "w", encoding="utf-8") as f:
                f.write("x" * 100)
            with open(os.path.join(cache, "top.log"), "w", encoding="utf-8") as f:
                f.write("y")
            outside = os.path.join(d, "keep.txt")
            with open(outside, "w", encoding="utf-8") as f:
                f.write("keep")
            os.symlink(outside, os.path.join(cache, "link"))         # a link inside: removed, its target kept
            with mock.patch.dict(workspace.SPACE_CLEAN, {"yay": ("AUR build cache", "yay", cache)}):
                self.assertTrue(workspace.space_clean({"key": "yay"})["ok"])
            self.assertTrue(os.path.isdir(cache))
            self.assertEqual(os.listdir(cache), [])
            self.assertTrue(os.path.exists(outside))



class NoPillow(unittest.TestCase):
    """Pillow is optional (docs/PACKAGING.md). With it missing, the picture features say "none" instead of failing."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.img = os.path.join(self.tmp, "w.png")
        with open(self.img, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + b"0" * 40)
        p = mock.patch.dict(sys.modules, {"PIL": None, "PIL.Image": None})   # makes `from PIL import Image` raise ImportError
        p.start()
        self.addCleanup(p.stop)

    def test_the_accent_from_a_picture_is_simply_absent(self):
        with mock.patch.object(workspace, "HYDE_CACHE", self.tmp):
            self.assertIsNone(workspace.wall_palette(self.img))

    def test_making_a_jpeg_raises_import_error_which_the_routes_turn_into_404(self):
        with self.assertRaises(ImportError):
            workspace._jpeg_once(self.img, os.path.join(self.tmp, "out"), lambda im: im, 80)


if __name__ == "__main__":
    unittest.main()


class BigImageModels(unittest.TestCase):
    """The newest open image models on their makers' Spaces: sizes they take and their replies."""
    def test_sizes(self):
        import images
        self.assertEqual(images._fit(1344, 768), (1024, 576))       # FLUX.2's Spaces take 1024 a side
        self.assertEqual(images._fit(768, 1344), (576, 1024))
        self.assertEqual(images._fit(1024, 1024), (1024, 1024))
        self.assertEqual(images._zsize(1344, 768), "1280x720 ( 16:9 )")
        self.assertEqual(images._zsize(1024, 1024), "1024x1024 ( 1:1 )")
        self.assertEqual(images._zsize(896, 1152), "896x1152 ( 7:9 )")
        self.assertEqual(images.AUTO[:3], ["flux2-dev", "qwen-image", "z-image"])
        self.assertTrue({"z-image", "flux2-dev", "qwen-image"} <= set(images.ENGINES))
        self.assertTrue(set(images.AUTO) <= set(images.ENGINES))

    def test_a_gallery_reply_gives_its_first_picture(self):
        import images
        space = "https://tongyi-mai-z-image-turbo.hf.space"
        stream = [b"event: complete\n", ('data: [[{"image": {"url": "%s/file=a.png"}, "caption": null}], "", 7]\n' % space).encode()]
        queued = mock.MagicMock()
        queued.__enter__.return_value = iter(stream)
        png = b"\x89PNG\r\n\x1a\n" + b"\0" * 32
        with mock.patch.object(images, "_open", side_effect=[(b'{"event_id": "e1"}', ""), (png, "image/png")]) as op, \
                mock.patch("urllib.request.urlopen", return_value=queued):
            self.assertEqual(images._hf_space(space, "x", 1024, 1024, 1, fn="generate", data=["x"]), png)
        self.assertEqual(op.call_args_list[1][0][0].full_url, space + "/file=a.png")
