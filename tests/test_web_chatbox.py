"""The chat box in a real browser: one bright button that is Talk while the box is empty, Send once there is something to
send and Stop while AGX works; every button on one line in any window; the live voice bar as wide as the box; and a chat
that opens at its end and stays there."""
import json
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from webharness import NO_BROWSER, DashboardCase

LONG = "\n\n".join(f"Paragraph {i}: " + "some words that wrap over a few lines in this window, " * 6 for i in range(14))
SHOWN = "[...document.querySelectorAll('#clive, #composer .c-send')].filter(e => e.offsetWidth).map(e => e.id || (e.classList.contains('stop') ? 'stop' : 'send'))"
TYPE = "t => { const w = document.querySelector('#wsq'); w.value = t; w.dispatchEvent(new Event('input', {bubbles: true})); }"


@unittest.skipIf(NO_BROWSER, "needs Playwright and Chromium")
class ChatBox(DashboardCase):
    @classmethod
    def prepare(cls, state_dir):
        os.makedirs(os.path.join(state_dir, "chats"))
        log = []
        for i in range(8):
            log += [{"role": "user", "kind": "text", "content": f"question {i}"}, {"role": "assistant", "kind": "text", "content": LONG}]
        with open(os.path.join(state_dir, "chats", "20261222-long.json"), "w", encoding="utf-8") as f:
            json.dump({"id": "20261222-long", "title": "A long one", "source": "web", "at": int(time.time() * 1000), "log": log}, f)

    def go(self, width=1100, height=700):
        pg = self.page(width=width, height=height, still=True)
        self.opened(pg)
        pg.evaluate("document.querySelector('#cmic').hidden = document.querySelector('#clive').hidden = false")      # as on a computer with a microphone
        return pg

    def test_the_one_bright_button_is_talk_then_send_then_stop(self):
        pg = self.go()
        self.assertEqual(pg.evaluate(SHOWN), ["clive"])
        pg.evaluate(TYPE, "hello")
        self.assertEqual(pg.evaluate(SHOWN), ["send"])
        pg.evaluate(TYPE, "")
        self.assertEqual(pg.evaluate(SHOWN), ["clive"])
        pg.evaluate("WS.busy = true; WS.ctrl = new AbortController(); syncSend()")
        self.assertEqual(pg.evaluate(SHOWN), ["stop"])
        pg.evaluate("WS.busy = false; WS.ctrl = null; syncSend(); VOICE.live = true; _lvUI('LISTENING', 'AGX Voice', 'x')")
        self.assertEqual(pg.evaluate(SHOWN), ["send"], "while live voice is on, its own bar has its buttons")
        self.assertFalse(pg.locator("#cmic").is_visible(), "one microphone is enough")

    def test_without_a_microphone_send_is_always_there(self):
        pg = self.go()
        pg.evaluate("document.querySelector('#clive').hidden = true")
        self.assertEqual(pg.evaluate(SHOWN), ["send"])

    def test_every_button_is_on_one_line_and_inside_the_box_in_any_window(self):
        pg = self.go()
        for width, height in ((1516, 794), (753, 391), (390, 780), (372, 391), (360, 640)):
            pg.set_viewport_size({"width": width, "height": height})
            pg.wait_for_timeout(120)
            for state in ("setMode('chat'); setPerm('auto')", "setMode('image')", "setMode('chat'); setPerm('ask')", "VOICE.speak || DO.speak()", "VOICE.speak && DO.speak()"):
                pg.evaluate("s => { eval(s); }", state)
                r = pg.evaluate("""() => { const box = document.querySelector('#composer').getBoundingClientRect(), t = document.querySelector('#composer .c-tools');
                    const all = [...t.querySelectorAll('button')].filter(b => b.offsetWidth).map(b => b.getBoundingClientRect());
                    return {lines: new Set(all.map(b => Math.round(b.y + b.height / 2))).size, out: all.filter(b => b.left < box.left || b.right > box.right).length, over: t.scrollWidth - t.clientWidth,
                      cut: (m => m.scrollWidth - m.clientWidth)(document.querySelector('#cmodel'))}; }""")
                self.assertEqual((r["lines"], r["out"]), (1, 0), f"{width}x{height} {state} {r}")
                self.assertLessEqual(r["over"], 0, f"{width}x{height} {state} {r}")
                if "speak" not in state:
                    self.assertLessEqual(r["cut"], 0, f"the model's name is cut at {width}x{height} {state}")

    def test_the_voice_bar_is_as_wide_as_the_box_and_the_box_keeps_its_shape(self):
        pg = self.go()
        for width, height in ((1516, 794), (753, 391), (372, 391)):
            pg.set_viewport_size({"width": width, "height": height})
            pg.evaluate("VOICE.live = false; _lvUI('IDLE')")
            pg.wait_for_timeout(120)
            edges = "s => { const r = document.querySelector(s).getBoundingClientRect(); return [Math.round(r.left), Math.round(r.right), Math.round(r.height)]; }"
            before = pg.evaluate(edges, "#composer")
            pg.evaluate("VOICE.live = true; _lvUI('SPEAKING', 'AGX Voice', 'A sentence that is spoken right now.')")
            pg.wait_for_timeout(80)
            self.assertEqual(pg.evaluate(edges, "#composer"), before)
            self.assertEqual(pg.evaluate(edges, "#livevoice")[:2], before[:2], f"{width}x{height}")

    def test_how_full_it_is_shows_only_when_it_matters_and_always_on_the_button(self):
        pg = self.go()
        pg.evaluate(TYPE, "hello there")
        self.assertLessEqual(pg.evaluate("document.querySelector('#tokline').getBoundingClientRect().width"), 1)
        self.assertRegex(pg.get_attribute("#composer .c-send", "title"), r"^Send · about \d+ / 15k tokens$")
        pg.evaluate(TYPE, "word " * 8000)
        self.assertGreater(pg.evaluate("document.querySelector('#tokline').getBoundingClientRect().width"), 40)

    def test_reading_aloud_is_a_switch_in_the_model_menu_and_shows_in_the_box_while_on(self):
        pg = self.go()
        self.assertFalse(pg.locator("#cspeak").is_visible())
        pg.click("#cmode")
        pg.click("#speaksw")
        self.assertEqual(pg.get_attribute("#speaksw", "aria-checked"), "true")
        self.assertTrue(pg.locator("#cspeak").is_visible())
        pg.keyboard.press("Escape")
        pg.click("#cspeak")
        self.assertFalse(pg.locator("#cspeak").is_visible())
        self.assertEqual(pg.get_attribute("#speaksw", "aria-checked"), "false")

    def test_what_you_type_goes_into_the_page_s_box(self):
        """After Alt+1 or a click on a button, letters went nowhere."""
        pg = self.go()
        for keys, box in (("Alt+4", "#cmpq"), ("Alt+1", "#wsq")):
            pg.keyboard.press(keys)
            pg.wait_for_function("b => document.activeElement === document.querySelector(b)", arg=box)
            pg.keyboard.type("hello")
            self.assertEqual(pg.input_value(box), "hello")
        pg.focus("#composer .cperm, #cmode")
        pg.keyboard.type(" you")                      # a space presses the button that has the focus, the letters are for the box
        self.assertTrue(pg.input_value("#wsq").endswith("you"), pg.input_value("#wsq"))
        pg.keyboard.press("Alt+2")                    # a page without a box
        pg.wait_for_selector("#view-projects:not([hidden])")
        pg.keyboard.type("xyz")
        self.assertNotIn("xyz", pg.input_value("#wsq"))
        pg.keyboard.press("Control+k")
        pg.keyboard.type("im")
        self.assertEqual(pg.input_value("#kq"), "im", "a dialog keeps its own keys")

    def test_a_message_never_covers_the_box_and_no_light_crosses_the_page(self):
        pg = self.go()
        for width, height in ((1100, 700), (390, 780)):
            pg.set_viewport_size({"width": width, "height": height})
            pg.evaluate("toast('Plan mode · read-only exploration and planning · Shift+Tab')")
            pg.wait_for_timeout(300)
            r = pg.evaluate("[document.querySelector('#toast'), document.querySelector('#composer')].map(e => { const b = e.getBoundingClientRect(); return [b.top, b.bottom, b.width]; })")
            self.assertLess(r[0][1], r[1][0], (width, r))
            self.assertGreater(r[0][2], 250, "as wide as its words need")
        pg.evaluate("go('#/projects')")
        self.assertFalse(pg.evaluate("document.querySelector('.main').classList.contains('sheen')"))

    def test_a_long_chat_opens_at_its_end_and_follows_it(self):
        """Off-screen messages have a guessed height, so the end was thousands of pixels further down than it seemed."""
        pg = self.go()
        gap = "(() => { const s = document.querySelector('#chatscroll'); return Math.round(s.scrollHeight - s.scrollTop - s.clientHeight); })()"
        pg.evaluate("location.hash = '#/c/20261222-long'")
        pg.wait_for_selector("#wslog .wmsg")
        pg.wait_for_timeout(500)
        self.assertGreater(pg.evaluate("document.querySelector('#chatscroll').scrollHeight"), 4000)
        self.assertLessEqual(pg.evaluate(gap), 2)
        pg.evaluate("t => { WS.log.push({role: 'user', kind: 'text', content: 'more'}, {role: 'assistant', kind: 'text', content: t}); WS.stick = true; renderWsLog(); }", LONG)
        pg.wait_for_timeout(500)
        self.assertLessEqual(pg.evaluate(gap), 2)
        pg.evaluate("document.querySelector('#chatscroll').scrollTop = 300")
        pg.wait_for_timeout(400)
        self.assertLess(pg.evaluate("document.querySelector('#chatscroll').scrollTop"), 1200, "reading further up, it leaves you there")


if __name__ == "__main__":
    unittest.main()
