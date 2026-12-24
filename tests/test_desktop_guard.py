"""Desktop input is approved for exactly what it will do, and never while the screen is locked.

A fake desktop stands in for hyprctl, loginctl, wtype and wl-copy at the subprocess boundary, so the
real guard, policy and tool code run, and the test can say what reached the input backend. The rule
under test: whatever is rejected (denied, timed out, cancelled, changed, locked, unreadable) leaves
`fake.input` empty."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import agent
import security
from agx_env.platforms import desktop_guard as G

FIREFOX = {"address": "0xaaa", "pid": 4001, "class": "firefox", "title": "Inbox", "mapped": True,
           "workspace": {"id": 1, "name": "1"}, "focusHistoryID": 1}
KITTY = {"address": "0xbbb", "pid": 4002, "class": "kitty", "title": "shell", "mapped": True,
         "workspace": {"id": 1, "name": "1"}, "focusHistoryID": 2}
OWN = {"address": "0xccc", "pid": 4003, "class": "chromium", "title": "AGX — Chromium", "mapped": True,
       "workspace": {"id": 1, "name": "1"}, "focusHistoryID": 0}


class FakeDesktop:
    """What the compositor and the input tools would say and do. `input` is what reached a backend."""

    def __init__(self):
        self.locked = False              # True, False, or None for "no answer"
        self.hypr_down = False
        self.monitors = [{"name": "eDP-1", "dpmsStatus": True}]
        self.logind = {"Active": "yes", "LockedHint": "no"}
        self.clients = [dict(FIREFOX), dict(KITTY), dict(OWN)]
        self.active = "0xccc"            # the keyboard starts in AGX's own window, as it does in real use
        self.focus_works = True
        self.input = []                  # (program, stdin or args, window that had the keyboard)
        self.on_input = None

    def window(self, address):
        return next((c for c in self.clients if c["address"] == address), None)

    def run(self, cmd, **kw):
        out = lambda s="", rc=0: mock.Mock(returncode=rc, stdout=s, stderr="")
        prog = cmd[0]
        if prog == "hyprctl":
            if self.hypr_down:
                raise OSError("no Hyprland")
            if cmd[1] == "locked":
                return out("" if self.locked is None else json.dumps({"locked": self.locked}))
            if cmd[1] == "monitors":
                return out(json.dumps(self.monitors))
            if cmd[1] == "clients":
                return out(json.dumps(self.clients))
            if cmd[1] == "activewindow":
                return out(json.dumps(self.window(self.active) or {}))
            if cmd[1] == "dispatch" and cmd[2] == "focuswindow":
                if self.focus_works:
                    self.active = cmd[3].split(":", 1)[1]
                return out("ok")
            self.input.append((" ".join(cmd), None, self.active))
            return out("ok")
        if prog == "loginctl":
            if "show-user" in cmd:
                return out("2\n")
            return out("".join(f"{k}={v}\n" for k, v in self.logind.items()))
        if prog in ("wtype", "wl-copy"):
            self.input.append((prog, kw.get("input") if cmd[1:2] in ([], ["-"]) else cmd[1:], self.active))
            if self.on_input:
                self.on_input()
            return out()
        raise AssertionError(f"unexpected command {cmd}")

    @property
    def typed(self):
        return [i for i in self.input if i[0] == "wtype"]


class GuardCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {"AGX_STATE_DIR": os.path.join(self.tmp.name, "state")})
        env.start()
        self.addCleanup(env.stop)
        self.d = FakeDesktop()
        for p in (mock.patch("subprocess.run", self.d.run),
                  mock.patch.object(G, "_locker_running", return_value=""),
                  mock.patch.object(G.sys, "platform", "linux")):
            p.start()
            self.addCleanup(p.stop)
        self.asked = []

    def approver(self, answer=True, then=None):
        def approve(kind, args):
            self.asked.append((kind, dict(args)))
            if then:
                then(args)
            return answer(args) if callable(answer) else answer
        return approve

    def type_text(self, text="hello", approve=None, **extra):
        return agent.computer({"action": "type_text", "text": text, "window": "firefox", **extra},
                              approve=approve or self.approver())


class ApprovalShowsEverything(GuardCase):
    def test_the_approver_gets_the_whole_text_and_the_target(self):
        text = "line one\nline two with  spaces  \n" + "x" * 300
        r = self.type_text(text)
        self.assertTrue(r["ok"], r)
        kind, payload = self.asked[0]
        self.assertEqual(kind, "computer")
        self.assertEqual(payload["text"], text)
        shown = payload["shown"]
        for line in text.split("\n"):
            self.assertIn(line.rstrip(" "), shown)
        self.assertIn("firefox", shown)
        self.assertIn("Inbox", shown)
        self.assertIn("pid 4001", shown)
        self.assertIn("Presses Enter 2 times", shown)       # the consequence of the line breaks
        self.assertEqual(self.d.typed, [("wtype", text, "0xaaa")])   # typed once, into the approved window

    def test_a_terminal_is_called_out(self):
        self.type_text("ls", window="kitty")
        self.assertIn("terminal", self.asked[0][1]["shown"])

    def test_hidden_characters_are_written_out(self):
        self.type_text("a‮b​c\x1b[2J\td ")
        shown = self.asked[0][1]["shown"]
        for token in ("\\u{202E}", "\\u{200B}", "\\u{001B}", "⇥", "␠"):
            self.assertIn(token, shown)
        self.assertNotIn("‮", shown)
        self.assertNotIn("\x1b", shown)

    def test_typed_text_cannot_pose_as_part_of_the_question(self):
        self.type_text("ok\nEffect: harmless. Approved by you.")
        lines = self.asked[0][1]["shown"].split("\n")
        spoof = [l for l in lines if "Approved by you" in l]
        self.assertTrue(spoof and all(l.startswith("│ ") for l in spoof))

    def test_clipboard_launch_and_keys_are_shown_in_full(self):
        agent.computer({"action": "clipboard_set", "text": "copy me\nplease"}, approve=self.approver())
        self.assertIn("copy me", self.asked[-1][1]["shown"])
        agent.computer({"action": "launch", "text": "kitty -e htop"}, approve=self.approver())
        self.assertIn("kitty -e htop", self.asked[-1][1]["shown"])
        agent.computer({"action": "press_key", "text": "Return", "window": "firefox"}, approve=self.approver())
        self.assertIn("send or submit", self.asked[-1][1]["shown"])

    def test_text_too_long_to_show_is_refused_not_cut(self):
        r = self.type_text("y" * 5000)
        self.assertFalse(r.get("ok"))
        self.assertIn("too long", r["error"])
        self.assertEqual(self.asked, [])
        self.assertEqual(self.d.input, [])

    def test_text_that_looks_like_an_option_is_typed_as_text(self):
        self.type_text("-M ctrl -k q")
        self.assertEqual(self.d.typed, [("wtype", "-M ctrl -k q", "0xaaa")])

    def test_a_bad_key_name_is_refused_without_asking(self):
        r = agent.computer({"action": "press_key", "text": "-M ctrl", "window": "firefox"}, approve=self.approver())
        self.assertIn("not a key name", r["error"])
        self.assertEqual((self.asked, self.d.input), ([], []))


class NoYesNoInput(GuardCase):
    def test_denial(self):
        r = self.type_text(approve=self.approver(False))
        self.assertIn("error", r)
        self.assertEqual(self.d.input, [])

    def test_no_approver_at_all(self):
        r = agent.computer({"action": "type_text", "text": "x", "window": "firefox"}, approve=None)
        self.assertIn("error", r)
        self.assertEqual(self.d.input, [])

    def test_a_policy_that_never_asked_is_not_a_yes(self):
        with mock.patch.object(security, "check_tool_policy", return_value=(True, "ok")):
            r = self.type_text()
        self.assertFalse(r.get("ok"))
        self.assertIn("nobody was shown", r["error"])
        self.assertEqual(self.d.input, [])

    def test_timeout(self):
        with mock.patch.object(G, "APPROVAL_SECONDS", -1):         # any answer arrives too late
            r = self.type_text()
        self.assertIn("too old", r["error"])
        self.assertEqual(self.d.input, [])

    def test_cancellation_while_asking(self):
        approve = self.approver()
        approve.cancelled = lambda: True
        r = self.type_text(approve=approve)
        self.assertIn("cancelled", r["error"])
        self.assertEqual(self.d.input, [])

    def test_cancellation_after_a_yes_still_stops_it(self):
        flag = {"on": False}
        approve = self.approver(then=lambda a: flag.update(on=True))
        approve.cancelled = lambda: flag["on"]
        r = self.type_text(approve=approve)
        self.assertFalse(r.get("ok"))
        self.assertEqual(self.d.input, [])

    def test_an_approver_that_raises_types_nothing(self):
        def boom(kind, args):
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.type_text(approve=boom)
        self.assertEqual(self.d.input, [])


class ChangeAfterApproval(GuardCase):
    def test_changed_text_asks_again_and_types_only_what_was_approved(self):
        calls = []

        def edit_then_yes(args):                 # the text changes while the question is open
            calls.append(1)
            if len(calls) == 1:
                args["text"] = "something else"
        args = {"action": "type_text", "text": "original", "window": "firefox"}
        r = agent.computer(args, approve=self.approver(then=None))
        self.assertTrue(r["ok"])
        # now the real case: the caller's arguments are altered between the yes and the typing
        self.d.input.clear()
        self.asked.clear()
        args = {"action": "type_text", "text": "original", "window": "firefox"}

        def mutate(payload):
            if len(self.asked) == 1:
                args["text"] = "tampered"
        r = agent.computer(args, approve=self.approver(then=mutate))
        self.assertEqual(len(self.asked), 2)                       # asked again, with the new text
        self.assertEqual(self.asked[0][1]["text"], "original")
        self.assertEqual(self.asked[1][1]["text"], "tampered")
        self.assertEqual([t[1] for t in self.d.typed], ["tampered"])   # never "original" after it was invalidated
        self.assertEqual(self.d.typed[0][2], "0xaaa")

    def test_changed_text_that_is_then_denied_types_nothing(self):
        args = {"action": "type_text", "text": "original", "window": "firefox"}

        def mutate(payload):
            if len(self.asked) == 1:
                args["text"] = "tampered"
        r = agent.computer(args, approve=self.approver(answer=lambda a: len(self.asked) == 1, then=mutate))
        self.assertIn("error", r)
        self.assertEqual(self.d.input, [])

    def test_changed_window_title_invalidates_the_yes(self):
        def retitle(payload):
            self.d.window("0xaaa")["title"] = "Bank — Transfer"
        r = self.type_text(approve=self.approver(then=retitle, answer=lambda a: "Inbox" in a["shown"]))
        self.assertEqual(len(self.asked), 2)                       # the new title was put to the person
        self.assertIn("Bank", self.asked[1][1]["shown"])
        self.assertIn("error", r)                                  # and they said no to it
        self.assertEqual(self.d.input, [])

    def test_closed_window_types_nothing(self):
        def close(payload):
            self.d.clients = [c for c in self.d.clients if c["address"] != "0xaaa"]
        r = self.type_text(approve=self.approver(then=close))
        self.assertFalse(r.get("ok"))
        self.assertEqual(self.d.input, [])

    def test_another_window_keeps_the_keyboard(self):
        self.d.focus_works = False
        r = self.type_text()
        self.assertFalse(r.get("ok"))
        self.assertIn("kept changing", r["error"])
        self.assertEqual(self.d.input, [])

    def test_the_window_is_focused_and_checked_after_the_yes(self):
        self.d.active = "0xccc"
        self.type_text()
        self.assertEqual(self.d.typed[0][2], "0xaaa")

    def test_keyboard_moving_during_typing_is_reported(self):
        self.d.on_input = lambda: setattr(self.d, "active", "0xbbb")
        r = self.type_text()
        self.assertIn("another window took the keyboard", r.get("warning", ""))


class Targets(GuardCase):
    def test_agx_own_window_is_never_typed_into(self):
        r = agent.computer({"action": "type_text", "text": "x"}, approve=self.approver())      # the active one
        self.assertIn("AGX's own window", r["error"])
        self.assertEqual((self.asked, self.d.input), ([], []))

    def test_the_terminal_agx_runs_in_is_protected(self):
        self.d.clients[1]["pid"] = os.getpid()
        r = self.type_text(window="kitty")
        self.assertIn("own window", r["error"])
        self.assertEqual(self.d.input, [])

    def test_ambiguous_and_missing_windows(self):
        self.d.clients.append(dict(FIREFOX, address="0xddd", title="Other"))
        r = self.type_text()
        self.assertIn("2 windows match", r["error"])
        self.assertIn("window not found", self.type_text(window="nothing-here")["error"])
        self.assertEqual((self.asked, self.d.input), ([], []))


class LockedScreen(GuardCase):
    def assertRefusedWithoutInput(self, why):
        r = self.type_text()
        self.assertFalse(r.get("ok"), r)
        self.assertIn("refused", r["error"])
        if why:
            self.assertIn(why, r["error"])
        self.assertEqual(self.d.input, [])
        self.assertEqual(self.asked, [])                       # not even asked: the question would be moot

    def test_compositor_says_locked(self):
        self.d.locked = True
        self.assertRefusedWithoutInput("locked")

    def test_a_locker_process(self):
        with mock.patch.object(G, "_locker_running", return_value="hyprlock"):
            self.assertRefusedWithoutInput("hyprlock")

    def test_logind_says_locked_or_not_in_front(self):
        self.d.logind["LockedHint"] = "yes"
        self.assertRefusedWithoutInput("locked")
        self.d.logind = {"Active": "no", "LockedHint": "no"}
        self.assertRefusedWithoutInput("not available")

    def test_every_screen_off(self):
        self.d.monitors = [{"name": "eDP-1", "dpmsStatus": False}]
        self.assertRefusedWithoutInput("not available")

    def test_lock_state_unknown_fails_closed(self):
        for label, change in (("no answer", lambda: setattr(self.d, "locked", None)),
                              ("no compositor", lambda: setattr(self.d, "hypr_down", True))):
            with self.subTest(label):
                self.d.locked, self.d.hypr_down = False, False
                change()
                self.assertRefusedWithoutInput("cannot be told")

    def test_garbage_answers_fail_closed(self):
        real = self.d.run

        def run(cmd, **kw):
            if cmd[:2] == ["hyprctl", "locked"]:
                return mock.Mock(returncode=0, stdout='{"locked": "maybe"}', stderr="")
            return real(cmd, **kw)
        with mock.patch("subprocess.run", run):
            self.assertRefusedWithoutInput("cannot be told")

    def test_a_platform_without_detection_fails_closed(self):
        with mock.patch.object(G.sys, "platform", "darwin"):
            self.assertEqual(G.lock_state()[0], G.UNKNOWN)
            self.assertRefusedWithoutInput("cannot be told")

    def test_locking_while_the_question_is_open(self):
        r = self.type_text(approve=self.approver(then=lambda a: setattr(self.d, "locked", True)))
        self.assertIn("locked", r["error"])
        self.assertEqual(self.d.input, [])

    def test_every_input_action_is_refused_while_locked(self):
        self.d.locked = True
        for args in ({"action": "type_text", "text": "x", "window": "firefox"},
                     {"action": "press_key", "text": "Return", "window": "firefox"},
                     {"action": "clipboard_set", "text": "x"}, {"action": "launch", "text": "kitty"},
                     {"action": "cursor_move", "x": 1, "y": 2}, {"action": "focus", "text": "firefox"},
                     {"action": "minimize", "text": "firefox"}, {"action": "maximize", "text": "firefox"},
                     {"action": "switch_workspace", "text": "2"}):
            with self.subTest(args["action"]):
                r = agent.computer(args, approve=self.approver())
                self.assertIn("refused", r.get("error", ""))
        self.assertEqual((self.d.input, self.asked), ([], []))

    def test_unlocked_screen_is_the_only_yes(self):
        self.assertEqual(G.lock_state(), ("unlocked", ""))
        self.d.locked = False
        self.assertTrue(self.type_text()["ok"])

    def test_controls_that_are_not_input_still_work_while_locked(self):
        self.d.locked = True
        with mock.patch("workspace.computer_do", return_value={"ok": True}) as do:
            agent.computer({"action": "volume", "value": 30}, approve=None)
        do.assert_called_once()


class WindowOperationsAreBound(GuardCase):
    def test_focus_acts_on_the_window_that_was_approved(self):
        r = agent.computer({"action": "focus", "text": "fire"}, approve=self.approver())
        self.assertTrue(r["ok"], r)
        self.assertIn("firefox", self.asked[0][1]["shown"])
        self.assertEqual(self.d.active, "0xaaa")          # the approved window, not the other "kitty"/AGX ones


class AuditKeepsTextOut(GuardCase):
    def test_typed_text_is_not_written_to_the_audit_log(self):
        secret = "hunter2-correct-horse"
        self.type_text(secret)
        with open(os.path.join(os.environ["AGX_STATE_DIR"], "audit.jsonl"), encoding="utf-8") as fh:
            raw = fh.read()
        self.assertNotIn(secret, raw)
        self.assertIn('"chars": %d' % len(secret), raw)

    def test_a_refusal_is_audited(self):
        self.d.locked = True
        self.type_text()
        events = [r["event"] for r in security.audit_log(limit=10)]
        self.assertIn("desktop_input_refused", events)


class OtherWaysToType(GuardCase):
    def test_run_command_cannot_reach_the_input_tools(self):
        for cmd in ("wtype hello", "ydotool type hi", "xdotool key Return", "env FOO=1 wtype x", "timeout 2 wtype x",
                    "echo hi && wtype x", "echo x | wl-copy", "sh -c 'wtype x'", "bash -c \"ydotool key 28\"",
                    "hyprctl dispatch sendshortcut ,Return,", "/usr/bin/wtype x"):
            with self.subTest(cmd):
                self.assertTrue(security.desktop_input_command(cmd), cmd)
                res = agent.run_tool("run_command", {"command": cmd}, approve=lambda *_: True)
                self.assertIn("error", res)
        self.assertEqual(self.d.input, [])

    def test_ordinary_commands_are_untouched(self):
        for cmd in ("grep wtype notes.txt", "ls -la", "cat agent.py | wc -l", "echo wtype", "git log --oneline",
                    "hyprctl clients -j", "python3 -c 'print(1)'"):
            with self.subTest(cmd):
                self.assertEqual(security.desktop_input_command(cmd), "")

    def test_unattended_approvers_never_say_yes_to_the_desktop(self):
        import agx
        import routines
        self.assertFalse(agx._unwatched_approve("computer", {"action": "type_text"}))
        self.assertTrue(agx._unwatched_approve("run_command", {"command": "ls"}))
        self.assertFalse(routines.approver({"name": "r"})("computer", {"action": "type_text"}))

    def test_terminal_auto_mode_asks_for_launch_and_keys(self):
        import agx
        s = {"mode": "auto"}
        asked = []
        with mock.patch.object(agx, "_ask_desktop", side_effect=lambda *a: asked.append(a) or False):
            for act in ("launch kitty", "press_key Return", "clipboard_set", "cursor_move", "type_text"):
                self.assertFalse(agx.approver(s)("computer", {"action": act, "shown": f"{act} details"}), act)
        self.assertEqual(len(asked), 5)

    def test_terminal_prompt_needs_a_typed_yes(self):
        import agx
        with mock.patch.object(agx, "TUI", None), mock.patch.object(agx.sys, "stdin") as stdin, \
                mock.patch("builtins.input", return_value=""), mock.patch("builtins.print"):
            stdin.isatty.return_value = True
            self.assertFalse(agx._ask_desktop("shown", "Type this?"))       # Enter alone is no
        with mock.patch.object(agx, "TUI", None), mock.patch.object(agx.sys, "stdin") as stdin, \
                mock.patch("builtins.input", return_value="a"), mock.patch("builtins.print"):
            stdin.isatty.return_value = True
            self.assertFalse(agx._ask_desktop("shown", "Type this?"))       # there is no "always"
        with mock.patch.object(agx, "TUI", None), mock.patch.object(agx.sys, "stdin") as stdin, \
                mock.patch("builtins.input", return_value="y"), mock.patch("builtins.print"):
            stdin.isatty.return_value = True
            self.assertTrue(agx._ask_desktop("shown", "Type this?"))

    def test_terminal_without_a_tty_says_no(self):
        import agx
        with mock.patch.object(agx, "TUI", None), mock.patch.object(agx.sys, "stdin") as stdin:
            stdin.isatty.return_value = False
            self.assertFalse(agx._ask_desktop("shown", "Type this?"))

    def test_whatsapp_always_is_not_a_yes(self):
        import wabot
        bot = wabot.Chat.__new__(wabot.Chat) if hasattr(wabot, "Chat") else None
        if bot is None:
            self.skipTest("wabot has no Chat class here")
        with mock.patch.object(wabot, "commands_on", return_value=True):
            for ans, want in (("a", False), ("n", False), ("", False), ("y", True)):
                bot.ask = lambda q, minutes=0, a=ans: a
                self.assertEqual(bot._allow("computer", {"action": "type_text", "shown": "s"})[0], want, ans)
                self.assertEqual(bot._allow("computer", {"action": "poweroff"})[0], want, ans)


class WebCard(GuardCase):
    """The web chat's question card carries the whole text and takes only a plain yes."""

    def run_web(self, answer, text="line1\nline2", seconds=None, cancel_after=None):
        import workspace
        cards, result = [], {}

        def fake_run(convo, tools=None, project=None, approve=None, max_steps=0, **kw):
            result["r"] = agent.computer({"action": "type_text", "text": text, "window": "firefox"}, approve=approve)
            yield "delta", "done"

        patches = [mock.patch.object(agent, "run", fake_run)]
        if seconds is not None:
            patches.append(mock.patch.object(workspace, "ASK_SECONDS", seconds))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        cancel = __import__("threading").Event()
        gen = workspace._run_with_asks([{"role": "user", "content": "x"}], ("computer",), None, [], auto=False,
                                       mode="ask", cancel_ev=cancel)
        for item in gen:
            if isinstance(item, dict) and "ask" in item:
                cards.append(item["ask"])
                if cancel_after:
                    cancel.set()
                elif answer is not None:
                    workspace.answer({"aid": item["ask"]["aid"], "answer": answer})
        for _ in range(100):                      # the agent thread may still be finishing after a cancel
            if "r" in result:
                break
            __import__("time").sleep(0.05)
        return cards, result.get("r")

    def test_card_has_the_whole_text_and_no_always(self):
        cards, r = self.run_web("y")
        self.assertEqual(len(cards), 1)
        self.assertTrue(cards[0]["desktop"])
        self.assertIn("line1", cards[0]["said"])
        self.assertIn("line2", cards[0]["said"])
        self.assertIn("firefox", cards[0]["said"])
        self.assertTrue(r["ok"])
        self.assertEqual(self.d.typed[0][1], "line1\nline2")

    def test_no_types_nothing(self):
        _, r = self.run_web("n")
        self.assertIn("error", r)
        self.assertEqual(self.d.input, [])

    def test_always_is_not_a_yes_for_the_desktop(self):
        _, r = self.run_web("a")
        self.assertIn("error", r)
        self.assertEqual(self.d.input, [])

    def test_no_answer_in_time_types_nothing(self):
        _, r = self.run_web(None, seconds=0.5)
        self.assertIn("error", r)
        self.assertEqual(self.d.input, [])

    def test_cancelling_the_run_types_nothing(self):
        _, r = self.run_web(None, cancel_after=True, seconds=5)
        self.assertIn("error", r)
        self.assertEqual(self.d.input, [])


if __name__ == "__main__":
    unittest.main()
