"""What Windows does differently, tried on any system: no load average, no user ids, and closed ports that take two seconds
to say so. Each of these once broke the dashboard there."""
import os
import socket
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), "src"))
import hud
import providers
from agx_env.platforms import desktop_guard


class WithoutPosix(unittest.TestCase):
    def test_the_readings_without_a_load_average_or_proc(self):
        real_open = open

        def no_proc(path, *a, **k):
            if str(path).startswith("/proc"):
                raise FileNotFoundError(path)
            return real_open(path, *a, **k)

        with mock.patch.dict(sys.modules, {"psutil": None}), mock.patch.object(hud.os, "getloadavg", None, create=True), \
                mock.patch.object(hud.os, "getloadavg", side_effect=AttributeError("no getloadavg"), create=True), \
                mock.patch("builtins.open", no_proc), \
                mock.patch("agx_env.platforms.system.memory_info", return_value={"total_mb": 16384.0, "available_mb": 12288.0}):
            got = hud._sys_metrics()
        self.assertEqual((got["mem_pct"], got["mem_used_gb"], got["mem_total_gb"]), (25.0, 4.0, 16.0))
        self.assertNotIn("cpu_pct", got)

    def test_the_session_without_user_ids(self):
        uid = getattr(os, "getuid", None)
        try:
            if uid:
                del os.getuid
            with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": ""}), mock.patch.object(desktop_guard.sys, "platform", "linux"):
                self.assertTrue(desktop_guard.session_env()["XDG_RUNTIME_DIR"].startswith("/run/user/"))
        finally:
            if uid:
                os.getuid = uid


class ClosedPorts(unittest.TestCase):
    def setUp(self):
        self.asked = []

        def connect(addr, timeout=None, *a, **k):              # a closed port as Windows answers: slowly
            self.asked.append(addr)
            time.sleep(min(timeout or 2.0, 2.0))
            raise ConnectionRefusedError(10061, "refused")
        for p in (mock.patch.object(socket, "create_connection", connect),
                  mock.patch.object(providers, "opencode_bin", return_value=""),
                  mock.patch.object(providers, "gpu_stats", return_value={}),
                  mock.patch.object(providers, "key_for", return_value=""),
                  mock.patch.object(providers, "models", return_value=["m"])):
            p.start()
            self.addCleanup(p.stop)

    def test_a_status_report_asks_each_closed_port_once(self):
        t0 = time.time()
        rep = providers.status()
        self.assertLess(time.time() - t0, 2.5)
        self.assertEqual(len(self.asked), len(set(self.asked)))
        self.assertFalse(next(r for r in rep["providers"] if r["id"] == "ollama")["ready"])

    def test_outside_a_report_every_question_is_live(self):
        self.assertFalse(providers.ollama_up())
        self.assertFalse(providers.ollama_up())
        self.assertEqual(len(self.asked), 2)

    def test_only_this_computer_is_asked_that_way(self):
        self.assertFalse(providers._nobody_there("https://api.example.com/v1/models"))
        self.assertEqual(self.asked, [])


if __name__ == "__main__":
    unittest.main()
