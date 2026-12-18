"""Dialogs hold the keyboard, in a real browser: focus stays inside the open dialog (Tab and Shift+Tab wrap),
Escape closes it, focus goes back to the control that opened it, and nothing behind it can be reached or
triggered by a shortcut while it is open. Covers the nine dialogs, the settings panel and the phone
sidebar. Runs its own dashboard (tests/webharness.py); skipped without Playwright and Chromium."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from webharness import NO_BROWSER, DashboardCase

DIALOGS = ("m-add", "m-models", "ov", "m-proj", "m-rt", "m-rep", "m-img", "m-keys", "m-k")


@unittest.skipIf(NO_BROWSER, "needs Playwright and Chromium")
class WebDialogs(DashboardCase):
    def chat(self, width=1440, height=900):
        pg = self.page(width=width, height=height, still=True)
        self.opened(pg)
        pg.wait_for_selector("#wsq", state="visible")
        return pg

    def inside(self, pg, sel):
        return pg.evaluate("s => { const d = document.querySelector(s), a = document.activeElement;"
                           " return !!d && d.contains(a) }", sel)

    def active(self, pg):
        return pg.evaluate("document.activeElement.id || document.activeElement.tagName")

    def open_from(self, pg, opener, dialog):
        pg.focus(opener)
        pg.evaluate("id => openModal(id)", dialog)
        self.assertFalse(pg.evaluate("id => document.getElementById(id).hidden", dialog))

    # ---------------------------------------------------------------- every dialog
    def test_focus_moves_into_each_dialog_and_back_on_escape(self):
        pg = self.chat()
        for d in DIALOGS:
            with self.subTest(d):
                self.open_from(pg, "#wsq", d)
                self.assertTrue(self.inside(pg, "#" + d), f"focus is not inside {d}")
                pg.keyboard.press("Escape")
                self.assertTrue(pg.evaluate("id => document.getElementById(id).hidden", d))
                self.assertEqual(self.active(pg), "wsq")
        self.assertEqual(pg.evaluate("document.querySelectorAll('[inert]').length"), 0)

    def test_tab_and_shift_tab_never_leave_the_dialog(self):
        pg = self.chat()
        for d in ("m-add", "m-proj", "m-rt", "m-keys", "m-k"):
            with self.subTest(d):
                self.open_from(pg, "#wsq", d)
                for _ in range(14):
                    pg.keyboard.press("Tab")
                    self.assertTrue(self.inside(pg, "#" + d), f"Tab left {d}")
                for _ in range(14):
                    pg.keyboard.press("Shift+Tab")
                    self.assertTrue(self.inside(pg, "#" + d), f"Shift+Tab left {d}")
                pg.keyboard.press("Escape")

    def test_tab_wraps_from_the_last_control_to_the_first(self):
        pg = self.chat()
        self.open_from(pg, "#wsq", "m-add")
        ids = pg.evaluate("""() => { const f = [...document.querySelectorAll('#m-add button,#m-add input')]
            .filter(x => x.getClientRects().length); return [f[0].outerHTML.slice(0, 60), f[f.length - 1].outerHTML.slice(0, 60)] }""")
        pg.evaluate("""() => { const f = [...document.querySelectorAll('#m-add button,#m-add input')]
            .filter(x => x.getClientRects().length); f[f.length - 1].focus() }""")
        pg.keyboard.press("Tab")
        first = pg.evaluate("document.activeElement.outerHTML.slice(0, 60)")
        self.assertEqual(first, ids[0])

    def test_a_dialog_without_controls_takes_the_keyboard_itself(self):
        pg = self.chat()
        pg.focus("#foldbtn")
        pg.keyboard.press("?")                              # the shortcuts sheet has nothing to press
        self.assertFalse(pg.evaluate("document.getElementById('m-keys').hidden"))
        self.assertTrue(self.inside(pg, "#m-keys"))
        pg.keyboard.press("Tab")
        self.assertTrue(self.inside(pg, "#m-keys"))
        pg.keyboard.press("Escape")
        self.assertEqual(self.active(pg), "foldbtn")

    def test_the_backdrop_and_the_close_button_also_restore_focus(self):
        pg = self.chat()
        self.open_from(pg, "#wsq", "m-add")
        pg.mouse.click(3, 3)                                # on the backdrop
        self.assertTrue(pg.evaluate("document.getElementById('m-add').hidden"))
        self.assertEqual(self.active(pg), "wsq")
        self.open_from(pg, "#wsq", "m-models")
        pg.click("#m-models .ibtn")
        self.assertEqual(self.active(pg), "wsq")

    def test_one_dialog_replacing_another_keeps_the_way_back(self):
        pg = self.chat()
        pg.focus("#wsq")
        pg.keyboard.press("Control+k")                      # the palette
        self.assertTrue(self.inside(pg, "#m-k"))
        pg.evaluate("openModal('m-keys')")                  # replaced by the shortcuts sheet
        self.assertTrue(pg.evaluate("document.getElementById('m-k').hidden"))
        self.assertTrue(self.inside(pg, "#m-keys"))
        pg.keyboard.press("Escape")
        self.assertEqual(self.active(pg), "wsq")            # not lost on the way
        self.assertEqual(pg.evaluate("document.querySelectorAll('[inert]').length"), 0)

    def test_focus_returns_to_a_rebuilt_control(self):
        pg = self.chat()
        self.open_from(pg, "#foldbtn", "m-keys")
        pg.evaluate("""() => { const b = document.getElementById('foldbtn'); const c = b.cloneNode(true);
            b.replaceWith(c) }""")                          # a refresh replaced the opener
        pg.keyboard.press("Escape")
        self.assertEqual(self.active(pg), "foldbtn")

    # ---------------------------------------------------------------- the page behind
    def test_the_page_behind_is_inert_and_its_shortcuts_do_nothing(self):
        pg = self.chat()
        self.open_from(pg, "#wsq", "m-keys")
        self.assertTrue(pg.evaluate("document.getElementById('side').closest('[inert]') !== null || "
                                    "document.getElementById('side').inert"))
        before = pg.evaluate("location.hash")
        chats = pg.evaluate("WS.id || ''")
        for combo in ("Alt+2", "Control+Shift+O", "Control+b", "Shift+Tab", "/", "?"):
            pg.keyboard.press(combo)
        self.assertEqual(pg.evaluate("location.hash"), before)
        self.assertEqual(pg.evaluate("WS.id || ''"), chats)
        self.assertFalse(pg.evaluate("document.getElementById('m-keys').hidden"))
        self.assertTrue(self.inside(pg, "#m-keys"))
        pg.keyboard.press("Escape")
        self.assertEqual(pg.evaluate("document.querySelectorAll('[inert]').length"), 0)
        pg.keyboard.press("Alt+2")                          # and works again once it is closed
        pg.wait_for_function("l => location.hash !== l", arg=before, timeout=3000)

    def test_a_click_on_the_page_behind_does_not_reach_it(self):
        pg = self.chat()
        self.open_from(pg, "#wsq", "m-add")
        pg.evaluate("document.getElementById('wsq').click()")    # a synthetic click still lands (it is script)
        self.assertTrue(pg.evaluate("document.getElementById('wsq').closest('[inert]') !== null"))
        pg.evaluate("document.getElementById('wsq').focus()")
        self.assertNotEqual(self.active(pg), "wsq")          # an inert control cannot take focus

    # ---------------------------------------------------------------- the settings panel and the phone sidebar
    def test_the_settings_panel_holds_the_keyboard(self):
        pg = self.chat()
        pg.focus("#wsq")
        pg.evaluate("toggleKeys()")
        self.assertFalse(pg.evaluate("document.getElementById('keyspanel').hidden"))
        self.assertTrue(self.inside(pg, "#keyspanel"))
        for _ in range(25):
            pg.keyboard.press("Tab")
            self.assertTrue(self.inside(pg, "#keyspanel"))
        pg.keyboard.press("Escape")
        self.assertTrue(pg.evaluate("document.getElementById('keyspanel').hidden"))
        self.assertEqual(self.active(pg), "wsq")
        self.assertEqual(pg.evaluate("document.querySelectorAll('[inert]').length"), 0)

    def test_a_dialog_over_the_settings_panel_returns_to_the_panel(self):
        pg = self.chat()
        pg.evaluate("toggleKeys()")
        pg.keyboard.press("Control+k")
        self.assertTrue(self.inside(pg, "#m-k"))
        pg.keyboard.press("Escape")
        self.assertFalse(pg.evaluate("document.getElementById('keyspanel').hidden"))
        self.assertTrue(self.inside(pg, "#keyspanel"))
        pg.keyboard.press("Escape")
        self.assertEqual(pg.evaluate("document.querySelectorAll('[inert]').length"), 0)

    def test_the_phone_sidebar_holds_the_keyboard(self):
        pg = self.chat(width=390, height=800)
        self.assertFalse(pg.evaluate("sideIsOpen()"))
        pg.evaluate("document.getElementById('wsq').focus()")
        pg.evaluate("setSide(true)")
        pg.wait_for_function("document.body.classList.contains('side-open')")
        pg.wait_for_function("document.getElementById('side').contains(document.activeElement)", timeout=3000)
        for _ in range(12):
            pg.keyboard.press("Tab")
            self.assertTrue(self.inside(pg, "#side"))
        pg.keyboard.press("Escape")
        self.assertFalse(pg.evaluate("sideIsOpen()"))
        self.assertEqual(pg.evaluate("document.querySelectorAll('[inert]').length"), 0)

    def test_resizing_to_a_wide_screen_does_not_strand_the_page(self):
        pg = self.chat(width=390, height=800)
        pg.evaluate("setSide(true)")
        pg.set_viewport_size({"width": 1440, "height": 900})
        pg.wait_for_function("document.querySelectorAll('[inert]').length === 0", timeout=3000)

    # ---------------------------------------------------------------- the desktop question card
    def test_the_desktop_card_shows_the_text_whole_and_has_no_always(self):
        pg = self.chat()
        html = pg.evaluate("""() => asksHTML({asks: [{aid: 'a1', question: 'Type this into that window?', desktop: true,
            site: 'this computer', said: 'Window: kitty\\n│ <img src=x onerror=alert(1)>\\n│ done'}]})""")
        pg.evaluate("h => { const d = document.createElement('div'); d.id = 'probe'; d.innerHTML = h;"
                    " document.body.append(d) }", html)
        self.assertEqual(pg.locator("#probe img").count(), 0)             # shown as text, not run
        self.assertIn("<img src=x onerror=alert(1)>", pg.inner_text("#probe .ask-pre"))
        self.assertIn("│ done", pg.inner_text("#probe .ask-pre"))
        labels = pg.locator("#probe button").all_inner_texts()
        self.assertEqual(sorted(l.strip() for l in labels), ["No", "Yes"])
        self.assertEqual(pg.evaluate("getComputedStyle(document.querySelector('#probe .ask-pre')).maxHeight"), "none")


if __name__ == "__main__":
    unittest.main()
