"""The name AGX greets you by: set under Settings, there at once in the greeting, and in the very next opening."""
import os
import re
import sys
import unittest
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from webharness import NO_BROWSER, DashboardCase


@unittest.skipIf(NO_BROWSER, "needs Playwright and Chromium")
class Name(DashboardCase):
    def says(self, pg):
        """What the opening's greeting ends up saying."""
        pg.add_init_script("""window.__hi = ''; setInterval(() => { const h = document.querySelector('#boothi'); if (h && h.textContent) window.__hi = h.textContent; }, 20);""")
        pg.goto(self.url + "?intro", wait_until="domcontentloaded")
        planned = pg.evaluate("BOOT.hi")
        pg.wait_for_selector("#boot", state="detached", timeout=20000)
        self.assertEqual(pg.evaluate("__hi"), planned)
        return planned

    def test_set_it_and_see_it_everywhere(self):
        pg = self.page()
        self.opened(pg)
        pg.evaluate("localStorage.setItem('agx.who', JSON.stringify('Old Name'))")      # what an earlier version remembered
        pg.evaluate("toggleKeys()")
        pg.wait_for_function("document.querySelector('#whoname').placeholder")
        account = pg.get_attribute("#whoname", "placeholder")
        for typed, shown in (("N4G1", "N4G1"), ("  Zoë   O'Brien <b> ", "Zoë O'Brien <b>")):
            if pg.locator("#keyspanel").is_hidden():
                pg.evaluate("toggleKeys()")
            pg.fill("#whoname", typed)
            pg.press("#whoname", "Enter")
            pg.wait_for_function("n => document.querySelector('#greeth').textContent.endsWith(', ' + n)", arg=shown)
            self.assertEqual(pg.input_value("#whoname"), shown)
            with urllib.request.urlopen(self.url) as r:
                self.assertEqual(len(re.findall(r'<meta name="agx-who" content="[^"<>]*">', r.read().decode())), 1)
            self.assertTrue(self.says(pg).endswith(", " + shown))
        fresh = self.page()                                 # a browser that has never seen AGX
        self.assertTrue(self.says(fresh).endswith(", Zoë O'Brien <b>"))
        pg.evaluate("toggleKeys()")
        pg.wait_for_function("document.querySelector('#whoname').value")
        pg.fill("#whoname", "")
        pg.click("#whoform button")
        pg.wait_for_function("n => document.querySelector('#greeth').textContent.endsWith(', ' + n)", arg=account)


if __name__ == "__main__":
    unittest.main()
