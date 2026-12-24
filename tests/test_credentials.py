"""The Neo4j password is not in the source, and the code that needs it finds it only in a private file
or the environment. The leaked value is recognised by its SHA-256 digest here, so this file does not
contain it. Also covers scripts/neo4j_credential.py: it makes a strong private file, refuses to replace
one, backs up privately, and rotates without ever printing a password."""
import contextlib
import hashlib
import io
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from agx_env.core import credentials

def _read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


LEAKED_SHA256 = "197e5fe9d48b9777024ad7dc00fb416ead51c40f7aa94f9068f85cb0eb4c478f"
CREDENTIAL_PATTERNS = (                               # a literal password beside Neo4j, however it is written
    r"NEO4J_AUTH:\s*neo4j/(?!\$\{)\S+",
    r"auth\s*=\s*\(\s*[\"']neo4j[\"']\s*,\s*[\"'][^\"']+[\"']",
    r"NEO4J_PASS[\"']?\s*,\s*[\"'][^\"']+[\"']",
    r"\(neo4j\s*/\s*[^)\s]+\)",
)


def tracked_text_files():
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True)
    if out.returncode != 0:
        return None
    files = []
    for rel in filter(None, out.stdout.split("\0")):
        path = os.path.join(ROOT, rel)
        try:
            if os.path.isfile(path) and os.path.getsize(path) < 2_000_000:
                with open(path, "rb") as fh:
                    raw = fh.read()
                if b"\0" not in raw[:4096]:
                    files.append((rel, raw.decode("utf-8", "ignore")))
        except OSError:
            pass
    return files


