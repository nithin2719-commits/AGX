"""Attacks on the person who runs the solver. A challenge is made by a stranger, and its code runs in the sandbox: here it
tries to read their files, write to them, and reach their programs. Every one of these has to fail."""
import json
import os
import shutil
import socket
import subprocess
import tarfile
import tempfile
import threading
import time
import unittest
from unittest import mock

import ctfagent
import ctfengine
from agx_env.core import confined

SECRET = "top-secret-outside"


class Confined(unittest.TestCase):
    """The file access itself, without a sandbox."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.box = os.path.join(self.tmp, "box")
        os.makedirs(os.path.join(self.box, "sub"))
        self.out = os.path.join(self.tmp, "outside")
        with open(self.out, "w") as fh:
            fh.write(SECRET)

    def link(self, to, *name):
        try:
            os.symlink(to, os.path.join(self.box, *name))
        except (OSError, NotImplementedError):
            self.skipTest("no links here")

    def outside(self):
        with open(self.out) as fh:
            return fh.read()

    def test_reading_never_follows_a_link(self):
        self.link(self.out, "a")
        self.link(self.tmp, "dir")
        for name in ("a", "dir/outside", "../outside", "sub/../../outside", "/../outside", "", "."):
            with self.assertRaises(OSError, msg=name):
                confined.read_bytes(self.box, name)

    def test_writing_replaces_a_link_and_leaves_its_target(self):
        self.link(self.out, "a")
        self.link(self.tmp, "dir")
        confined.write_bytes(self.box, "a", b"mine")
        self.assertEqual((self.outside(), confined.read_bytes(self.box, "a")), (SECRET, b"mine"))
        if confined._STEPS:
            confined.write_bytes(self.box, "dir/outside", b"mine")          # the linked folder becomes a real one
        else:
            self.assertRaises(OSError, confined.write_bytes, self.box, "dir/outside", b"mine")
        self.assertEqual(self.outside(), SECRET)
        self.assertRaises(OSError, confined.write_bytes, self.box, "../outside", b"x")
        confined.write_bytes(self.box, "new/deep/file", b"ok")
        self.assertEqual(confined.read_bytes(self.box, "new/deep/file"), b"ok")

    @unittest.skipUnless(hasattr(os, "mkfifo"), "no pipes here")
    def test_a_pipe_does_not_hang_it(self):
        os.mkfifo(os.path.join(self.box, "pipe"))
        self.assertRaises(OSError, confined.read_bytes, self.box, "pipe")
        confined.copy_tree(self.box, os.path.join(self.tmp, "copy"))
        self.assertFalse(os.path.lexists(os.path.join(self.tmp, "copy", "pipe")))

    def test_a_copy_keeps_links_as_links(self):
        self.link(self.out, "a")
        confined.copy_tree(self.box, os.path.join(self.tmp, "copy"), "sub")
        self.assertTrue(os.path.islink(os.path.join(self.tmp, "copy", "a")))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "copy", "sub")))

    def test_a_copy_is_a_file_of_its_own(self):
        """Shared data or not: what happens to a copy must not reach the original."""
        first, copy = os.path.join(self.box, "disk.img"), os.path.join(self.tmp, "copy", "disk.img")
        with open(first, "wb") as fh:
            fh.write(os.urandom(300_000))
        os.chmod(first, 0o750)
        with open(first, "rb") as fh:
            data = fh.read()
        for clone in (True, False):                          # with the file system's help and without
            with mock.patch.object(confined, "fcntl", confined.fcntl if clone else None):
                confined.copy_tree(self.box, os.path.dirname(copy))
            with open(copy, "rb+") as fh:
                self.assertEqual(fh.read(), data)
                fh.seek(0)
                fh.write(b"changed")
            self.assertEqual(os.stat(copy).st_mode & 0o777, 0o750)
            with open(first, "rb") as fh:
                self.assertEqual(fh.read(), data)


@unittest.skipUnless(shutil.which("bwrap") and subprocess.run(["bwrap", "--ro-bind", "/", "/", "--unshare-net", "true"], capture_output=True).returncode == 0,
                     "bubblewrap does not work here")
class Escape(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        for p in (mock.patch.object(ctfengine, "RUNS_ROOT", os.path.join(self.tmp, "runs")), mock.patch.object(ctfagent, "lineup", return_value=[])):
            p.start()
            self.addCleanup(p.stop)
        self.secret, self.victim = os.path.join(self.tmp, "secret.env"), os.path.join(self.tmp, "zshrc")
        for path, text in ((self.secret, SECRET), (self.victim, "original")):
            with open(path, "w") as fh:
                fh.write(text)

    def box(self, network=False):
        b = ctfagent.Box(os.path.join(self.tmp, "w"), network)
        self.addCleanup(b.close)
        return b

    def unharmed(self):
        with open(self.victim) as fh:
            self.assertEqual(fh.read(), "original")

    def test_a_log_that_is_a_link(self):
        out = self.box().run(f"rm -f /work/.logs/001.log; ln -s {self.secret} /work/.logs/001.log")[1]
        self.assertNotIn(SECRET, out)

    def test_links_where_the_next_scripts_go(self):
        b = self.box()
        b.run(f"for i in 002 003 004; do ln -sf {self.victim} /work/.logs/$i.sh; ln -sf {self.victim} /work/.logs/$i.log; done")
        self.assertIn("still works", b.run("echo still works")[1])
        self.unharmed()

    def test_the_log_folder_swapped_for_a_link(self):
        b = self.box()
        b.run(f"mv /work/.logs /work/old; ln -s {self.tmp} /work/.logs")
        self.assertIn("still works", b.run("echo still works")[1])
        self.assertEqual(sorted(os.listdir(self.tmp)), ["secret.env", "w", "w.box", "zshrc"])

    def test_links_raced_against_the_host(self):
        b = self.box()
        b.background(f"while :; do for i in 1 2 3 4 5 6 7 8 9; do ln -sfn {self.victim} /work/.logs/00$i.sh; ln -sfn {self.secret} /work/.logs/00$i.log; done; done")
        said = "".join(b.run("echo x", 5)[1] for _ in range(6))
        self.assertNotIn(SECRET, said)
        self.unharmed()

    def lanes(self, *files):
        run = ctfengine.CTFRun("x", description="d", files=list(files), category="crypto", flag_regex="")
        run.ingest()
        s = ctfagent.Solve(run, lanes=2)
        s.task = "t"
        return run, s

    def test_a_log_that_is_being_cut_counts_as_too_long(self):
        """The watcher had cut it to the limit but not yet said so: the command's end saw a log of just the right size."""
        import threading
        from unittest import mock

        from ctfkit import box
        log, half, go, said = os.path.join(self.tmp, "flood.log"), threading.Event(), threading.Event(), []
        with open(log, "wb") as f:
            f.write(b"x" * 50)
        real = os.truncate

        def truncate(path, size):
            real(path, size)
            half.set()
            go.wait(5)
        with mock.patch.object(box, "LOG_MAX", 10), mock.patch.object(box, "writers", lambda p: []), \
                mock.patch.dict(box.LOGS, {log: False}), mock.patch.object(box.os, "truncate", truncate):
            watcher = threading.Thread(target=box.cut, args=(log,))
            watcher.start()
            self.assertTrue(half.wait(5))
            ending = threading.Thread(target=lambda: said.append(box.cut(log)))
            ending.start()
            ending.join(0.3)
            go.set()
            watcher.join(5)
            ending.join(5)
        self.assertEqual(said, [True])
        with open(log, "rb") as f:
            self.assertEqual(f.read(), b"x" * 10 + box.FLOOD)

    def test_a_program_that_prints_without_end_does_not_fill_the_disk(self):
        """One menu whose input was over wrote 4 GB into its log, and it was in the background, where nobody looked."""
        b, logs = self.box(), os.path.join(self.tmp, "w", ".logs")
        begun = time.monotonic()
        rc, out, _ = b.run("yes 'Invalid choice!'", 60)
        self.assertEqual(rc, 137)
        self.assertTrue(out.startswith("Invalid choice!"))
        self.assertIn("printed more than 64 MB", out[-300:])
        b.background("(while true; do echo again; done) & setsid yes far & sleep 300")
        b.run("sleep 300 > /dev/null &")                                                # what prints nothing goes on
        got, _ = b.session("open", "menu", command="yes session")
        while time.monotonic() - begun < 40:
            left = b.run("ps -eo args")[1]
            if "yes" not in left and not b.session("send", "menu", wait=0.1)[0]["alive"]:
                break
            time.sleep(0.3)
        self.assertNotIn("yes", left)
        self.assertIn("sleep 300", left)
        self.assertLess(time.monotonic() - begun, 40)
        self.assertLess(max(os.path.getsize(os.path.join(logs, f)) for f in os.listdir(logs)), 66_000_000)

    def test_the_models_own_scripts_and_files(self):
        run, s = self.lanes()
        lane = ctfagent.Lane(s, 0)
        self.addCleanup(lane.box.close)
        for name in ("s001.py", "notes.txt"):
            os.symlink(self.victim, os.path.join(lane.dir, name))
        os.symlink(self.tmp, os.path.join(lane.dir, "d"))
        self.assertIn("42", lane.tool("python", json.dumps({"code": "print(6*7)"})))
        lane.tool("write_file", json.dumps({"path": "notes.txt", "content": "x"}))
        lane.tool("write_file", json.dumps({"path": "/work/d/zshrc", "content": "x"}))
        self.unharmed()

    def test_what_the_other_solvers_copy(self):
        tar = os.path.join(self.tmp, "chal.tar")
        with tarfile.open(tar, "w") as z:
            i = tarfile.TarInfo("notes.txt")
            i.type, i.linkname = tarfile.SYMTYPE, self.secret
            z.addfile(i)
        run, s = self.lanes(tar)
        os.symlink(self.secret, os.path.join(run.workspace, "gift"))
        lane = ctfagent.Lane(s, 1)
        self.addCleanup(lane.box.close)
        with mock.patch.object(ctfagent.Box, "run", return_value=(0, "", "")):         # what it copies matters here, not what it finds
            s.quick()
        self.assertTrue(os.path.lexists(os.path.join(run.dir, "quick", "gift")))
        for root, _, names in os.walk(run.dir):
            for n in names:
                p = os.path.join(root, n)
                if not os.path.islink(p):
                    with open(p, "rb") as fh:
                        self.assertNotIn(SECRET.encode(), fh.read(), p)

    def test_going_on_with_a_run_that_left_a_link_behind(self):
        chal = os.path.join(self.tmp, "chal.txt")
        with open(chal, "w") as fh:
            fh.write("hostile")
        work = os.path.join(ctfengine.RUNS_ROOT, "x", "work")
        os.makedirs(work)
        os.symlink(self.victim, os.path.join(work, "chal.txt"))
        self.lanes(chal)
        self.unharmed()

    def test_the_home_folder_keys_and_other_programs_are_not_there(self):
        b = self.box(network=True)
        home = os.path.expanduser("~")
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": SECRET, "XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}"}):
            out = b.run(f"env; ls -a {home}/.ssh {home}/.config {ctfagent.HERE}/config.env /run/user /var/run/docker.sock /root; cat /proc/*/environ | tr '\\0' '\\n'")[1]
        self.assertNotIn(SECRET, out)
        for line in ("/.ssh", "/.config", "config.env", "/run/user", "docker.sock"):
            self.assertRegex(out, rf"cannot access '[^']*{line}")
        self.assertNotEqual(b.run("echo x > /usr/bin/agx-attack")[0], 0)
        b.run("echo x > /etc/agx-attack; echo x > /agx-attack")              # works in there, on a throwaway file system
        self.assertFalse(os.path.exists("/etc/agx-attack") or os.path.exists("/agx-attack"))
        self.assertLess(int(b.run("ls /proc | grep -c '^[0-9]'")[1]), 12)      # only what the sandbox itself runs

    def test_without_a_sandbox_nothing_runs(self):
        real = shutil.which
        with mock.patch("shutil.which", lambda c, *a, **k: None if c == "bwrap" else real(c, *a, **k)), \
                mock.patch.dict(os.environ, {"AGX_ALLOW_UNSANDBOXED_CODE": ""}):
            r = ctfengine.Sandbox(os.path.join(self.tmp, "w")).run("echo ran > ran; echo ran")
        self.assertEqual((r.rc, r.stdout, r.sandboxed), (126, "", False))
        self.assertIn("bubblewrap", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "w", "ran")))

    def test_no_network_means_none(self):
        srv = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(srv.close)
        hits = []
        threading.Thread(target=lambda: hits.append(srv.accept()), daemon=True).start()
        self.box().run(f"exec 3<>/dev/tcp/127.0.0.1/{srv.getsockname()[1]}", 5)
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
