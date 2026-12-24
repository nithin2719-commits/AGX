"""The real WhatsApp helper (wa/bridge.js), alone and with the gateway (wabot.py), against a stand-in for WhatsApp's server (wa_server.mjs), over the real protocol: what it
does with messages it cannot read, a line that drops, a login that ends, and being told to go. Needs Node and the helper's packages
(agx whatsapp setup); skipped without them. Nothing talks to WhatsApp."""
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import agent
import wabot
import workspace
from agx_env.platforms import session

WA, SERVER = os.path.join(ROOT, "wa"), os.path.join(ROOT, "tests", "wa_server.mjs")
needs_node = unittest.skipUnless(shutil.which("node") and os.path.isdir(os.path.join(WA, "node_modules", "@whiskeysockets", "baileys")),
                                 "needs Node and the helper's packages (agx whatsapp setup)")


@needs_node
class Bridge(unittest.TestCase):
    def test_every_scenario(self):
        r = subprocess.run(["node", SERVER, WA], capture_output=True, text=True, timeout=180)
        rows = [json.loads(line) for line in r.stdout.splitlines() if line.startswith("{")]
        self.assertGreaterEqual(len(rows), 14, r.stderr[-2000:])
        for row in rows:
            with self.subTest(row["name"]):
                self.assertTrue(row["ok"], row["why"])


@needs_node
class WholeWay(unittest.TestCase):
    """Typed on the phone, through the real helper to the real gateway, and the answer back on the phone. Only the model and the
    computer's controls are stand-ins."""

    def setUp(self):
        self.server = subprocess.Popen(["node", SERVER, WA, "serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
        at = json.loads(self.server.stdout.readline())
        self.got, self.controls, self.asked = queue.Queue(), [], []
        threading.Thread(target=lambda: [self.got.put(json.loads(line)["read"]) for line in self.server.stdout], daemon=True).start()

        def control(body):
            self.controls.append({k: v for k, v in body.items() if not k.startswith("_")})
            return {"ok": True, "msg": "Shutting down at 21:10" if body.get("after") else ""}

        def model(msgs, **kw):
            self.asked.append(msgs[-1]["content"])
            yield "model", "test/model"
            yield "delta", "Not much, **you**?"
            yield "done", ""
        chats = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, chats, True)
        for p in (mock.patch.multiple(wabot, STATE=at["home"], AUTH_DIR=os.path.join(at["home"], "auth"), CHATS={}, commands_on=lambda: True,
                                      autorun_on=lambda: True),
                  mock.patch.dict(os.environ, AGX_WA_TEST_URL=f"ws://127.0.0.1:{at['port']}", AGX_WA_UNREAD_S="2"),
                  mock.patch.object(agent, "CHATS", chats), mock.patch.object(agent, "run", model),
                  mock.patch.object(workspace, "_computer_do", control), mock.patch.object(session, "planned", lambda: [])):
            p.start()
            self.addCleanup(p.stop)
        self.stop = threading.Event()
        self.gateway = threading.Thread(target=wabot.serve, args=(self.stop,), daemon=True)
        self.gateway.start()
        self.assertTrue(wabot.GATEWAY.wait(15), "the gateway never connected")

    def tearDown(self):
        self.stop.set()
        self.gateway.join(15)
        self.server.stdin.close()
        self.server.wait(10)
        self.server.stdout.close()

    def say(self, text, **how):
        """Type it on the phone; the first text that comes back."""
        self.server.stdin.write(json.dumps(dict(how, say=text)) + "\n")
        while True:
            m = self.got.get(timeout=15)
            if m["text"]:
                return m["text"]

    def test_from_the_phone_and_back(self):
        self.assertEqual(self.say("lock"), "🔒 Locked.")
        self.assertEqual(self.say("whats up"), "Not much, *you*?")
        self.assertEqual(self.say("shutdown in 10 min").splitlines()[-1], "reply: *yes* / *no*")        # even with auto-run on
        self.assertEqual(self.say("yes"), "⏻ Shutting down at 21:10. Say *cancel* to stop it.")
        self.assertEqual(self.say("vol 40", how="spoiled"), "🔊 Volume 40%.")          # it could not be read, was asked for again, and done once
        self.server.stdin.write('{"drop": 500}\n')                                      # WhatsApp closes the line now and then
        self.assertEqual(self.say("mute"), "🔇 Muted.")
        self.assertEqual([c["op"] for c in self.controls], ["lock", "poweroff", "volume", "mute"])
        self.assertEqual(self.asked, ["whats up"])


if __name__ == "__main__":
    unittest.main()
