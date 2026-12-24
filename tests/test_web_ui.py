"""The web app in a real browser: the clock keeps time with the system clock,
the opening plays whole from its first frame and hands over cleanly, and the
fixes from the 4.1 UI audit stay fixed (the fold button's label, the Command
Center title, sidebar search inside chats).

Runs its own dashboard on a free port with a throwaway HOME and state, offline.
Needs Playwright and a Chromium-family browser; skipped without them, or with
AGX_SKIP_BROWSER=1. The full-text search itself is tested without a browser."""
import datetime
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import agent
import workspace
from webharness import NO_BROWSER, DashboardCase


class ChatSearch(unittest.TestCase):
    """workspace.chat_search, which the sidebar calls: words said inside a chat
    find it, not only words in its title."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.p = mock.patch.object(agent, "CHATS", self.tmp)
        self.p.start()
        agent.save_chat({"id": "trip-0001", "title": "Weekend plans",
                         "log": [{"role": "user", "content": "Find the ferry times to the lighthouse"},
                                 {"role": "assistant", "content": "The first ferry leaves at 9."}]})
        agent.save_chat({"id": "code-0002", "title": "Python help",
                         "log": [{"role": "user", "content": "why does my list sort fail"}]})

    def tearDown(self):
        self.p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_words_inside_a_chat_find_it(self):
        r = workspace.chat_search({"q": "lighthouse"})
        self.assertTrue(r["ok"])
        self.assertEqual([h["id"] for h in r["results"]], ["trip-0001"])
        self.assertIn("lighthouse", r["results"][0]["snippet"])

    def test_every_word_must_be_there(self):
        self.assertEqual(workspace.chat_search({"q": "ferry sort"})["results"], [])
        self.assertEqual([h["id"] for h in workspace.chat_search({"q": "ferry lighthouse"})["results"]], ["trip-0001"])

    def test_empty_and_one_letter_queries_find_nothing_without_error(self):
        for q in ("", "   ", "a"):
            self.assertEqual(workspace.chat_search({"q": q}), {"ok": True, "results": []}, q)


@unittest.skipIf(NO_BROWSER, "needs Playwright and Chromium")
class WebApp(DashboardCase):

    # ------------------------------------------------------------------ the clock
    def test_clock_ticks_on_the_second_and_reads_00_after_midnight(self):
        """The deck's seconds used to flip up to a second after the system
        clock's, and the bar's minute up to ten seconds late: both ran on an
        interval counted from when the page loaded. Time is frozen half a
        second into a second, then stepped 50 ms at a time across midnight."""
        pg = self.page(still=True)
        t0 = datetime.datetime(2026, 12, 14, 23, 59, 57, 500000)
        pg.clock.install(time=t0)
        pg.clock.pause_at(t0)
        pg.goto(self.url, wait_until="domcontentloaded")
        pg.wait_for_function("document.querySelector('#hsec') && document.querySelector('#hsec').dataset.t")
        read = ("[document.querySelector('#hsec').dataset.t, document.querySelector('#clock').textContent.trim(),"
                " document.querySelector('#hclock').dataset.t, Date.now()]")
        start = pg.evaluate("Date.now()")
        last, flips, seen = None, [], []
        for _ in range(70):                                       # 3.5 s
            pg.clock.run_for(50)
            sec, rail, deck, now = pg.evaluate(read)
            seen.append((now - start, sec, rail, deck))
            if sec != last and last is not None:
                flips.append(now % 1000)
            last = sec
        self.assertGreaterEqual(len(flips), 3, seen)
        for ms in flips:
            self.assertLess(ms, 60, f"the seconds flipped {ms} ms after the second: {seen}")
        after = [s for s in seen if s[0] >= 2600]                 # midnight is at 2.5 s
        self.assertTrue(after)
        for _, sec, rail, deck in after:
            self.assertEqual(rail, "00:00", "the bar's clock must flip with the minute")
            self.assertEqual(deck, "00:00")
        for _, sec, rail, deck in seen:
            self.assertNotIn("24:", rail + deck)
        self.assertEqual(pg.evaluate("new Date(2026, 0, 1, 0, 5).toLocaleTimeString([], HM)"), "00:05")

    def test_the_app_arrives_once_after_the_opening(self):
        """After the opening, the home deck used to play a second staged show: pieces rising one by one, the gauges
        sweeping up from zero and their numbers counting up from 0. It read as the page loading twice."""
        pg = self.page()
        pg.add_init_script("""window.__arrive = [];
          new MutationObserver(() => { if (document.body && document.body.classList.contains('arrive') && !window.__arrive.length)
            window.__arrive.push(Array.from(document.querySelectorAll('.deck-top, .deck-stats, .deck-recent, .st'))
              .map(e => getComputedStyle(e).animationName)); })
            .observe(document, {subtree: true, attributes: true, attributeFilter: ['class']});""")
        pg.goto(self.url, wait_until="domcontentloaded")
        pg.wait_for_selector("#boot", state="detached", timeout=20000)
        seen = pg.evaluate("window.__arrive")
        self.assertTrue(seen, "the app's arrival was not observed")
        self.assertFalse({"deckin", "gaugein"} & {x for n in seen[0] for x in n.split(", ")},
                         f"home pieces play a second staged show after the opening: {seen[0]}")
        pg.wait_for_selector("#gauges .st[data-k='mem'] b")
        first = pg.evaluate("document.querySelector(\"#gauges .st[data-k='mem'] b\").textContent")
        self.assertRegex(first, r"^[1-9]\d*%$", "the memory reading is counting up instead of showing its value")

    def test_a_refresh_that_changes_nothing_rewrites_nothing(self):
        """The 4-second refresh used to rewrite gauge attributes, crew buttons and hidden key-panel rows with the same
        values each time (flicker risk, wasted work)."""
        pg = self.page(still=True)
        self.opened(pg)
        pg.wait_for_function("HUD.d && document.querySelectorAll('#gauges .st').length > 0", timeout=20000)
        n = pg.evaluate("""() => { hudRender(); renderCrew && 0; const box = document.querySelector('#gauges'); let n = 0;
            const o = new MutationObserver(m => { n += m.length; }); o.observe(box, {subtree: true, attributes: true, childList: true, characterData: true});
            hudRender(); hudRender(); const rec = o.takeRecords(); o.disconnect(); return n + rec.length; }""")
        self.assertEqual(n, 0, "the computer line was rewritten with identical data")

    def test_the_computer_screen_does_not_jump_when_its_numbers_arrive(self):
        pg = self.page(still=True)
        pg.add_init_script("""window.__cls = 0; new PerformanceObserver(l => { for (const e of l.getEntries()) if (!e.hadRecentInput) window.__cls += e.value; })
            .observe({type: 'layout-shift', buffered: true});""")
        self.opened(pg, "#/computer")
        pg.wait_for_function("document.querySelector('#pcmeters').children.length > 0", timeout=20000)
        pg.wait_for_timeout(800)
        self.assertLess(pg.evaluate("window.__cls"), 0.05, "the page shifted when the health numbers loaded")

    def test_a_key_or_a_click_skips_the_opening(self):
        for how in ("key", "click"):
            pg = self.page()
            pg.goto(self.url, wait_until="domcontentloaded")
            pg.wait_for_function("BOOT.go", timeout=10000)
            self.assertFalse(pg.evaluate("BOOT.done"))
            pg.evaluate("BOOT.min = 60000")                # left alone it would play for a minute: only the key or the click can end it
            if how == "key":
                pg.keyboard.press("Space")
            else:
                pg.mouse.click(400, 300)
            self.assertTrue(pg.evaluate("BOOT.done"), f"{how} did not skip the opening")
            pg.wait_for_selector("#boot", state="detached", timeout=5000)
            self.assertFalse(pg.evaluate("document.querySelector('.app') && getComputedStyle(document.querySelector('.app')).visibility === 'hidden'"))

    def test_the_minute_turns_with_a_glitch_and_the_time_is_right_and_still_afterwards(self):
        pg = self.page()
        self.opened(pg)
        pg.evaluate("window.show = t => { const c = document.querySelector('#hclock'); c.dataset.t = ''; rollText(c, t); }; window.tick0 = deckClock; deckClock = () => {}")
        box = "(() => { const b = document.querySelector('#hclock').getBoundingClientRect(); return [b.x, b.y, b.width, b.height].map(Math.round); })()"
        for old, new, changed in (("12:34", "12:35", 1), ("22:59", "23:00", 4)):
            pg.evaluate("t => show(t)", new)
            want = pg.evaluate(box)
            pg.evaluate("([a, b]) => { show(a); glitchTime(document.querySelector('#hclock'), b); }", [old, new])
            pg.wait_for_timeout(90)
            self.assertEqual(pg.locator("#hclock .scram").count(), changed, new)
            pg.wait_for_function("!document.querySelector('.glitch') && !document.querySelector('#hclock .scram')", timeout=6000)
            self.assertEqual(pg.evaluate("document.querySelector('#hclock').textContent"), new)
            self.assertEqual(pg.evaluate(box), want, "it stands where it stood")

    def test_the_readings_draw_their_value(self):
        pg = self.page(still=True)
        self.opened(pg)
        pg.wait_for_function("HUD.d && document.querySelectorAll('#gauges .st').length > 0", timeout=20000)
        on = "k => document.querySelectorAll(`#gauges .st[data-k=\"${k}\"] .c.on`).length"
        for pct, status, wifi, cells, bars in ((100, "Discharging", 100, 8, 4), (50, "Charging", 40, 4, 2), (3, "Discharging", 5, 1, 1)):
            pg.evaluate("""([p, s, w]) => { hudFetch = () => {}; HUD.d.battery = {pct: p, status: s, minutes: 60}; HUD.d.wifi = {ssid: 'x', signal: w}; hudRender(); }""", [pct, status, wifi])
            self.assertEqual((pg.evaluate(on, "bat"), pg.evaluate(on, "wifi")), (cells, bars), pct)
            self.assertEqual(pg.locator("#gauges .bolt").is_visible(), status == "Charging")
            self.assertIn("charging" if status == "Charging" else "left", pg.get_attribute("#gauges .st[data-k='bat']", "aria-label"))

    def test_the_song_that_is_on_stands_over_the_readings(self):
        pg = self.page(still=True)
        self.opened(pg)
        pg.wait_for_function("HUD.d && document.querySelectorAll('#gauges .st').length > 0", timeout=20000)
        clock = "document.querySelector('#hclock').getBoundingClientRect().y"
        pg.evaluate("window.asked = []; hudFetch = () => {}; post = async b => { asked.push(b.op); return {ok: true}; }; songRender(null)")
        self.assertFalse(pg.locator("#hsong").is_visible())
        y = pg.evaluate(clock)
        pg.evaluate("songRender({title: 'A <b>very</b> long song name that does not end soon enough for this line', artist: 'Somebody & the Others', status: 'Playing'})")
        self.assertTrue(pg.locator("#hsong").is_visible())
        self.assertIn("A <b>very</b> long", pg.inner_text("#hsongt"), "a name is text, not page")
        self.assertEqual(pg.evaluate(clock), y, "the clock stays where it is")
        self.assertLess(pg.evaluate("document.querySelector('#hsong').getBoundingClientRect().bottom - document.querySelector('#gauges').getBoundingClientRect().top"), 0)
        self.assertTrue(pg.get_attribute("#hsong", "aria-label").startswith("Pause A <b>very"))
        pg.click("#hsong")
        self.assertEqual(pg.evaluate("asked"), ["play"], "a click pauses it")
        pg.evaluate("songRender({title: 'x', artist: '', status: 'Paused'})")
        self.assertEqual(pg.get_attribute("#hsong", "aria-label"), "Play x")

    def test_the_opening_follows_a_window_that_is_resized_while_it_plays(self):
        """A tiling desktop does that to every new window. The word's pixels went to the top left corner and built the time there."""
        for size, after in (((753, 391), 300), ((372, 191), 300), ((753, 391), 2700)):
            with self.subTest(size=size, after=after):
                pg = self.page(1500, 950)
                pg.goto(self.url, wait_until="domcontentloaded")
                pg.wait_for_selector(".boot.go", state="attached")
                pg.wait_for_timeout(after)
                pg.set_viewport_size({"width": size[0], "height": size[1]})
                pg.wait_for_function("BOOT.done && FX.to", timeout=15000)
                far = pg.evaluate("""() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(() => {
                    const a = document.querySelector('#hclock').getBoundingClientRect(), b = FX.bits, mid = k => b.reduce((s, p) => s + p[k], 0) / b.length;
                    done([Math.abs(mid('ex') - (a.left + a.right) / 2), Math.abs(mid('ey') - (a.top + a.bottom) / 2), FX.W, FX.H, a.bottom - document.querySelector('.dock').getBoundingClientRect().top]);
                })))""")
                self.assertLess(max(far[:2]), 14, "the pixels land on the time")
                self.assertEqual(tuple(far[2:4]), size)
                self.assertLess(far[4], 2, "the time is over the box, not behind it")

    def test_a_long_song_does_not_push_the_controls_off_the_computer_page(self):
        pg = self.page(1516, 794, still=True)
        self.opened(pg, "#/computer")
        pg.wait_for_selector("#pcmeters > *", timeout=20000)
        pg.evaluate("document.querySelector('#pcnow').innerHTML = '<b>' + 'A very long song title '.repeat(12) + '</b>'")
        self.assertLessEqual(pg.evaluate("Math.max(...[...document.querySelectorAll('.pc-side *')].filter(e => !e.closest('#pcnow')).map(e => e.getBoundingClientRect().right))"), 1516)

    def test_the_glitch_wears_the_chosen_palette(self):
        """It was red and blue whatever colour was chosen."""
        pg = self.page()
        pg.goto(self.url, wait_until="domcontentloaded")
        pg.wait_for_selector("#boot", state="detached", timeout=15000)
        hue = """k => { const c = document.createElement('canvas').getContext('2d', {willReadFrequently: true}); c.fillStyle = k; c.fillRect(0, 0, 1, 1);
            const [r, g, b] = c.getImageData(0, 0, 1, 1).data, M = Math.max(r, g, b), d = M - Math.min(r, g, b);
            return [d, d ? ((M === r ? (g - b) / d + 6 : M === g ? (b - r) / d + 2 : (r - g) / d + 4) * 60) % 360 : 0]; }"""
        for accent, colour in (("hex", "#7ee0b8"), ("hex", "#ffb86c"), ("hex", "#b4a2ff"), ("term", "#4f8cff"), ("mono", None)):
            pg.evaluate("([a, c]) => { LOOK.accent = a; if (c) LOOK.hex = c; applyLook(); const h = document.querySelector('#hclock'); h.dataset.t = '00:00'; glitchTime(h, '11:11'); }", [accent, colour])
            for side in ("::before", "::after"):
                got = pg.evaluate(hue, pg.evaluate("s => getComputedStyle(document.querySelector('#hclock'), s).color", side))
                if colour is None:
                    self.assertLess(got[0], 10, "a grey palette has a grey glitch")
                else:
                    want = pg.evaluate(hue, colour)
                    self.assertGreater(got[0], 60, "strong enough to be seen")
                    self.assertLess(abs((got[1] - want[1] + 180) % 360 - 180), 32, (colour, side, got, want))
        self.assertNotRegex(open(os.path.join(ROOT, "web", "app.css"), encoding="utf-8").read(), "ff2d55|2b7bff")

    def test_a_bright_wallpaper_darkens_the_panels_and_a_dark_one_does_not(self):
        pg = self.page(still=True)
        self.opened(pg)
        for colour, want in (("#ffffff", "bright"), ("#101418", None), ("#c8d8e8", "bright"), ("#1f4a2a", None)):
            pg.evaluate("""c => { const k = document.createElement('canvas'); k.width = 64; k.height = 36; const g = k.getContext('2d');
                g.fillStyle = c; g.fillRect(0, 0, 64, 36); wallTone(k.toDataURL()); }""", colour)
            pg.wait_for_timeout(250)
            self.assertEqual(pg.evaluate("document.documentElement.dataset.wall || null"), want, colour)

    def test_deck_clock_stays_on_one_line_with_a_long_subtitle(self):
        """In Image mode the greeting's subtitle is long; it used to take the clock's room, so the time
        broke across two lines (15:2 / 7) and the seconds stacked."""
        for width, height, scale in ((2560, 1440, 1.6667), (1440, 900, 1), (1100, 800, 1), (390, 844, 3)):
            ctx = self.browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=scale,
                                           reduced_motion="reduce")
            self.addCleanup(ctx.close)
            pg = ctx.new_page()
            self.opened(pg)
            for mode in ("chat", "image"):
                pg.evaluate(f"setMode('{mode}')")
                pg.wait_for_timeout(200)
                h_clock, h_sec = pg.evaluate("[document.querySelector('#hclock').getBoundingClientRect().height,"
                                             " document.querySelector('#hsec').getBoundingClientRect().height]")
                size = pg.evaluate("parseFloat(getComputedStyle(document.querySelector('#hclock')).fontSize)")
                self.assertLess(h_clock, size * 1.3, f"the clock wrapped at {width}x{height} in {mode} mode")
                self.assertLess(h_sec, 24, f"the seconds stacked at {width}x{height} in {mode} mode")

    # ------------------------------------------------------------------ the opening
    WATCH = """
      window.__boot = [];
      new MutationObserver(() => {
        const b = document.querySelector('#boot');
        const c = b ? b.className : 'gone', l = __boot[__boot.length - 1];
        if (!l || l.c !== c) __boot.push({t: performance.now(), c,
          app: document.querySelector('.app') ? getComputedStyle(document.querySelector('.app')).visibility : 'none'});
      }).observe(document, {subtree: true, childList: true, attributes: true, attributeFilter: ['class']});
    """

    def boot_events(self, pg):
        return pg.evaluate("window.__boot")

    def test_opening_starts_on_its_first_frame_and_hands_over(self):
        pg = self.page()
        pg.add_init_script(self.WATCH)
        pg.goto(self.url + "?intro", wait_until="domcontentloaded")
        pg.wait_for_selector("#boot", state="detached", timeout=20000)
        pg.wait_for_timeout(300)
        ev = self.boot_events(pg)
        go = next((e for e in ev if "go" in e["c"].split()), None)
        leave = next((e for e in ev if "leave" in e["c"].split() or "out" in e["c"].split()), None)
        self.assertIsNotNone(go, ev)
        self.assertIsNotNone(leave, ev)
        self.assertEqual(go["app"], "hidden", "the app under the opening is not painted while it plays")
        self.assertGreaterEqual(leave["t"] - go["t"], 2400,
                                f"the opening was cut short: it must run its full time from its first frame: {ev}")
        self.assertLessEqual(leave["t"] - go["t"], 5600, f"the 4.8 s limit counts from the first frame: {ev}")
        state = pg.evaluate("({fx: FX.on, done: BOOT.done, go: BOOT.go, app: getComputedStyle(document.querySelector('.app')).visibility})")
        self.assertEqual(state, {"fx": False, "done": True, "go": True, "app": "visible"})

    def test_opening_holds_its_css_until_the_first_frame(self):
        """Before .go, the ring and letters wait instead of running on their own clock."""
        pg = self.page()
        pg.add_init_script("""new MutationObserver((_, mo) => {
          const s = document.querySelector('.boot-mark span:last-child'), b = document.querySelector('#boot');
          if (!s || !b || window.__held) return;
          window.__held = b.classList.contains('go') ? 'missed' : getComputedStyle(s).animationPlayState;
          mo.disconnect();
        }).observe(document, {subtree: true, childList: true});""")
        pg.goto(self.url + "?intro", wait_until="domcontentloaded")
        held = pg.evaluate("window.__held")
        self.assertIn(held, ("paused, paused", "paused", "missed"))
        if held == "missed":
            self.skipTest("the first frame came before the check could run")

    def test_the_opening_is_an_animation_and_nothing_to_read(self):
        """No greeting and no list of checks: the name, its version and the ring, which lights up all the way round."""
        pg = self.page()
        pg.add_init_script("""window.__said = new Set(); window.__lit = 0; window.__mid = null; (function look() {
          const b = document.querySelector('#boot');
          if (b) { __said.add(b.innerText.replace(/\\s+/g, ' ').trim()); __lit = Math.max(__lit, b.querySelectorAll('#bootticks line[data-s]').length);
            const r = b.querySelector('.boot-core'); if (r && !__mid) { const q = r.getBoundingClientRect(); __mid = [q.left + q.width / 2 - innerWidth / 2, q.top + q.height / 2 - innerHeight / 2]; } }
          requestAnimationFrame(look); })();""")
        pg.goto(self.url + "?intro", wait_until="domcontentloaded")
        pg.wait_for_selector("#boot", state="detached", timeout=20000)
        said = " ".join(pg.evaluate("[...__said]")).lower()
        for word in ("good", "up late", "power", "crew", "phone", "disk", "checking"):
            self.assertNotIn(word, said)
        self.assertEqual(pg.evaluate("__lit"), 60, "the ring did not light all the way round before it left")
        self.assertLess(max(abs(v) for v in pg.evaluate("__mid")), 2, "the ring stands in the very middle")

    def test_the_word_becomes_the_time_without_a_gap_or_an_overlap(self):
        """The pixels used to vanish with the opening just before the digits faded in, so the clock blinked, and on their
        way they crossed the greeting. Now they stay until the digits are solid, and what is round the clock waits."""
        pg = self.page()
        pg.add_init_script("""window.__h = [];
          function ringAim() {           // how far from the middle of the time the ring is told to open, in pixels
            const c = document.querySelector('#hclock').getBoundingClientRect();
            return Math.abs(innerWidth / 2 + parseFloat(document.querySelector('.boot-core').style.getPropertyValue('--bx')) - (c.left + c.right) / 2);
          }
          (function look() {
          const b = document.querySelector('#boot'), d = document.querySelector('#hclock .roll'), g = document.querySelector('#greeth');
          if (document.body && b && d && b.classList.contains('leave')) __h.push({cls: document.body.className,
            digit: +getComputedStyle(d).opacity, hello: +getComputedStyle(g).opacity, bits: FX.on && FX.bits.length > 0, aim: ringAim(), block: getComputedStyle(b).pointerEvents});
          else if (!b && !window.__after && d) window.__after = {digit: +getComputedStyle(d).opacity};
          requestAnimationFrame(look); })();""")
        pg.goto(self.url + "?intro", wait_until="domcontentloaded")
        pg.wait_for_function("window.__after", timeout=20000)
        seen = pg.evaluate("window.__h")
        fly = [s for s in seen if "regroup" in s["cls"].split()]
        self.assertTrue(fly, "the flight was not observed")
        self.assertTrue(all(s["digit"] == 0 and s["hello"] == 0 and s["bits"] for s in fly))
        self.assertEqual({s["block"] for s in seen}, {"none"}, "the page can be used while the opening leaves")
        self.assertGreater(pg.evaluate("window.__after.digit"), 0.99, "the opening is gone before the time is solid")
        self.assertLess(max(s["aim"] for s in fly), 6, "the ring opens beside the clock, not over it")

    def test_the_opening_names_the_version_that_runs(self):
        from agx_env import VERSION
        pg = self.page()
        pg.goto(self.url + "?intro", wait_until="domcontentloaded")
        pg.wait_for_function("v => document.querySelector('#bootver') && document.querySelector('#bootver').textContent === v", arg=VERSION, timeout=8000)

    def test_a_command_in_a_tool_line_reads_as_code_and_stays_text(self):
        pg = self.page(still=True)
        self.opened(pg)
        got = pg.evaluate("toolsHTML({tools: [{name: 'run_command', label: 'ran `echo <img src=x onerror=alert(1)>` · exit 0'}]})")
        self.assertIn("<code>echo &lt;img", got)
        self.assertNotIn("<img", got)
        self.assertIn("#i-term", got)

    def test_reload_plays_the_short_opening(self):
        pg = self.page()
        pg.add_init_script(self.WATCH)
        self.opened(pg)
        pg.reload(wait_until="domcontentloaded")
        pg.wait_for_selector("#boot", state="detached", timeout=10000)
        ev = self.boot_events(pg)
        go = next(e for e in ev if "go" in e["c"].split())
        gone = next(e for e in ev if e["c"] == "gone")
        self.assertIn("quick", go["c"])
        self.assertLess(gone["t"] - go["t"], 3000, ev)

    def test_reduced_motion_opening_leaves_without_a_running_loop(self):
        pg = self.page(still=True)
        self.opened(pg, "?intro")
        self.assertEqual(pg.evaluate("[FX.on, BOOT.done, getComputedStyle(document.querySelector('.app')).visibility]"),
                         [False, True, "visible"])

    def test_effect_canvases_stay_under_the_pixel_cap(self):
        """A 2560x1440 screen at 166% (1536x864 CSS pixels) used to get two
        3.7-megapixel canvases redrawn every frame at 240 Hz."""
        for w, h, scale in ((1536, 864, 5 / 3), (1440, 900, 2), (390, 844, 3), (1280, 720, 1)):
            ctx = self.browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=scale)
            self.addCleanup(ctx.close)
            pg = ctx.new_page()
            pg.goto(self.url + "?intro", wait_until="domcontentloaded")
            d = pg.evaluate("fxDpr(innerWidth, innerHeight)")
            self.assertLessEqual(w * h * d * d, 2.1e6 * 1.01, (w, h, scale, d))
            self.assertGreaterEqual(d, 1)
            if w * h * scale * scale <= 2.1e6:
                self.assertAlmostEqual(d, min(scale, 2), places=3)   # small screens keep full sharpness

    # ------------------------------------------------------------------ audit fixes
    def test_fold_button_says_what_it_will_do(self):
        pg = self.page(still=True)
        self.opened(pg)
        f = pg.locator("#foldbtn")
        self.assertEqual(f.get_attribute("aria-label"), "Fold the panel (Ctrl+B)")
        f.click()
        self.assertEqual(f.get_attribute("aria-label"), "Unfold the panel (Ctrl+B)")
        self.assertEqual(f.get_attribute("aria-expanded"), "false")
        self.assertFalse(f.is_visible(), "folded, the panel (and its button) is out of sight")
        back = pg.locator('.rail [data-nav="chat"]')
        self.assertTrue(back.is_visible(), "folded on a wide screen, the rail must keep a way back")
        pg.reload(wait_until="domcontentloaded")
        pg.wait_for_selector("#boot", state="detached", timeout=15000)
        self.assertEqual(pg.locator("#foldbtn").get_attribute("aria-label"), "Unfold the panel (Ctrl+B)")
        pg.locator('.rail [data-nav="chat"]').click()
        self.assertEqual(pg.locator("#foldbtn").get_attribute("aria-label"), "Fold the panel (Ctrl+B)")
        self.assertTrue(pg.locator("#foldbtn").is_visible())

    def test_command_center_title_is_whole_on_desktop_and_phone(self):
        for w, h in ((1440, 900), (1280, 720), (390, 844)):
            pg = self.page(w, h, still=True)
            self.opened(pg, "#/os")
            pg.wait_for_selector("#view-os:not([hidden])")
            pg.wait_for_timeout(400)
            t = pg.evaluate("""(() => { const b = document.querySelector('#view-os .vtitle b'), r = b.getBoundingClientRect();
              return {w: r.width, sw: b.scrollWidth, cw: b.clientWidth, vis: getComputedStyle(b).visibility}; })()""")
            self.assertGreater(t["w"], 0, (w, t))
            self.assertLessEqual(t["sw"], t["cw"] + 1, f"title cut at {w}px: {t}")
            chip = pg.evaluate("(() => { const c = document.querySelector('#osvram'); return c.hidden ? 0 : c.getBoundingClientRect().height; })()")
            self.assertLess(chip, 30, f"the VRAM chip wraps at {w}px")
            hits = pg.evaluate("""(() => {           // nothing in the bar is drawn over the title
              const t = document.querySelector('#view-os .vtitle b').getBoundingClientRect();
              return [...document.querySelectorAll('#view-os .vbar > *:not(.vtitle)')].filter(e => {
                const r = e.getBoundingClientRect();
                return r.width && r.height && r.left < t.right - 1 && r.right > t.left + 1 && r.top < t.bottom && r.bottom > t.top;
              }).map(e => e.id || e.className); })()""")
            self.assertEqual(hits, [], f"drawn over the title at {w}px")

    def test_sidebar_search_finds_words_inside_chats(self):
        pg = self.page(still=True)
        self.opened(pg)
        saved = pg.evaluate("""post({action: 'chat_save', chat: {id: 'ui-search-01', title: 'Weekend plans',
          log: [{role: 'user', content: 'Find the ferry times to the lighthouse'}]}})""")
        self.assertTrue(saved.get("ok"), saved)
        pg.reload(wait_until="domcontentloaded")
        pg.wait_for_selector("#boot", state="detached", timeout=15000)
        q = pg.locator("#chatq")
        q.fill("lighthouse")
        pg.wait_for_selector("#sidechats a[href='#/c/ui-search-01']", timeout=5000)
        q.fill("zebraquartz")
        pg.wait_for_function("document.querySelector('#sidechats .side-empty') && "
                             "document.querySelector('#sidechats .side-empty').textContent.includes('zebraquartz')",
                             timeout=5000)
        q.press("Escape")
        pg.wait_for_selector("#sidechats a[href='#/c/ui-search-01']", timeout=5000)


if __name__ == "__main__":
    unittest.main()
