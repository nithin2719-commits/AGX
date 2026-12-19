"""Other command-line coding agents (Claude Code, OpenCode, Aider, Codex, anything) as workers.

You register a command with a {task} place in it; a worker then runs that command in its own copy of the
repository, exactly where an AGX model worker would, and its changes come back as a branch to review.
The command is run without a shell. It is yours: AGX does not check what it does inside its copy (AGX's own
file-tool limits do not apply to another program), but the check for changes to the original repository still does."""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import sys
from typing import Any

from agx_env.core.config import atomic_write_json
from agx_env.core.paths import state_dir

CLI_MAIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cli_worker_main.py")
NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")

# Starting points only. Flags change between versions of these programs: check them against yours.
TEMPLATES = [
    {"name": "claude-code", "command": "claude -p {task}", "note": "Claude Code, one prompt then exit"},
    {"name": "opencode", "command": "opencode run {task}", "note": "OpenCode, one prompt then exit"},
    {"name": "aider", "command": "aider --yes --message {task}", "note": "Aider, one message then exit"},
    {"name": "codex", "command": "codex exec {task}", "note": "Codex CLI, one prompt then exit"},
]


def _path() -> str:
    return os.path.join(state_dir(), "cli-agents.json")


def _load() -> dict[str, dict[str, Any]]:
    try:
        with open(_path(), encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def listing() -> list[dict[str, Any]]:
    """The registered agents, each with whether its program is found on this computer."""
    out = []
    for name, rec in sorted(_load().items()):
        cmd = rec.get("command") or []
        out.append({"name": name, "command": " ".join(shlex.quote(c) for c in cmd),
                    "found": bool(cmd) and shutil.which(cmd[0]) is not None})
    return out


def add(name: str, command: str) -> dict[str, Any]:
    name = str(name or "").strip().lower()
    if not NAME.match(name):
        return {"ok": False, "error": "the name must be lowercase letters, digits, - or _ (up to 32)"}
    try:
        argv = shlex.split(str(command or ""))
    except ValueError as e:
        return {"ok": False, "error": f"cannot read that command: {e}"}
    if not argv:
        return {"ok": False, "error": "give the command to run"}
    if sum(a.count("{task}") for a in argv) != 1:
        return {"ok": False, "error": "the command needs {task} exactly once, where the task text goes"}
    if "{task}" in argv[0]:
        return {"ok": False, "error": "the program name cannot be the task"}
    rows = _load()
    rows[name] = {"command": argv}
    atomic_write_json(_path(), rows, indent=1, private=True)
    return {"ok": True, "name": name, "found": shutil.which(argv[0]) is not None}


def remove(name: str) -> dict[str, Any]:
    rows = _load()
    if name not in rows:
        return {"ok": False, "error": "no such agent"}
    del rows[name]
    atomic_write_json(_path(), rows, indent=1, private=True)
    return {"ok": True}


def argv_for(name: str, task: str) -> list[str]:
    rec = _load().get(name)
    if not rec or not rec.get("command"):
        raise KeyError(name)
    return [a.replace("{task}", task) for a in rec["command"]]


def worker_command(name: str) -> list[str]:
    """What the workers module starts for this agent: the wrapper process, which then runs the agent's command."""
    if name not in _load():
        raise KeyError(name)
    return [sys.executable, CLI_MAIN, name]
