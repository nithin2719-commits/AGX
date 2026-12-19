"""The voice sphere in a real browser: it draws, takes its colour from the state, swells with the level it is given,
sheds dust, stops when hidden, and holds still (but still paints) when motion is reduced."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from webharness import NO_BROWSER, DashboardCase

SHOW = "VOICE.live = true; $('#livevoice').hidden = false; _lvUI('%s', 'AGX Voice', 'test');"
STATS = """() => { const c = document.querySelector('#lv-orb canvas'), x = c.getContext('2d'), d = x.getImageData(0, 0, c.width, c.height).data;
  let lit = 0, r = 0, g = 0, b = 0, far = 0; const w = c.width, R = w * .33;
  for (let i = 0; i < d.length; i += 4) if (d[i + 3] > 40) { lit++; r += d[i]; g += d[i + 1]; b += d[i + 2];
    const px = (i / 4) % w - w / 2, py = Math.floor(i / 4 / w) - w / 2; if (Math.hypot(px, py) > R * 1.25) far++; }
  return {lit, r: r / (lit || 1), g: g / (lit || 1), b: b / (lit || 1), far, size: [c.clientWidth, c.clientHeight], w, state: VSPHERE.read()}; }"""


@unittest.skipIf(NO_BROWSER, "needs Playwright and Chromium")
class Sphere(DashboardCase):
    def go(self, still=False, width=1440):
        pg = self.page(width=width, still=still)
        self.opened(pg)
        pg.evaluate(SHOW % "LISTENING")
        pg.wait_for_selector("#lv-orb canvas")
        pg.wait_for_timeout(600)
        return pg

    def test_it_draws_a_sphere_of_dots_in_the_state_colour(self):
        pg = self.go()
        s = pg.evaluate(STATS)
        self.assertGreater(s["lit"], 300, s)                        # a globe, not an empty box
        self.assertTrue(60 <= min(s["size"]) <= 90, s["size"])      # small beside the chat
        self.assertGreater(s["g"], s["r"] * 1.3, s)                 # listening is ice blue
        self.assertGreater(s["b"], s["r"] * 1.3, s)
        pg.evaluate("_lvUI('THINKING', 'AGX Voice', 'x')")
        pg.wait_for_timeout(900)                                    # the colour eases over
        t = pg.evaluate(STATS)
        self.assertGreater(t["r"], t["b"] * 1.5, t)                 # thinking is amber
        self.assertEqual(t["state"]["mode"], "thinking")
        pg.evaluate("_lvUI('ERROR', 'AGX Voice', 'x')")
        pg.wait_for_timeout(900)
        e = pg.evaluate(STATS)
        self.assertGreater(e["r"], e["g"] * 1.5, e)

    def test_it_swells_and_sheds_dust_only_with_a_level(self):
        pg = self.go()
        pg.evaluate("VSPHERE.level(0)")
        pg.wait_for_timeout(900)
        quiet = pg.evaluate(STATS)
        pg.evaluate("VSPHERE.level(1)")
        pg.wait_for_timeout(1200)
        loud = pg.evaluate(STATS)
        self.assertGreater(loud["state"]["dust"], quiet["state"]["dust"] + 3, (quiet["state"], loud["state"]))
        self.assertGreater(loud["far"], quiet["far"], "loud should reach farther from the centre")
        self.assertGreater(loud["state"]["level"], .7)

    def test_it_keeps_moving_while_listening_and_stops_when_hidden(self):
        pg = self.go()
        a = pg.evaluate("document.querySelector('#lv-orb canvas').toDataURL()")
        pg.wait_for_timeout(300)
        b = pg.evaluate("document.querySelector('#lv-orb canvas').toDataURL()")
        self.assertNotEqual(a, b, "the globe should turn")
        self.assertTrue(pg.evaluate("VSPHERE.read().running"))
        pg.evaluate("$('#livevoice').hidden = true")
        pg.wait_for_timeout(300)
        self.assertFalse(pg.evaluate("VSPHERE.read().running"), "no drawing while it is out of sight")

    def test_speaking_without_a_measurable_voice_is_a_steady_pulse_not_a_fake_level(self):
        pg = self.go()
        pg.evaluate("_lvUI('SPEAKING', 'AGX Voice', 'x'); VSPHERE.pulse(true)")
        pg.wait_for_timeout(600)
        s = pg.evaluate("VSPHERE.read()")
        self.assertTrue(s["pulse"])
        pg.evaluate("VSPHERE.pulse(false); _lvUI('THINKING', 'AGX Voice', 'x')")
        self.assertFalse(pg.evaluate("VSPHERE.read().pulse"))

    def test_with_reduced_motion_it_paints_once_per_state_and_does_not_animate(self):
        pg = self.go(still=True)
        s = pg.evaluate(STATS)
        self.assertGreater(s["lit"], 300)
        self.assertFalse(s["state"]["running"])
        a = pg.evaluate("document.querySelector('#lv-orb canvas').toDataURL()")
        pg.wait_for_timeout(400)
        self.assertEqual(a, pg.evaluate("document.querySelector('#lv-orb canvas').toDataURL()"))

    def test_on_a_phone_it_fits_and_is_smaller(self):
        pg = self.go(width=390)
        self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth - innerWidth"), 0)
        s = pg.evaluate(STATS)
        self.assertLessEqual(s["size"][0], 90)
        self.assertGreater(s["lit"], 150)
        self.assertLessEqual(s["state"]["points"], 520)

    def test_the_stage_fills_the_window_with_a_large_sphere_and_escape_gives_it_back(self):
        pg = self.go()
        small = pg.evaluate(STATS)["size"][0]
        pg.click("#lv-stage")
        pg.wait_for_timeout(500)
        big = pg.evaluate(STATS)
        self.assertGreater(big["size"][0], small * 3, (small, big["size"]))
        self.assertGreater(big["lit"], 600)
        box = pg.evaluate("(() => { const r = document.querySelector('#livevoice').getBoundingClientRect(); return [r.width, r.height, innerWidth, innerHeight]; })()")
        self.assertEqual(box, [box[2], box[3], box[2], box[3]])
        self.assertEqual(pg.get_attribute("#lv-stage", "aria-pressed"), "true")
        self.assertTrue(pg.locator("#lv-mute").is_visible() and pg.locator('#livevoice [data-do="liveVoice"]').is_visible())
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(300)
        self.assertEqual(pg.get_attribute("#lv-stage", "aria-pressed"), "false")
        self.assertLess(pg.evaluate(STATS)["size"][0], big["size"][0] / 2)

    def test_ending_the_session_leaves_the_stage(self):
        pg = self.go()
        pg.click("#lv-stage")
        pg.evaluate("VOICE.live = false; _lvUI('IDLE', 'x', 'y')")
        self.assertFalse(pg.evaluate("document.body.classList.contains('lv-staged')"))

    def test_stop_shows_only_while_agx_thinks_or_speaks(self):
        pg = self.go()
        self.assertFalse(pg.locator("#lv-barge").is_visible())
        for state in ("THINKING", "SPEAKING"):
            pg.evaluate(f"_lvUI('{state}', 'AGX Voice', 'x')")
            self.assertTrue(pg.locator("#lv-barge").is_visible(), state)
        pg.evaluate("_lvUI('LISTENING', 'AGX Voice', 'x')")
        self.assertFalse(pg.locator("#lv-barge").is_visible())

    def test_settings_open_in_a_popover_and_close_with_escape_or_a_click_outside(self):
        pg = self.go()
        self.assertFalse(pg.locator("#lv-pop").is_visible())
        pg.click("#lv-setbtn")
        self.assertTrue(pg.locator("#lv-pop").is_visible())
        self.assertEqual(pg.get_attribute("#lv-setbtn", "aria-expanded"), "true")
        self.assertGreater(pg.locator("#lv-mic option").count(), 0)          # never an empty box
        self.assertGreater(pg.locator("#lv-voice option").count(), 0)
        pg.keyboard.press("Escape")
        self.assertFalse(pg.locator("#lv-pop").is_visible())
        pg.click("#lv-setbtn")
        pg.mouse.click(5, 5)
        self.assertFalse(pg.locator("#lv-pop").is_visible())
        self.assertEqual(pg.get_attribute("#lv-setbtn", "aria-expanded"), "false")

    def test_mute_says_what_the_button_will_do_and_shows_the_mic_off(self):
        pg = self.go()
        pg.click("#lv-mute")
        self.assertEqual(pg.get_attribute("#lv-mute", "aria-pressed"), "true")
        self.assertEqual(pg.get_attribute("#lv-mute", "aria-label"), "Turn the microphone on")
        self.assertEqual(pg.get_attribute("#lv-mute use", "href"), "#i-micoff")
        self.assertEqual(pg.inner_text("#lv-badge"), "Microphone off")

    def test_a_caption_that_only_repeats_the_state_is_not_shown_twice(self):
        pg = self.go()
        pg.evaluate("_lvUI('LISTENING', 'AGX Voice', 'Listening…')")
        self.assertFalse(pg.locator("#lv-caption").is_visible())
        pg.evaluate("_lvUI('SPEAKING', 'AGX Voice', 'Three meetings today.')")
        self.assertTrue(pg.locator("#lv-caption").is_visible())
        pg.click("#lv-stage")
        pg.evaluate("_lvUI('LISTENING', 'AGX Voice', 'Listening…')")
        self.assertFalse(pg.locator("#lv-caption").is_visible())

    def test_every_control_has_a_name(self):
        pg = self.go()
        for staged in (False, True):
            if staged:
                pg.click("#lv-stage")
            unnamed = pg.evaluate("""() => [...document.querySelectorAll('#livevoice button')].filter(b => b.getClientRects().length
                && !(b.getAttribute('aria-label') || b.innerText.trim())).map(b => b.outerHTML.slice(0, 80))""")
            self.assertEqual(unnamed, [], staged)


@unittest.skipIf(NO_BROWSER, "needs Playwright and Chromium")
class StartsOnStage(DashboardCase):
    """Starting live voice (with Chromium's fake microphone) opens straight onto the stage, unless it was collapsed."""
    BROWSER_ARGS = ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"]

    def test_it_opens_full_screen_and_remembers_a_collapse(self):
        pg = self.page(still=True, permissions=["microphone"])
        self.opened(pg)
        staged = "document.querySelector('#livevoice').classList.contains('stage')"
        pg.click("#clive")
        pg.wait_for_function(staged)
        pg.click("#lv-stage")                                        # collapse by hand
        self.assertFalse(pg.evaluate(staged))
        pg.click('#livevoice [data-do="liveVoice"]')                 # End
        pg.wait_for_selector("#livevoice", state="hidden")
        pg.click("#clive")
        pg.wait_for_selector("#livevoice:not([hidden])")
        pg.wait_for_timeout(500)
        self.assertFalse(pg.evaluate(staged))


if __name__ == "__main__":
    unittest.main()
