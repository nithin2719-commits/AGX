"""Finding the desktop session from a service that has none, and locking the screen (agx_env/platforms/session.py). No real
session is looked at or locked: folders are made up, and every command is a stand-in."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from agx_env.core import security
from agx_env.platforms import session

ENV = {"XDG_RUNTIME_DIR": "/run/x", "HYPRLAND_INSTANCE_SIGNATURE": "sig", "WAYLAND_DISPLAY": "wayland-1"}


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux sessions")
class Finding(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.run = d.name
        ended = subprocess.Popen(["true"])
        ended.wait()
        self.ended = ended.pid

    def instance(self, name, since, pid=None, display="wayland-1"):
        d = os.path.join(self.run, "hypr", name)
        os.makedirs(d)
        sock = os.path.join(d, ".socket.sock")
        open(sock, "w").close()
        os.utime(sock, (since, since))
        if pid:
            with open(os.path.join(d, "hyprland.lock"), "w") as f:
                f.write(f"{pid}\n{display}\n")
        open(os.path.join(self.run, display), "w").close()

    def env(self, **have):
        with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": self.run, **have}, clear=True):
            return session.session_env()

    def test_a_session_that_ended_is_not_taken_for_yours(self):
        self.instance("yesterday", 200, self.ended)              # its folder stays behind, and looks newer
        self.instance("now", 100, os.getpid())
        self.assertEqual(session.hyprland(self.run), ("now", "wayland-1"))

    def test_the_one_you_sit_at_not_a_test_inside_it(self):
        self.instance("desk", 100, os.getpid())
        self.instance("preview", 300, os.getpid(), "wayland-2")
        self.assertEqual(session.hyprland(self.run), ("desk", "wayland-1"))
        self.assertEqual(session.hyprland(self.run, "wayland-2"), ("preview", "wayland-2"))

    def test_an_older_hyprland_leaves_no_note_the_newest_counts(self):
        self.instance("old", 100)
        self.instance("new", 200)
        self.assertEqual(session.hyprland(self.run)[0], "new")
        self.assertEqual(session.hyprland(self.run + "/nothing"), ("", ""))

    def test_a_service_without_a_session_is_pointed_at_it(self):
        self.instance("desk", 100, os.getpid())
        open(os.path.join(self.run, "bus"), "w").close()
        env = self.env(PATH="/usr/bin")
        self.assertEqual((env["WAYLAND_DISPLAY"], env["HYPRLAND_INSTANCE_SIGNATURE"], env["XDG_CURRENT_DESKTOP"], env["PATH"]),
                         ("wayland-1", "desk", "Hyprland", "/usr/bin"))
        self.assertEqual(env["DBUS_SESSION_BUS_ADDRESS"], f"unix:path={self.run}/bus")

    def test_what_was_inherited_from_an_ended_session_is_replaced_and_a_live_one_kept(self):
        self.instance("desk", 100, os.getpid())
        env = self.env(WAYLAND_DISPLAY="wayland-9", HYPRLAND_INSTANCE_SIGNATURE="gone")
        self.assertEqual((env["WAYLAND_DISPLAY"], env["HYPRLAND_INSTANCE_SIGNATURE"]), ("wayland-1", "desk"))
        self.instance("mine", 300, os.getpid(), "wayland-2")
        env = self.env(WAYLAND_DISPLAY="wayland-2", HYPRLAND_INSTANCE_SIGNATURE="mine")
        self.assertEqual(env["HYPRLAND_INSTANCE_SIGNATURE"], "mine")

    def test_no_desktop_at_all(self):
        env = self.env(WAYLAND_DISPLAY="wayland-1", HYPRLAND_INSTANCE_SIGNATURE="gone")
        self.assertNotIn("WAYLAND_DISPLAY", env)
        self.assertNotIn("HYPRLAND_INSTANCE_SIGNATURE", env)


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux sessions")
class Locking(unittest.TestCase):
    def lock(self, env=ENV, logind=True, idle=False, hyprlock=True, installed=True, already=False):
        """lock_screen() on a machine where logind takes the request or not, an idle daemon answers it or not, and hyprlock
        comes up or not. Returns (what it said, the commands it gave)."""
        state, gave = {"locked": already}, []

        def ask(cmd, _env):
            line = " ".join(cmd)
            if line == "hyprctl locked -j":
                return json.dumps({"locked": state["locked"]})
            if line.startswith("loginctl show"):
                return "7\n" if "show-user" in line else "no\n"
            gave.append(line)
            if line.startswith("loginctl lock-session"):
                state["locked"] |= logind and idle
                return "" if logind else None
            state["locked"] |= hyprlock
            return "ok"
        with mock.patch.object(session, "session_env", return_value=dict(env)), mock.patch.object(session, "_ask", ask), \
                mock.patch.object(session, "locker_running", lambda: "swaylock" if state["locked"] else ""), \
                mock.patch.object(session.shutil, "which", lambda n: "/usr/bin/" + n if installed else None):
            return session.lock_screen(wait=0.2), gave

    def test_the_session_manager_locks_it(self):
        self.assertEqual(self.lock(idle=True), ((True, "Locked"), ["loginctl lock-session 7"]))

    def test_refused_or_unheard_hyprland_starts_the_locker(self):
        for logind in (True, False):
            said, gave = self.lock(logind=logind)
            self.assertEqual(said, (True, "Locked"))
            self.assertEqual(gave[1:], ["hyprctl dispatch exec pidof hyprlock || hyprlock"])     # started by Hyprland, not by us

    def test_it_never_claims_a_lock_that_did_not_happen(self):
        self.assertEqual(self.lock(hyprlock=False)[0], (False, "hyprlock did not come up, so the screen is not locked"))
        self.assertIs(self.lock(installed=False)[0][0], False)
        self.assertEqual(self.lock(env={"XDG_RUNTIME_DIR": "/run/x"}, logind=False)[0], (False, "this session cannot be locked from here"))

    def test_locked_already(self):
        self.assertEqual(self.lock(already=True), ((True, "Already locked"), []))

    def test_no_command_starts_or_ends_a_lock_screen(self):
        for cmd in ("hyprlock", "/usr/bin/hyprlock &", "sleep 2 && hyprlock", "nohup hyprlock", "sh -c 'hyprlock'", "swaylock -f", "sleep 1 & hyprlock",
                    "loginctl lock-session", "loginctl unlock-session", "pkill -USR1 hyprlock", "killall hyprlock"):
            self.assertTrue(security.lock_command(cmd), cmd)
            self.assertTrue(security.inspect_command_execution(cmd)[0], cmd)
        for cmd in ("pidof hyprlock", "cat ~/.config/hypr/hyprlock.conf", "which hyprlock", "loginctl show-session 3", "make 2>&1 | tail", "ls &> log"):
            self.assertEqual(security.lock_command(cmd), "", cmd)


if __name__ == "__main__":
    unittest.main()
