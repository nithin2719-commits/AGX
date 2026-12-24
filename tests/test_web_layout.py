"""The pages line up: every page has the same two edges and first line, the bar's title and button stand on them, and the
pages used less are one click away behind More."""
import unittest

import webharness as H

PAGES = ["projects", "images", "compare", "crew", "routines", "workers", "computer", "phone", "remote", "ctf", "api", "os"]
EDGES = """page => {
  const view = document.querySelector('#view-' + page), m = view.getBoundingClientRect(), bar = view.querySelector('.vbar'), sc = view.querySelector('.vscroll');
  const seen = e => e && e.offsetParent && e.getBoundingClientRect().width > 0;
  const box = sc ? sc.firstElementChild : view.querySelector('.rc-wrap'), b = box.getBoundingClientRect(), cs = getComputedStyle(box);
  const menu = bar.querySelector('.menu'), title = bar.querySelector('.vtitle b').getBoundingClientRect(), last = [...bar.children].filter(seen).pop();
  return {left: b.left + parseFloat(cs.paddingLeft) - m.left, right: b.right - parseFloat(cs.paddingRight) - m.left,
    title: (seen(menu) ? menu.getBoundingClientRect().left : title.left) - m.left, button: last.matches('.btn') ? last.getBoundingClientRect().right - m.left : null,
    top: parseFloat(cs.paddingTop), sideways: (sc ? sc.scrollWidth - sc.clientWidth : 0) + document.documentElement.scrollWidth - innerWidth};
}"""


