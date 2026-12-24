"""What the two phone gateways share (phone.py): plain words, which part of a reply is sent, and what happens when only the small
model on this computer is left. No model, no phone and no desktop is used."""
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import agent
import phone
import workspace
from agx_env.platforms import session


class PlainWords(unittest.TestCase):
    def setUp(self):
        self.waiting = []
        p = mock.patch.object(session, "planned", lambda: self.waiting)
        p.start()
        self.addCleanup(p.stop)

    def check(self, table):
        for text, want in table.items():
            q = phone.quick(text)
            self.assertEqual({k: v for k, v in q.items() if k != "say"} if q else None, want, text)

    def test_the_whole_message_is_one_action(self):
        lock, up = {"op": "lock"}, {"op": "volume", "step": 10}
        self.check({"lock": lock, "Lock my laptop please": lock, "bro lock the screen": lock, "hyprlock": lock, "run hyprlock": lock,
                    "can you lock it now?": lock, "shut down": {"op": "poweroff"}, "Turn off my laptop": {"op": "poweroff"},
                    "reboot": {"op": "reboot"}, "put it to sleep": {"op": "sleep"}, "vol 40": {"op": "volume", "value": 40},
                    "volume up": up, "brightness 60%": {"op": "brightness", "value": 60}, "mute": {"op": "mute", "value": 1},
                    "unmute it": {"op": "mute", "value": 0}, "pause the music": {"op": "pause"}, "play": {"op": "resume"},
                    "next song": {"op": "next"}, "status": {"op": "card"}, "battery": {"op": "read", "what": "battery"},
                    "whats my ip": {"op": "ip"}})

    def test_a_sentence_about_it_is_for_the_assistant(self):
        self.check(dict.fromkeys(("lock it after the download finishes", "turn off the wifi", "next week", "how do i lock a file in linux",
                                  "remind me to restart the router", "play despacito", "is hyprlock running", "dont lock it yet",
                                  "unlock my laptop", "status of my project", "", "🙂")))

    def test_in_a_while(self):
        self.check({"shutdown in 10 mins": {"op": "poweroff", "after": 10}, "turn off my laptop in half an hour": {"op": "poweroff", "after": 30},
                    "in 5 minutes lock my laptop": {"op": "lock", "after": 5}, "restart after 2 hours pls": {"op": "reboot", "after": 120},
                    "sleep in 20m": {"op": "sleep", "after": 20}, "shut down in an hour": {"op": "poweroff", "after": 60},
                    "mute in 10 min": None, "remind me in 10 min to lock": None, "shutdown in 10 min and play music": None,
                    "restart in 2 days": None, "shutdown in 3000 min": None, "i will be there in 10 min": None})

    def test_changing_your_mind(self):
        self.check({"cancel the shutdown": {"op": "cancel"}, "dont shut down": {"op": "cancel"}, "stop the restart": {"op": "cancel"},
                    "cancel": None, "cancel my subscription": None})
        self.waiting = ["Shutting down at 23:40"]              # only then is a bare "cancel" about that
        self.check({"cancel": {"op": "cancel"}, "Cancel it!": {"op": "cancel"}})

    def test_the_same_as_a_command(self):
        for cmd, want in (("hyprlock", ("lock", None)), ("loginctl lock-session", ("lock", None)), ("shutdown now", ("poweroff", None)),
                          ("sudo shutdown -h +10", ("poweroff", 10)), ("shutdown -r 3", ("reboot", 3)), ("shutdown -c", ("cancel", None)),
                          ("systemctl suspend", ("sleep", None)), ("loginctl unlock-session", None), ("pkill hyprlock", None),
                          ("sleep 10", None), ("echo shutdown", None), ("uptime", None), ("", None)):
            q = phone.plain_power(cmd)
            self.assertEqual((q["op"], q.get("after")) if q else None, want, cmd)

    def test_opening_things(self):
        apps = {"youtube": "xdg-open https://www.youtube.com", "chrome": "google-chrome-stable"}
        with mock.patch.object(agent, "app_command", lambda said, listed=False: apps.get(said, "")):
            self.check({"Open youtube": {"op": "launch", "to": "youtube"}, "open chrome bro": {"op": "launch", "to": "chrome"},
                        "Go to the first workspace": {"op": "workspace", "to": "1"}, "workspace 3": {"op": "workspace", "to": "3"},
                        "open the door": None, "open youtube and play lofi": None, "start the project": None})
            with mock.patch.object(agent, "run_tool", return_value={"ok": True}) as run:
                self.assertEqual(phone.act(phone.quick("open youtube"), "test"), "👍 Opened youtube.")
                self.assertEqual(run.call_args.args[1], {"action": "launch", "text": "youtube"})
            with mock.patch.object(agent, "run_tool", return_value={"ok": False, "error": "the screen is locked"}):
                self.assertIn("the screen is locked", phone.act(phone.quick("open youtube"), "test"))

    def test_only_what_they_named_opens_without_a_question(self):
        ask = lambda text, said: phone.said_to_open({"action": "launch x", "text": text}, said)
        with mock.patch.object(agent, "app_command", lambda said, listed=False: "" if "reboot" in said else "x"):
            self.assertTrue(ask("google-chrome-stable", "open chrome and find me shoes"))
            self.assertFalse(ask("steam", "open chrome"))
            self.assertFalse(ask("reboot", "reboot it"), "a command is no app")
            self.assertFalse(ask("chrome; rm -rf x", "open chrome"))

    def test_what_is_started(self):
        with mock.patch.object(agent.shutil, "which", lambda name, path=None: name if name in ("kitty", "reboot") else None), \
                mock.patch.object(agent.os.path, "isdir", return_value=False):
            for said, want in (("youtube", "xdg-open https://www.youtube.com"), ("example.com", "xdg-open https://example.com"), ("terminal", "kitty"),
                               ("https://a.example/$(id)", "xdg-open 'https://a.example/$(id)'"), ("nosuchapp", ""), ("reboot", "reboot")):
                self.assertEqual(agent.app_command(said), want)
            self.assertEqual(agent.app_command("reboot", listed=True), "")

    def test_doing_it_says_what_happened(self):
        def act(text, **result):
            with mock.patch.object(workspace, "computer_do", return_value=dict({"ok": True, "msg": ""}, **result)) as do:
                return phone.act(phone.quick(text), "test"), do.call_args.args[0]
        self.assertEqual(act("lock", msg="Locked"), ("🔒 Locked.", {"op": "lock", "_actor": "test"}))
        self.assertEqual(act("lock", msg="Already locked")[0], "🔒 Already locked.")
        self.assertEqual(act("lock in 5 min", msg="Locking at 21:05"),
                         ("🔒 Locking at 21:05. Say *cancel* to stop it.", {"op": "lock", "after": 5, "_actor": "test"}))
        self.assertEqual(act("pause", ok=False, msg="No players found")[0], "Nothing is playing.")
        self.assertEqual(act("vol 40", ok=False, msg="exit 1")[0], "⚠️ That didn't work: exit 1")


