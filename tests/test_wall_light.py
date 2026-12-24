"""The page takes its light from the wallpaper: its two strongest colours, a moving one as a small looping video, and words that
stay readable over whatever picture is behind them. Its typefaces come from this machine too."""
import io
import os
import sys
import tempfile
import time
import unittest
import urllib.request
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import dashboard
import workspace
from webharness import NO_BROWSER, ROOT, DashboardCase

try:
    from PIL import Image, ImageDraw
except ImportError:
    Image = None
try:
    import av  # noqa: F401
    HAVE_AV = True
except ImportError:
    HAVE_AV = False


def two_lights(size=(640, 360)):
    """Dark, with a red light on the left and a cyan one on the right."""
    im = Image.new("RGB", size, (6, 6, 10))
    d = ImageDraw.Draw(im)
    d.ellipse((40, 60, 200, 300), fill=(255, 30, 50))
    d.ellipse((430, 60, 600, 300), fill=(20, 220, 255))
    return im


@unittest.skipIf(Image is None, "needs Pillow")
class Glow(unittest.TestCase):
    def hue(self, hex_):
        import colorsys
        return round(colorsys.rgb_to_hsv(*(int(hex_[i:i + 2], 16) / 255 for i in (0, 2, 4)))[0] * 360)

    def test_two_colours_in_the_order_they_stand(self):
        left, right = workspace._glow_from(two_lights())
        self.assertTrue(self.hue(left) < 20 or self.hue(left) > 340, left)
        self.assertTrue(175 < self.hue(right) < 205, right)

    def test_one_colour_twice_and_a_grey_picture_none(self):
        a, b = workspace._glow_from(Image.new("RGB", (64, 64), (30, 200, 60)))
        self.assertEqual(a, b)
        self.assertIsNone(workspace._glow_from(Image.new("RGB", (64, 64), (128, 128, 128))))

    @unittest.skipUnless(HAVE_AV, "needs PyAV")
    def test_a_moving_wallpaper_becomes_one_small_video_and_a_still_one_none(self):
        with tempfile.TemporaryDirectory() as d:
            gif, still = os.path.join(d, "a.gif"), os.path.join(d, "b.gif")
            frames = [two_lights((320, 180)).rotate(i * 8) for i in range(8)]
            frames[0].save(gif, save_all=True, append_images=frames[1:], duration=60, loop=0)
            frames[0].save(still)
            for src, moves in ((gif, True), (still, False)):
                with mock.patch.object(workspace, "wallpaper_path", return_value=src), mock.patch.object(workspace, "WALL_DIR", os.path.join(d, "w")):
                    self.assertIsNone(workspace.wall_video(), "made in the background, never while a page waits")
                    out, end = workspace._wall_video_file(src), time.time() + 20
                    while not os.path.exists(out) or workspace._WALL_LOCK.locked():
                        self.assertLess(time.time(), end)
                        time.sleep(.05)
                    got = workspace.wall_video()
                    self.assertEqual(bool(got), moves)
                    if moves:
                        with open(got, "rb") as f:
                            self.assertEqual(f.read(4), b"\x1aE\xdf\xa3", "a WebM file")


class Queue(unittest.TestCase):
    def test_waiting_tasks_show_even_behind_a_long_list_of_finished_ones(self):
        """The first 60 lines of an old backlog are all done: the queue came up empty with work waiting."""
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, ".agent-team"))
            with open(os.path.join(d, ".agent-team", "backlog.md"), "w", encoding="utf-8") as f:
                f.write("".join(f"- [x] done {i}\n" for i in range(150)) + "- [~] being built\n- [ ] still to do\n")
            with mock.patch.object(dashboard, "all_projects", return_value=[(d, True)]):
                got = dashboard.collect()
        rows = [p for p in (got.get("projects") if isinstance(got, dict) else got) if p.get("all_tasks")][0]["all_tasks"]
        texts = [t["text"] for t in rows]
        self.assertIn("being built", texts)
        self.assertIn("still to do", texts)
        self.assertIn("done 149", texts)
        self.assertLessEqual(len(rows), 120)


