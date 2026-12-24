"""When AGX stops to ask in the browser: what the user asked for is their yes; paying never is."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import browser as B  # noqa: E402
import phone  # noqa: E402


def click(name):
    a = {"action": "click", "name": name, "element": f"the button “{name}”", "site": "mail.example"}
    return dict(a, weighty=B.weighty(a))


class Weighty(unittest.TestCase):
    def test_buttons(self):
        for name, kind in (("Send (Ctrl-Enter)", "send"), ("Place your order", "money"), ("Buy now", "money"), ("Delete forever", "delete"),
                           ("Authorize app", "access"), ("Search", ""), ("Compose", ""), ("Next page", ""), ("To recipients", "")):
            self.assertEqual(click(name)["weighty"], kind, name)

    def test_keys(self):
        self.assertEqual(B.weighty({"action": "press", "key": "Control+Enter"}), "send")
        self.assertEqual(B.weighty({"action": "type", "name": "Type a message", "submit": True}), "send")
        self.assertEqual(B.weighty({"action": "type", "name": "Search", "submit": True}), "")
        with mock.patch.object(B, "_LAST_BOX", "Message Body"):
            self.assertEqual(B.weighty({"action": "press", "key": "Enter"}), "send")


class Asks(unittest.TestCase):
    def ok(self, name, said, auto=True, answer="n"):
        self.asked = []
        return phone.browser_ok(click(name), said, set(), lambda q: self.asked.append(q) or answer, auto=auto)

    def test_what_was_asked_for_is_done_without_a_question(self):
        for said in ("Send a hi message to ada@example.com", "bro mail ada that i am late", "reply ok to him"):
            self.assertTrue(self.ok("Send", said), said)
            self.assertEqual(self.asked, [])
        self.assertTrue(self.ok("Compose", "check my inbox"))

    def test_what_nobody_asked_for_is_asked(self):
        self.assertFalse(self.ok("Send", "check my inbox"))
        self.assertIn("Send", self.asked[0])
        self.assertFalse(self.ok("Delete forever", "send hi to ada"))

    def test_paying_is_always_asked(self):
        self.assertFalse(self.ok("Buy now", "buy the red shoes"))
        self.assertTrue(self.ok("Buy now", "buy the red shoes", answer="y"))

    def test_without_auto_run_a_new_site_is_asked_about(self):
        self.assertFalse(self.ok("Compose", "send hi to ada", auto=False))
        self.assertEqual(len(self.asked), 1)

    def test_go_on_means_the_message_before(self):
        log = [{"role": "user", "content": "send hi to ada"}, {"role": "assistant", "content": "…"}, {"role": "user", "content": "yes go on"}]
        self.assertIn("send", B.last_words(log))
        self.assertNotIn("send", B.last_words(log[:1] + [{"role": "user", "content": "now check my inbox for new mail"}]))

    def test_the_question_shows_what_would_be_sent(self):
        q = phone.browser_question(dict(click("Send"), typed=["To: ada@example.com", "Message: hi"]))
        self.assertIn("ada@example.com", q)


class Extension(unittest.TestCase):
    def test_chrome_gives_the_folder_this_id(self):
        with mock.patch.object(B, "ROOT", "/home/nobody/agx"):
            self.assertTrue(all(len(i) == 32 and set(i) <= set("abcdefghijklmnop") for i in B.ext_ids()))

    def test_a_graded_page_in_the_users_chrome_is_only_read(self):
        with mock.patch.object(B, "ext_connected", return_value=True), mock.patch.object(B, "_EXT_URL", "https://docs.google.com/forms/d/1"), \
                mock.patch.object(B, "ext_act") as act:
            self.assertIn("graded", B.act("click", ref=1)["error"])
            act.assert_not_called()


if __name__ == "__main__":
    unittest.main()
