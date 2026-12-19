"""Where AGX finds the Neo4j password. Never in source: an environment variable, or a private file.

    NEO4J_PASS        the password itself (a service manager or a shell may set it)
    NEO4J_PASS_FILE   a file holding it; default <state>/neo4j.pass

The file must not be readable by other users (mode 0600, in a 0700 folder): a file that is
refuses to be used, and the message says how to fix it. The value is never put in a message.
"""

from __future__ import annotations

import os

from agx_env.core.paths import state_dir

MIN_LENGTH = 24


def password_path(base: str | None = None) -> str:
    return os.environ.get("NEO4J_PASS_FILE", "").strip() or os.path.join(state_dir(base), "neo4j.pass")


def _too_open(path: str) -> str:
    if os.name == "nt":
        return ""
    try:
        if os.stat(path).st_mode & 0o077:
            return f"{path} can be read by other users; run: chmod 600 {path}"
    except OSError as e:
        return f"{path} cannot be read ({e.strerror or type(e).__name__})"
    return ""


def neo4j_password(base: str | None = None) -> tuple[str | None, str]:
    """(password, "") when there is one to use, else (None, why). `why` never contains the password."""
    value = os.environ.get("NEO4J_PASS", "").strip()
    if value:
        return value, ""
    path = password_path(base)
    if not os.path.isfile(path):
        return None, "no Neo4j password is configured; run: python3 scripts/neo4j_credential.py init"
    problem = _too_open(path)
    if problem:
        return None, problem
    try:
        with open(path, encoding="utf-8") as fh:
            value = fh.read().strip()
    except OSError as e:
        return None, f"{path} cannot be read ({e.strerror or type(e).__name__})"
    return (value, "") if value else (None, f"{path} is empty")


def neo4j_auth(base: str | None = None) -> tuple[tuple[str, str] | None, str]:
    """((user, password), "") for the driver, or (None, why)."""
    password, why = neo4j_password(base)
    if password is None:
        return None, why
    return (os.environ.get("NEO4J_USER", "neo4j"), password), ""