class TheAnswer(unittest.TestCase):
    def test_the_last_piece_counts(self):
        self.assertEqual(phone.answer(["Let me check.", "", "It is 74%."]), "It is 74%.")
        long = "Here is the whole plan. " * 20
        self.assertEqual(phone.answer([long, "Done."]), long.strip() + "\n\nDone.")
        self.assertEqual(phone.answer(["```\ncode\n```", "Run it with node."]), "```\ncode\n```\n\nRun it with node.")
        self.assertEqual(phone.answer([""]), "")

    def test_only_commands_are_listed(self):
        ran = [{"name": "run_command", "args": {"command": c}, "result": r, "summary": "s"} for c, r in
               (("uptime", {"exit": 0}), ("ls /nope", {"exit": 2}), ("rm x", {"error": "the user did not approve this"}))]
        self.assertEqual(phone.did(ran + [{"name": "web_search", "args": {}, "result": {}, "summary": "searched"}]),
                         "\n\n_ran `uptime` · ran `ls /nope` (exit 2)_")
        self.assertEqual(phone.did([]), "")

    def test_a_chat_ends_when_it_has_been_quiet(self):
        now = time.time() * 1000
        self.assertTrue(phone.fresh({"at": now - 3600e3}))
        self.assertFalse(phone.fresh({"at": now - 8 * 3600e3}))
        self.assertFalse(phone.fresh(None))

    def test_the_instructions_fit_what_it_can_do(self):
        with mock.patch.object(agent, "memory", return_value=["likes tea"]):
            full = phone.brief("WhatsApp", ("computer", "run_command", "web_search", "browser", "draw", "search_chats"), "send */commands on*")
            bare = phone.brief("Telegram", ("web_search",), "`agx telegram commands on`")
        for part in ("on WhatsApp", "likes tea", agent.BROWSER_RULES):
            self.assertIn(part, full)
        self.assertNotIn("It is ", full)                        # the clock stands beside the newest message
        self.assertIn("It is ", phone.brief("WhatsApp", (), ""))         # but a photo goes straight to a model
        self.assertNotIn("switched off", full)
        self.assertIn("switched off. If they want that, tell them how to switch it on: `agx telegram commands on`.", bare)
        self.assertNotIn("computer:", bare)
        self.assertLess(len(full), 5000)