class OneColumn(H.DashboardCase):
    def test_every_page_stands_on_the_same_edges(self):
        for w, h in ((1516, 794), (753, 794), (372, 391)):
            ctx = self.browser.new_context(viewport={"width": w, "height": h}, reduced_motion="reduce")
            pg = ctx.new_page()
            self.opened(pg)
            seen = {}
            for page in PAGES:
                pg.evaluate("h => { location.hash = h; }", "#/" + page)
                pg.wait_for_function("v => VIEW === v", arg=page)
                r = seen[page] = pg.evaluate(EDGES, page)
                with self.subTest(size=(w, h), page=page):
                    self.assertAlmostEqual(r["title"], r["left"], delta=1)            # the title stands on the content's left edge
                    if r["button"] is not None:
                        self.assertAlmostEqual(r["button"], r["right"], delta=1)      # and the button on its right one
                    self.assertEqual(r["sideways"], 0)
            for k, tol in (("left", 1), ("right", 1)):
                self.assertLessEqual(max(r[k] for r in seen.values()) - min(r[k] for r in seen.values()), tol, (w, h, k, seen))
            self.assertEqual({r["top"] for p, r in seen.items() if p != "remote"}, {28}, (w, h))
            ctx.close()

    def test_every_page_is_in_one_straight_line_in_any_window(self):
        ctx = self.browser.new_context(viewport={"width": 1516, "height": 794}, reduced_motion="reduce")
        pg = ctx.new_page()
        self.opened(pg)
        names = "[...document.querySelectorAll('.rail-line [data-nav]')].map(a => a.dataset.nav)"
        self.assertEqual(sorted(pg.evaluate(names)), sorted(PAGES + ["chat"]))
        keys = [k for k in pg.evaluate("[...document.querySelectorAll('.rail-line [data-nav]')].map(a => (a.getAttribute('aria-keyshortcuts') || '').slice(4))") if k]
        self.assertEqual(keys, list("1234567890"))                                       # the line follows the keys
        for w, h in ((1516, 794), (1516, 391), (1516, 560), (753, 391), (390, 780), (2560, 1300)):
            pg.set_viewport_size({"width": w, "height": h})
            pg.evaluate("setSide(true)")
            pg.wait_for_timeout(80)
            r = pg.evaluate("""() => { const all = [...document.querySelectorAll('.rail .nav')].filter(a => a.offsetWidth).map(a => a.getBoundingClientRect()), line = [...document.querySelectorAll('.rail-line .nav')].map(a => a.getBoundingClientRect());
                const steps = line.slice(1).map((r, i) => Math.round((r.top - line[i].top) * 10) / 10);
                return {x: new Set(all.map(r => Math.round(r.left + r.width / 2))).size, small: Math.min(...all.map(r => r.height)), bottom: Math.max(...all.map(r => r.bottom)), over: all.slice(1).filter((r, i) => r.top < all[i].bottom - .5).length,
                  even: Math.max(...steps) - Math.min(...steps)}; }""")
            with self.subTest(size=(w, h)):
                self.assertEqual((r["x"], r["over"]), (1, 0), r)                         # one column, nothing on top of anything
                self.assertLessEqual(r["even"], .6, r)                                  # evenly spaced
                self.assertLessEqual(r["bottom"], h, r)
                self.assertGreaterEqual(r["small"], 22, r)
        pg.set_viewport_size({"width": 1516, "height": 794})
        for digit, page in (("4", "compare"), ("9", "remote"), ("0", "api"), ("5", "crew"), ("8", "phone")):
            pg.keyboard.press("Alt+Digit" + digit)
            pg.wait_for_function("v => VIEW === v", arg=page)
        pg.click('.rail-line [data-nav="workers"]')
        pg.wait_for_function("VIEW === 'workers'")
        self.assertEqual(pg.evaluate("kItems().filter(i => i.g === 'Pages').length"), len(PAGES) + 1)                # Ctrl K knows every page
        ctx.close()

    def test_the_home_is_whole_after_any_resize(self):
        """A window made small and big again: nothing cut, the home at its top, no reading alone on a line."""
        ctx = self.browser.new_context(viewport={"width": 1516, "height": 794}, reduced_motion="reduce")
        pg = ctx.new_page()
        self.opened(pg)
        pg.evaluate("""() => { const g = document.querySelector('#gauges'); g.hidden = false; g.innerHTML = Array(6).fill('<span class="st">Reading <b>100 %</b></span>').join(''); }""")
        for w, h in ((1516, 794), (753, 794), (753, 391), (372, 391), (372, 191), (372, 794), (961, 600), (1516, 391), (1516, 794)):
            pg.set_viewport_size({"width": w, "height": h})
            pg.wait_for_timeout(150)
            r = pg.evaluate("""() => { const b = q => document.querySelector(q).getBoundingClientRect(), t = b('.deck-top'), c = b('.composer'), m = b('#view-chat'), s = document.querySelector('#chatscroll');
                const rows = {}; for (const x of document.querySelectorAll('#gauges .st')) if (x.offsetWidth) { const y = Math.round(x.getBoundingClientRect().top); rows[y] = (rows[y] || 0) + 1; }
                return {top: t.top - m.top, gap: c.top - t.bottom, end: innerHeight - c.bottom, rows: Object.values(rows), scroll: s.scrollTop, over: s.scrollHeight - s.clientHeight}; }""")
            with self.subTest(size=(w, h)):
                self.assertGreaterEqual(min(r["top"], r["gap"], r["end"]), 0, r)
                self.assertEqual((r["scroll"], max(r["over"], 1)), (0, 1), r)
                self.assertLessEqual(len(set(r["rows"])), 1, r)
                if h <= 540:
                    self.assertEqual(r["rows"], [], r)
        ctx.close()

    def test_the_crew_page_says_when_an_agent_cannot_start(self):
        """agy renamed its models: 556 runs stopped after a second, and the page only said "No commit"."""
        ctx = self.browser.new_context(viewport={"width": 1516, "height": 794}, reduced_motion="reduce")
        pg = ctx.new_page()
        self.opened(pg)
        pg.evaluate("location.hash = '#/crew'")
        pg.wait_for_function("VIEW === 'crew'")
        show = """gone => { TICKING = true; DATA = [{name: 'demo', agents: {agy: {state: 'nocommit', task: 'write a test', updated: ''}}, tasks: {done: 1, todo: 2, doing: 0}, work: {}, all_tasks: []}];
            MODELS = {claude: [{id: 'opus', label: 'Opus'}, {id: 'haiku', label: 'Haiku'}], agy: [{id: 'new-high', label: 'New (High)'}, {id: 'new-low', label: 'New (Low)'}]};
            SET = {model_claude: 'opus', model_agy: gone ? 'old-name' : 'new-high'}; renderCrew(); return document.querySelector('#crewagents').innerText; }"""
        text = pg.evaluate(show, True)
        self.assertIn("Cannot start", text)
        self.assertIn("old-name is gone", text)
        pg.evaluate("document.querySelector('#crewagents [data-do=openModels]').click()")
        self.assertTrue(pg.is_visible("#m-agy"))
        pg.keyboard.press("Escape")
        text = pg.evaluate(show, False)
        self.assertNotIn("Cannot start", text)
        self.assertIn("New (High)", text)
        text = pg.evaluate("""() => { Object.assign(DATA[0].agents.agy, {state: 'limit', task: 'its plan is used up until 23 Dec 22:50', note: 'model old-name is gone, it ran on its default'});
            SET.model_agy = 'old-name'; renderCrew(); return document.querySelector('#crewagents').innerText; }""")
        self.assertIn("Plan used up", text)
        self.assertIn("it ran on its default", text)                       # it helped itself, so nothing is broken
        self.assertNotIn("Cannot start", text)
        ctx.close()

    def test_a_task_reads_like_a_sentence(self):
        ctx = self.browser.new_context(viewport={"width": 1516, "height": 794}, reduced_motion="reduce")
        pg = ctx.new_page()
        self.opened(pg)
        self.assertEqual(pg.evaluate("taskText('Scan `a.py` for <b> and `c')"), "Scan <code>a.py</code> for &lt;b&gt; and c")
        cut = pg.evaluate("taskText('word '.repeat(31) + 'socket, faili')")                                          # the runner keeps 160 characters
        self.assertTrue(cut.endswith("socket…"), cut[-30:])
        ctx.close()


if __name__ == "__main__":
    unittest.main()