@unittest.skipIf(NO_BROWSER or Image is None, "needs Playwright, Chromium and Pillow")
class Look(DashboardCase):
    @classmethod
    def prepare(cls, state_dir):
        cls.wall = os.path.join(os.path.dirname(state_dir), "home", ".cache", "hyde", "wall.set")
        os.makedirs(os.path.dirname(cls.wall))
        two_lights((1600, 900)).save(cls.wall, "PNG")

    def test_the_page_wears_the_wallpapers_two_colours(self):
        pg = self.page(still=True)
        self.opened(pg)
        pg.wait_for_function("getComputedStyle(document.documentElement).getPropertyValue('--hot').trim() !== ''")
        hot, cool = pg.evaluate("['--hot', '--cool'].map(v => getComputedStyle(document.documentElement).getPropertyValue(v).trim())")
        self.assertNotEqual(hot.lower(), cool.lower())

    def test_the_page_changes_together_with_the_desktop(self):
        """It asked once a minute. HyDE swaps the picture first and writes its colours a moment later: both have to arrive."""
        colours, first = os.path.join(os.path.dirname(self.wall), "wall.dcol"), self.wall + ".first"
        os.rename(self.wall, first)
        os.symlink(first, self.wall)
        try:
            pg = self.page()
            self.opened(pg)
            pg.wait_for_function("WALL.d && followWall.on")
            before = pg.evaluate("WALL.d.v")
            pg.evaluate("toggleKeys()")
            second = self.wall + ".second"
            Image.new("RGB", (3200, 1800), (10, 90, 40)).save(second, "PNG")
            os.remove(self.wall)
            os.symlink(second, self.wall)
            pg.wait_for_function("v => WALL.d.v !== v && getComputedStyle(document.querySelector('.wall')).backgroundImage.includes(WALL.d.v)", arg=before, timeout=3000)
            with open(colours, "w", encoding="utf-8") as f:
                f.write('dcol_mode="dark"\ndcol_pry1="101010"\ndcol_1xa5="AA5500"\ndcol_1xa7="FF8800"\ndcol_1xa9="FFCC99"\n')
            pg.wait_for_function("WALL.d.palette.accent === 'FF8800' && LOOK.wallAcc === 'FF8800'", timeout=3000)
            alpha = pg.evaluate("(c => c.includes('/') ? parseFloat(c.split('/')[1]) : parseFloat(c.split(',')[3] ?? 1))(getComputedStyle(document.querySelector('#keyspanel')).backgroundColor)")
            self.assertLess(alpha, .7, "Settings is glass: the page shows through it")
        finally:
            for f in (self.wall, colours):
                if os.path.lexists(f):
                    os.remove(f)
            os.rename(first, self.wall)

    def test_the_typefaces_come_from_here_and_nothing_is_asked_of_anyone_else(self):
        pg, asked = self.page(still=True), []
        pg.on("request", lambda r: asked.append(r.url))
        self.opened(pg)
        pg.wait_for_timeout(400)
        self.assertEqual([u for u in asked if not u.startswith((self.url, "data:", "blob:"))], [])
        loaded = pg.evaluate("document.fonts.ready.then(() => [...document.fonts].filter(f => f.status === 'loaded').map(f => f.family.replace(/[\"']/g, '')))")
        self.assertTrue({"Orbitron", "Atkinson Hyperlegible Next"} <= set(loaded), loaded)
        for f in dashboard.FONTS:
            with urllib.request.urlopen(f"{self.url}fonts/{f}.woff2", timeout=5) as r:
                self.assertEqual((r.headers["Content-Type"], r.read(4)), ("font/woff2", b"wOF2"))
        self.assertTrue(os.path.isfile(os.path.join(ROOT, "web", "fonts", "LICENSES.txt")))

    def test_the_homes_words_stay_readable_over_a_white_and_a_dark_picture(self):
        """The shade under the words is measured from the picture itself: the clock keeps 4.5 to 1 against the pixels behind it."""
        lin = lambda c: c / 12.92 if c <= .03928 else ((c + .055) / 1.055) ** 2.4                    # noqa: E731
        lum = lambda p: sum(k * lin(c / 255) for k, c in zip((.2126, .7152, .0722), p[:3]))           # noqa: E731
        try:
            for name, colour in (("white", (255, 255, 255)), ("dark", (8, 8, 12))):
                Image.new("RGB", (1600, 900), colour).save(self.wall, "PNG")
                pg = self.page(1536, 760, still=True)
                self.opened(pg)
                pg.wait_for_function("getComputedStyle(document.querySelector('#view-chat')).getPropertyValue('--shade').trim() !== ''")
                pg.wait_for_timeout(900)
                box = pg.evaluate("(() => { const r = document.querySelector('#greet .sg, #greet h1, #greet').getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; })()")
                im = Image.open(io.BytesIO(pg.screenshot(scale="css"))).convert("RGB").crop((int(box[0]), int(box[1]), int(box[0] + box[2]), int(box[1] + box[3])))
                px = sorted(lum(p) for p in im.getdata())
                behind, words = px[len(px) // 2], px[-max(1, len(px) // 400)]
                self.assertGreater((max(words, behind) + .05) / (min(words, behind) + .05), 4.5, name)
        finally:
            two_lights((1600, 900)).save(self.wall, "PNG")


if __name__ == "__main__":
    unittest.main()
