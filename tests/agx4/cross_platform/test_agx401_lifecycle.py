"""AGX 4.0.1 — LIVE dashboard lifecycle without systemd.

Two code paths start and stop the dashboard when systemd is not managing AGX:
  * `agx._python_dashboard_cmd`: the native path used on Windows (and by `agx status` everywhere);
  * the bash launcher's process mode: Linux/WSL hosts without systemd user units (containers, WSL1).

Each test starts a REAL dashboard process with a temporary HOME and state dir, on a free port, offline,
with no inherited credentials. Cleanup stops only the processes these tests started. The production
dashboard (:8765) is never addressed.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(REPO, "src")) if os.path.join(REPO, "src") not in sys.path else None

from agx_env.core.locks import is_pid_alive  # noqa: E402
from agx_env.platforms.process import kill_tree  # noqa: E402


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _gone(pid: int) -> bool:
    """Exited (a zombie waiting to be reaped counts as exited)."""
    if not is_pid_alive(pid):
        return True
    try:
        with open(f"/proc/{pid}/stat", encoding="ascii") as fh:
            return fh.read().rsplit(")", 1)[1].split()[0] == "Z"
    except OSError:
        return False


def _health(port: int):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2) as r:
            return r.status
    except Exception:
        return None


def _wait(pred, timeout: float = 15.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.1)
    return bool(pred())


class _LifecycleBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="agx-life-")
        self.state = os.path.join(self.tmp, "state")
        home = os.path.join(self.tmp, "home")
        os.makedirs(home)
        self.port = _free_port()
        self.assertNotEqual(self.port, 8765)
        self.pid_file = os.path.join(self.state, "dashboard.pid")
        self.started: set[int] = set()
        self.env = {
            "PATH": os.path.dirname(sys.executable) + os.pathsep + os.environ.get("PATH", ""),
            "HOME": home, "USERPROFILE": home, "LANG": "C.UTF-8",
            "AGX_STATE_DIR": self.state, "AGX_PORT": str(self.port), "AGX_OFFLINE": "1",
        }
        for k in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP"):        # Windows needs these to start Python
            if k in os.environ:
                self.env[k] = os.environ[k]

    def tearDown(self):
        pid = self._pid()
        if pid:
            self.started.add(pid)
        for pid in self.started:
            if not _gone(pid):
                kill_tree(pid, timeout=3.0)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _pid(self):
        try:
            with open(self.pid_file, encoding="utf-8") as fh:
                raw = fh.read().strip()
            return int(raw) if raw.isdigit() else None
        except OSError:
            return None

    def _assert_serving(self, pid: int):
        self.started.add(pid)
        self.assertTrue(_wait(lambda: _health(self.port) == 200), "dashboard never answered /api/health")
        self.assertFalse(_gone(pid), f"pid {pid} from the pid file is not the live dashboard")


class TestNativePythonLifecycle(_LifecycleBase):
    """LIVE: the Windows lifecycle code (`_python_dashboard_cmd`), exercised on this host."""

    def agx(self, cmd: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, 'src'); import agx; agx._python_dashboard_cmd({cmd!r})"],
                              cwd=REPO, env=self.env, capture_output=True, text=True, timeout=60)

    def test_up_status_restart_down(self):
        r = self.agx("up")
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        first = self._pid()
        self.assertIsNotNone(first, "up wrote no pid file")
        self.assertIn(f"started (pid {first})", r.stdout)
        self._assert_serving(first)

        st = json.loads(self.agx("status").stdout)
        self.assertEqual((st["running"], st["healthy"], st["pid"]), (True, True, first))

        again = self.agx("up")
        self.assertIn(f"already running (pid {first})", again.stdout)
        self.assertEqual(self._pid(), first, "a second `up` must not start another dashboard")

        r = self.agx("restart")
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        second = self._pid()
        self.assertNotEqual(second, first)
        self.assertTrue(_wait(lambda: _gone(first)), "restart left the old dashboard running")
        self._assert_serving(second)

        r = self.agx("down")
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        self.assertTrue(_wait(lambda: _gone(second)), "down left the dashboard running")
        self.assertFalse(os.path.exists(self.pid_file))
        self.assertTrue(_wait(lambda: _health(self.port) is None, 5))
        self.assertFalse(json.loads(self.agx("status").stdout)["running"])

    def test_up_refuses_a_port_held_by_another_program(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as squatter:
            squatter.bind(("127.0.0.1", self.port))
            squatter.listen(1)
            r = self.agx("up")
        self.assertNotEqual(r.returncode, 0, f"`agx up` claimed success: {r.stdout!r}")
        self.assertIn("already in use", r.stderr)
        self.assertIsNone(self._pid(), "a pid file pointing at a dead process was left behind")

    def test_up_reports_a_crash_and_leaves_no_pid_file(self):
        self.env["AGX_PORT"] = "not-a-port"             # dashboard.py dies at import: int("not-a-port")
        r = self.agx("up")
        self.assertNotEqual(r.returncode, 0, f"`agx up` claimed success: {r.stdout!r}")
        self.assertIn("exited immediately", r.stderr)
        self.assertIsNone(self._pid(), "a pid file pointing at a dead process was left behind")


@unittest.skipUnless(os.name == "posix" and shutil.which("bash"), "LIVE: the bash launcher needs POSIX + bash")
class TestLauncherProcessMode(_LifecycleBase):
    """LIVE: `agx up|restart|down` on a Linux host without systemd user units."""

    def setUp(self):
        super().setUp()
        fake = os.path.join(self.tmp, "bin")
        os.makedirs(fake)
        with open(os.path.join(fake, "systemctl"), "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\nexit 1\n")                     # no systemd user manager here
        os.chmod(os.path.join(fake, "systemctl"), 0o755)
        self.env["PATH"] = fake + os.pathsep + self.env["PATH"]

    def agx(self, cmd: str) -> subprocess.CompletedProcess:
        return subprocess.run(["bash", os.path.join(REPO, "agx"), cmd], cwd=REPO, env=self.env,
                              capture_output=True, text=True, timeout=60)

    def test_up_restart_down(self):
        r = self.agx("up")
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        first = self._pid()
        self.assertIsNotNone(first, "up wrote no pid file")
        self._assert_serving(first)

        again = self.agx("up")
        self.assertEqual(again.returncode, 0, again.stderr[-1500:])
        self.assertEqual(self._pid(), first, "a second `up` must not start another dashboard")

        r = self.agx("restart")
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        second = self._pid()
        self.assertNotEqual(second, first)
        self.assertTrue(_wait(lambda: _gone(first)), "restart left the old dashboard running")
        self._assert_serving(second)

        r = self.agx("down")
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        self.assertTrue(_wait(lambda: _gone(second)), "down left the dashboard running")
        self.assertFalse(os.path.exists(self.pid_file))
        self.assertTrue(_wait(lambda: _health(self.port) is None, 5))

    def test_down_stops_a_dashboard_stuck_ignoring_sigterm(self):
        """A hung dashboard (4.0.0's shutdown deadlock looked exactly like this) must not survive `agx down`."""
        stuck = subprocess.Popen([sys.executable, "-c", "import signal, time\n"
                                  "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                                  "print('ready', flush=True)\ntime.sleep(120)"],
                                 stdout=subprocess.PIPE, text=True, start_new_session=True)
        self.started.add(stuck.pid)
        self.assertEqual(stuck.stdout.readline().strip(), "ready")
        os.makedirs(self.state, exist_ok=True)
        with open(self.pid_file, "w", encoding="utf-8") as fh:
            fh.write(str(stuck.pid))
        r = self.agx("down")
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        try:
            stuck.wait(timeout=3)                       # down waited for it (5 s grace, then SIGKILL)
        except subprocess.TimeoutExpired:
            self.fail("`agx down` returned while the stuck dashboard was still running")
        finally:
            stuck.stdout.close()
        self.assertFalse(os.path.exists(self.pid_file))

    def test_up_fails_loudly_when_the_port_is_taken(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as squatter:
            squatter.bind(("127.0.0.1", self.port))
            squatter.listen(1)
            r = self.agx("up")
            pid = self._pid()
        self.assertNotEqual(r.returncode, 0, f"`agx up` claimed success with no dashboard: {r.stdout!r}")
        self.assertIn("already in use", r.stderr)
        self.assertIsNone(pid, "a pid file pointing at a dead process was left behind")

    def test_up_fails_loudly_when_the_dashboard_crashes_on_start(self):
        self.env["AGX_PORT"] = "not-a-port"             # dashboard.py dies at import: int("not-a-port")
        r = self.agx("up")
        self.assertNotEqual(r.returncode, 0, f"`agx up` claimed success with no dashboard: {r.stdout!r}")
        self.assertIn("did not start", r.stderr)
        self.assertIn("ValueError", r.stderr, "the log tail should show why it died")
        self.assertIsNone(self._pid(), "a pid file pointing at a dead process was left behind")


@unittest.skipUnless(os.name == "posix", "LIVE: POSIX signals")
class TestDashboardStopsOnSignals(_LifecycleBase):
    """LIVE: SIGTERM (systemctl stop, agx down) and SIGINT (Ctrl+C) end a serving dashboard promptly.

    4.0.0 deadlocked here: the signal handler ran srv.shutdown() on the thread inside serve_forever().
    """

    def _serve(self):
        proc = subprocess.Popen([sys.executable, os.path.join(REPO, "src", "dashboard.py")], cwd=REPO, env=self.env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        self.started.add(proc.pid)
        self.assertTrue(_wait(lambda: _health(self.port) == 200), "dashboard never answered /api/health")
        return proc

    def _assert_stops(self, sig):
        proc = self._serve()
        t0 = time.monotonic()
        proc.send_signal(sig)
        try:
            rc = proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.fail(f"dashboard still running 10 s after {sig.name}")
        self.assertEqual(rc, 0, f"{sig.name}: exit code {rc}")
        self.assertLess(time.monotonic() - t0, 10)
        self.assertIsNone(_health(self.port), "port still answering after exit")

    def test_sigterm_stops_the_dashboard(self):
        import signal
        self._assert_stops(signal.SIGTERM)

    def test_sigint_stops_the_dashboard(self):
        import signal
        self._assert_stops(signal.SIGINT)


@unittest.skipUnless(sys.platform.startswith("linux"), "LIVE: /proc process tree (Linux)")
class TestKillTreeNeverHitsTheCallersGroup(unittest.TestCase):
    """LIVE: kill_tree on a process that shares the caller's process group (e.g. started by a shell's
    `nohup ... &`) stops that process and its children, and leaves the caller alive. 4.0.0 sent the
    signal to the whole group, killing the caller.

    The scenario runs in its own session, so a regression kills only the scenario, never this runner.
    """

    SCENARIO = r"""
import os, subprocess, sys, time
sys.path.insert(0, sys.argv[1])
from agx_env.platforms.process import kill_tree
# a shell (same process group as us) with a grandchild, like the bash launcher's nohup'd dashboard
sh = subprocess.Popen(["bash", "-c", "sleep 60 & echo $! ; wait"], stdout=subprocess.PIPE, text=True)
grandchild = int(sh.stdout.readline())
assert os.getpgid(sh.pid) == os.getpgrp(), "test setup: the shell must share our group"
kill_tree(sh.pid, timeout=2.0)                   # a bare pid, exactly like the dashboard pid file
sh.wait(timeout=5)
time.sleep(0.2)
def gone(p):
    try:
        os.kill(p, 0)
    except ProcessLookupError:
        return True
    with open(f"/proc/{p}/stat") as fh:
        return fh.read().rsplit(")", 1)[1].split()[0] == "Z"
print("GRANDCHILD_GONE" if gone(grandchild) else "GRANDCHILD_ALIVE", flush=True)
# a group leader still has its whole group stopped
lead = subprocess.Popen(["bash", "-c", "sleep 60 & echo $! ; wait"], stdout=subprocess.PIPE, text=True,
                        start_new_session=True)
lead_child = int(lead.stdout.readline())
kill_tree(lead, timeout=2.0)
time.sleep(0.2)
print("GROUP_GONE" if gone(lead_child) else "GROUP_ALIVE", flush=True)
print("CALLER_SURVIVED", flush=True)
"""

    def test_shared_group_target_is_stopped_without_killing_the_caller(self):
        r = subprocess.run([sys.executable, "-c", self.SCENARIO, os.path.join(REPO, "src")], capture_output=True, text=True,
                           timeout=60, start_new_session=True)
        self.assertIn("CALLER_SURVIVED", r.stdout, f"kill_tree killed its own caller: rc={r.returncode} "
                                                   f"stdout={r.stdout!r} stderr={r.stderr[-800:]!r}")
        self.assertIn("GRANDCHILD_GONE", r.stdout)
        self.assertIn("GROUP_GONE", r.stdout)
        self.assertEqual(r.returncode, 0, r.stderr[-800:])


if __name__ == "__main__":
    unittest.main()