class NoCredentialInSource(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = tracked_text_files()

    def setUp(self):
        if self.files is None:
            self.skipTest("not a git checkout")

    def test_the_leaked_password_appears_nowhere_in_tracked_files(self):
        word = re.compile(r"[A-Za-z0-9_@#$%^&*!.\-]{6,40}")
        hits = []
        for rel, text in self.files:
            for token in set(word.findall(text)):
                if hashlib.sha256(token.encode()).hexdigest() == LEAKED_SHA256:
                    hits.append(rel)
                    break
        self.assertEqual(hits, [], "the old Neo4j password is still written in these files")

    def test_no_literal_neo4j_password_in_any_form(self):
        found = []
        for rel, text in self.files:
            if rel == "tests/test_credentials.py":
                continue
            for pat in CREDENTIAL_PATTERNS:
                for m in re.finditer(pat, text):
                    found.append(f"{rel}: {m.group(0)[:12]}…")
        self.assertEqual(found, [])

    def test_the_patterns_do_catch_what_they_are_for(self):
        planted = ['NEO4J_AUTH: neo4j/Sup3rSecret', 'GraphDatabase.driver(u, auth=("neo4j", "Sup3rSecret"))',
                   'PASS = os.environ.get("NEO4J_PASS", "Sup3rSecret")', "(neo4j / Sup3rSecret)"]
        for text in planted:
            self.assertTrue(any(re.search(p, text) for p in CREDENTIAL_PATTERNS), text)
        for fine in ('NEO4J_AUTH: neo4j/${NEO4J_PASS:?set it}', 'os.environ.get("NEO4J_PASS", "")'):
            self.assertFalse(any(re.search(p, fine) for p in CREDENTIAL_PATTERNS), fine)

    def test_the_private_files_cannot_be_committed(self):
        ignore = _read(os.path.join(ROOT, ".gitignore"))
        for needed in ("state/", "*.pass", "crew/graph/.env"):
            self.assertIn(needed, ignore)


class FindingThePassword(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = {k: v for k, v in os.environ.items() if not k.startswith("NEO4J_")}
        env["AGX_STATE_DIR"] = os.path.join(self.tmp.name, "state")
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.path = credentials.password_path()

    def write(self, text, mode=0o600):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.chmod(self.path, mode)

    def test_nothing_configured_is_a_clear_no_not_a_default(self):
        value, why = credentials.neo4j_password()
        self.assertIsNone(value)
        self.assertIn("no Neo4j password", why)
        self.assertIsNone(credentials.neo4j_auth()[0])

    def test_the_private_file_is_used(self):
        self.write("from-the-file-123456789012345\n")
        self.assertEqual(credentials.neo4j_auth(), (("neo4j", "from-the-file-123456789012345"), ""))

    def test_the_environment_wins(self):
        self.write("from-the-file-123456789012345\n")
        with mock.patch.dict(os.environ, {"NEO4J_PASS": "from-the-environment"}):
            self.assertEqual(credentials.neo4j_password()[0], "from-the-environment")

    @unittest.skipIf(os.name == "nt", "file modes are POSIX")
    def test_a_file_other_users_can_read_is_refused_and_the_value_is_not_in_the_message(self):
        secret = "readable-by-everyone-123456789"
        for mode in (0o644, 0o640, 0o604):
            self.write(secret + "\n", mode)
            value, why = credentials.neo4j_password()
            self.assertIsNone(value, oct(mode))
            self.assertIn("chmod 600", why)
            self.assertNotIn(secret, why)

    def test_an_empty_file_is_no_password(self):
        self.write("  \n")
        self.assertIsNone(credentials.neo4j_password()[0])

    def test_a_custom_file_location(self):
        other = os.path.join(self.tmp.name, "elsewhere.pass")
        with open(other, "w", encoding="utf-8") as fh:
            fh.write("custom-location-1234567890123\n")
        os.chmod(other, 0o600)
        with mock.patch.dict(os.environ, {"NEO4J_PASS_FILE": other}):
            self.assertEqual(credentials.neo4j_password()[0], "custom-location-1234567890123")

    def test_the_app_without_a_password_reports_the_graph_off_and_never_connects(self):
        import dashboard
        fake = mock.MagicMock()
        with mock.patch.dict(sys.modules, {"neo4j": mock.MagicMock(GraphDatabase=fake)}):
            self.assertEqual(dashboard.graph_stats("x"), {"facts": 0, "commits": 0, "up": False})
        fake.driver.assert_not_called()

    def test_the_app_with_a_password_signs_in_with_it(self):
        import dashboard
        self.write("app-password-12345678901234567\n")
        gdb = mock.MagicMock()
        session = gdb.driver.return_value.__enter__.return_value.session.return_value.__enter__.return_value
        session.run.return_value.single.return_value = {"c": 3}
        with mock.patch.dict(sys.modules, {"neo4j": mock.MagicMock(GraphDatabase=gdb)}):
            self.assertEqual(dashboard.graph_stats("x"), {"facts": 3, "commits": 3, "up": True})
        self.assertEqual(gdb.driver.call_args.kwargs["auth"], ("neo4j", "app-password-12345678901234567"))

    def test_memory_script_refuses_to_start_without_a_password(self):
        fake_neo = mock.MagicMock()
        with mock.patch.dict(sys.modules, {"neo4j": fake_neo}):
            sys.modules.pop("memory", None)
            sys.path.insert(0, os.path.join(ROOT, "crew", "graph"))
            try:
                import memory
                with self.assertRaises(SystemExit) as stop:
                    memory.driver()
            finally:
                sys.path.pop(0)
                sys.modules.pop("memory", None)
        self.assertIn("not configured", str(stop.exception))
        fake_neo.GraphDatabase.driver.assert_not_called()


class CredentialScript(unittest.TestCase):
    def setUp(self):
        import neo4j_credential as nc
        self.nc = nc
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = {k: v for k, v in os.environ.items() if not k.startswith("NEO4J_")}
        env["AGX_STATE_DIR"] = os.path.join(self.tmp.name, "state")
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.path = credentials.password_path()

    def run_cmd(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.nc.main(list(argv))
        return code, out.getvalue() + err.getvalue()

    def test_init_makes_a_strong_private_file_and_prints_no_password(self):
        code, said = self.run_cmd("init")
        self.assertEqual(code, 0)
        value = _read(self.path).strip()
        self.assertGreaterEqual(len(value), credentials.MIN_LENGTH)
        self.assertGreater(len(set(value)), 12)
        self.assertNotIn(value, said)
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(self.path)).st_mode), 0o700)

    def test_two_passwords_differ_and_init_will_not_overwrite(self):
        self.run_cmd("init")
        first = _read(self.path)
        code, said = self.run_cmd("init")
        self.assertEqual(code, 1)
        self.assertIn("already exists", said)
        self.assertEqual(_read(self.path), first)
        self.run_cmd("init", "--force")
        self.assertNotEqual(_read(self.path), first)

    def test_status_never_shows_the_value(self):
        self.run_cmd("init")
        value = _read(self.path).strip()
        code, said = self.run_cmd("status")
        self.assertEqual(code, 0)
        self.assertNotIn(value, said)
        self.assertIn("private", said)

    def test_backup_is_private_and_holds_the_settings(self):
        self.run_cmd("init")
        code, said = self.run_cmd("backup")
        self.assertEqual(code, 0)
        folder = said.split(" to ")[1].split(" (")[0].strip()
        names = sorted(os.listdir(folder))
        self.assertEqual(names, ["docker-compose.yml", "neo4j.pass"])
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(os.stat(folder).st_mode), 0o700)
            for n in names:
                self.assertEqual(stat.S_IMODE(os.stat(os.path.join(folder, n)).st_mode), 0o600)

    def fake_database(self, current):
        """A stand-in driver for a database whose password is `current[0]`."""
        calls = []

        class Auth(Exception):
            pass

        class Session:
            def __init__(self, user_ok):
                self.user_ok = user_ok

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def run(self, query, **params):
                calls.append((query, sorted(params)))
                if query.startswith("ALTER"):
                    assert params["old"] == current[0]
                    current[0] = params["new"]
                return mock.Mock()

        class Driver:
            def __init__(self, auth):
                self.auth = auth

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def verify_connectivity(self):
                if self.auth[1] != current[0]:
                    raise type("AuthError", (Exception,), {})("The client is unauthorized due to authentication failure.")

            def session(self, **kw):
                return Session(True)

        gdb = mock.Mock()
        gdb.driver = lambda uri, auth: Driver(auth)
        return mock.patch.dict(sys.modules, {"neo4j": mock.Mock(GraphDatabase=gdb)}), calls

    def test_rotation_changes_the_database_and_never_prints_a_password(self):
        old = "the-old-database-password-123"
        current = [old]
        patched, calls = self.fake_database(current)
        self.run_cmd("init")
        new = _read(self.path).strip()
        with patched, mock.patch.dict(os.environ, {"NEO4J_OLD_PASS": old}):
            code, said = self.run_cmd("rotate")
        self.assertEqual(code, 0, said)
        self.assertEqual(current[0], new)
        self.assertNotIn(old, said)
        self.assertNotIn(new, said)
        self.assertIn("new password signs in: ok; old password signs in: refused", said)
        alter = [c for c in calls if c[0].startswith("ALTER")]
        self.assertEqual(alter, [("ALTER CURRENT USER SET PASSWORD FROM $old TO $new", ["new", "old"])])   # as parameters, not text

    def test_rotation_with_the_wrong_old_password_changes_nothing(self):
        current = ["the-real-password-1234567890"]
        patched, calls = self.fake_database(current)
        self.run_cmd("init")
        with patched, mock.patch.dict(os.environ, {"NEO4J_OLD_PASS": "a-wrong-guess-123456789012"}):
            code, said = self.run_cmd("rotate")
        self.assertEqual(code, 1)
        self.assertEqual(current[0], "the-real-password-1234567890")
        self.assertFalse([c for c in calls if c[0].startswith("ALTER")])
        self.assertIn("nothing changed", said)

    def test_rotation_refuses_without_an_old_password_or_a_new_one_or_a_weak_one(self):
        patched, calls = self.fake_database(["x" * 30])
        with patched:
            self.assertEqual(self.run_cmd("rotate")[0], 1)                              # no old password given
            with mock.patch.dict(os.environ, {"NEO4J_OLD_PASS": "x" * 30}):
                self.assertEqual(self.run_cmd("rotate")[0], 1)                          # no new password yet
                self.run_cmd("init")
                with open(self.path, "w", encoding="utf-8") as fh:
                    fh.write("short\n")
                os.chmod(self.path, 0o600)
                code, said = self.run_cmd("rotate")
                self.assertEqual(code, 1)
                self.assertIn("too short", said)
        self.assertFalse([c for c in calls if c[0].startswith("ALTER")])


if __name__ == "__main__":
    unittest.main()
