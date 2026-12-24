#!/usr/bin/env python3
"""Make, keep and rotate the Neo4j password without ever printing it.

  neo4j_credential.py status            where the password comes from and whether the file is safe
  neo4j_credential.py init [--force]    make a new random password in the private file
  neo4j_credential.py backup            copy the settings that mention the credential to a private folder
  neo4j_credential.py check             can the app sign in with the configured password?
  neo4j_credential.py rotate            change the running database from the old password to the one in the file

`rotate` takes the old password from the environment (NEO4J_OLD_PASS) so it never appears on a command
line, in a log or in this script. It changes only the database it is pointed at (NEO4J_URI, default
bolt://127.0.0.1:7687). Nothing here starts, stops or edits a service.
"""
from __future__ import annotations

import os
import secrets
import shutil
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from agx_env.core import credentials  # noqa: E402
from agx_env.core.paths import state_dir  # noqa: E402

URI = lambda: os.environ.get("NEO4J_URI", "bolt://127.0.0.1:7687")  # noqa: E731


def _private_dir(path: str) -> None:
    os.makedirs(path, mode=0o700, exist_ok=True)
    if os.name != "nt":
        os.chmod(path, 0o700)


def _write_private(path: str, text: str, exclusive: bool) -> None:
    _private_dir(os.path.dirname(path))
    flags = os.O_WRONLY | os.O_CREAT | (os.O_EXCL if exclusive else os.O_TRUNC)
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
    if os.name != "nt":
        os.chmod(path, 0o600)


def cmd_status() -> int:
    path = credentials.password_path()
    if os.environ.get("NEO4J_PASS", "").strip():
        print("password: from the NEO4J_PASS environment variable")
        return 0
    if not os.path.isfile(path):
        print(f"password: not configured (expected in {path})")
        return 1
    value, why = credentials.neo4j_password()
    if value is None:
        print(f"password: {why}")
        return 1
    print(f"password: in {path}, private, {'long enough' if len(value) >= credentials.MIN_LENGTH else 'TOO SHORT'}")
    return 0 if len(value) >= credentials.MIN_LENGTH else 1


def cmd_init(force: bool) -> int:
    path = credentials.password_path()
    if os.path.exists(path) and not force:
        print(f"{path} already exists; not replacing it (use --force, after backup)")
        return 1
    _write_private(path, secrets.token_urlsafe(32) + "\n", exclusive=not force and not os.path.exists(path))
    print(f"new password written to {path} (mode 600)")
    return 0


def cmd_backup() -> int:
    dest = os.path.join(state_dir(), "backups", "neo4j-" + time.strftime("%Y%m%d-%H%M%S", time.gmtime()))
    _private_dir(dest)
    kept = []
    for src in (os.path.join(ROOT, "crew", "graph", "docker-compose.yml"), credentials.password_path()):
        if os.path.isfile(src):
            to = os.path.join(dest, os.path.basename(src))
            shutil.copy2(src, to)
            if os.name != "nt":
                os.chmod(to, 0o600)
            kept.append(os.path.basename(src))
    print(f"backed up {', '.join(kept) or 'nothing (no files found)'} to {dest} (private)")
    return 0


def _driver(auth):
    try:
        from neo4j import GraphDatabase
    except ImportError:
        print("the neo4j Python driver is not installed")
        raise SystemExit(2)
    return GraphDatabase.driver(URI(), auth=auth)


def _signs_in(auth) -> str:
    """'ok', 'refused' (wrong credentials) or 'unreachable'."""
    try:
        with _driver(auth) as d:
            d.verify_connectivity()
            with d.session() as s:
                s.run("RETURN 1").consume()
        return "ok"
    except SystemExit:
        raise
    except Exception as e:
        return "refused" if "authentication" in type(e).__name__.lower() or "unauthorized" in str(e).lower() else "unreachable"


def cmd_check() -> int:
    auth, why = credentials.neo4j_auth()
    if auth is None:
        print(why)
        return 1
    state = _signs_in(auth)
    print(f"sign-in with the configured password: {state}")
    return 0 if state == "ok" else 1


def cmd_rotate() -> int:
    old = os.environ.get("NEO4J_OLD_PASS", "")
    new, why = credentials.neo4j_password()
    if not old:
        print("set NEO4J_OLD_PASS in the environment to the password the database has now")
        return 1
    if new is None:
        print(why)
        return 1
    if len(new) < credentials.MIN_LENGTH:
        print("the new password is too short; make one with: init --force")
        return 1
    if new == old:
        print("the new password is the same as the old one; make a new one with: init --force")
        return 1
    user = os.environ.get("NEO4J_USER", "neo4j")
    cmd_backup()
    if _signs_in((user, old)) != "ok":
        print("the old password does not sign in (wrong password, or the database is not reachable); nothing changed")
        return 1
    with _driver((user, old)) as d:
        with d.session(database="system") as s:
            s.run("ALTER CURRENT USER SET PASSWORD FROM $old TO $new", old=old, new=new).consume()
    new_ok, old_ok = _signs_in((user, new)), _signs_in((user, old))
    print(f"after the change: new password signs in: {new_ok}; old password signs in: {old_ok}")
    return 0 if (new_ok == "ok" and old_ok != "ok") else 1


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else ""
    if cmd == "status":
        return cmd_status()
    if cmd == "init":
        return cmd_init("--force" in argv)
    if cmd == "backup":
        return cmd_backup()
    if cmd == "check":
        return cmd_check()
    if cmd == "rotate":
        return cmd_rotate()
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