class HowTheLaptopIs(unittest.TestCase):
    def test_told_with_every_message(self):
        def told(locked, later, tools=("computer",)):
            with mock.patch.object(session, "screen_locked", return_value=locked), mock.patch.object(session, "planned", return_value=later):
                return " ".join(phone.now(tools))
        self.assertEqual(told(False, []), "Nothing is set for later on the laptop: no shutdown, restart, sleep or lock.")
        for part in ("screen is locked right now", "Shutting down at 23:40 (the computer tool's cancel takes it back)"):
            self.assertIn(part, told(True, ["Shutting down at 23:40"]))
        self.assertEqual(told(True, ["x"], tools=("web_search",)), "")


class SaidButNotDone(unittest.TestCase):
    """Models now and then say "Laptop locked." or "Got it, cancelled." without doing anything. On a phone you would believe it."""

    def run_it(self, *rounds, text="can u lock it when im gone"):
        rounds, self.asked = list(rounds), []

        def run(msgs, **kw):
            self.asked.append((msgs, kw))
            yield from rounds.pop(0)
        with mock.patch.object(agent, "run", run):
            return list(phone.run([{"role": "user", "content": text}], tools=["computer"]))

    DONE = ("done", "")

    def test_a_claim_without_a_tool_is_sent_back_once(self):
        for claim in ("Laptop locked.", "Got it, cancelled.", "Done ✅", "I've turned the wifi off."):
            out = self.run_it([("delta", claim), self.DONE],
                              [("tool", {"name": "computer"}), ("tool_done", {}), ("delta", "Locked."), self.DONE])
            self.assertEqual([k for k, _ in out], ["delta", "again", "tool", "tool_done", "delta", "done"], claim)
            self.assertIn("no tool ran", self.asked[1][0][-1]["content"])

    def test_and_if_it_insists_you_are_told(self):
        claim = [("delta", "I have turned off the wifi."), self.DONE]
        out = self.run_it(claim, claim)
        self.assertEqual(out[-2][0], "note")
        self.assertIn("nothing on the laptop was changed", out[-2][1])

    def test_other_answers_pass(self):
        long = "A mutex is locked by one thread at a time, and the others wait until it is unlocked. " * 4
        for words in ("Hey! What's up?", "I can't unlock it: that takes your password.", "32 °C and sunny.", long):
            self.assertEqual(self.run_it([("delta", words), self.DONE]), [("delta", words), self.DONE], words)
        for text in ("is it still going to shut down?", "Did you lock it?", "what's playing"):       # an answer, not a claim
            out = self.run_it([("delta", "Yes, it is set for 23:30."), self.DONE], text=text)
            self.assertEqual(len(out), 2, text)

    def test_a_phone_waits_for_a_busy_model(self):
        self.run_it([self.DONE])
        self.assertEqual({k: self.asked[0][1][k] for k in ("plain", "wait")}, {"plain": True, "wait": phone.WAIT})
        naps, tries = [], []

        def models(quick=False):
            tries.append(1)
            return [("groq", "big")] if len(tries) > 2 else []

        def answer(cands, *a, **k):
            yield "who", cands[0]
            yield "delta", "Hi"
        with mock.patch.object(agent, "tool_models", models), mock.patch.object(agent, "next_free", return_value=30), \
                mock.patch.object(agent.time, "sleep", naps.append), mock.patch.object(agent, "_quickest", answer), \
                mock.patch.object(agent, "local_tool_models", side_effect=AssertionError("the small one is not asked yet")):
            out = list(agent.run([{"role": "user", "content": "hi"}], tools=[], quick=True, wait=45))
        self.assertEqual(naps, [31])
        self.assertIn(("delta", "Hi"), out)


if __name__ == "__main__":
    unittest.main()
