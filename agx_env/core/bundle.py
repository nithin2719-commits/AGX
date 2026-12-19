"""Move your own skills and tool-server (MCP) setup between computers as one JSON file.

Export leaves out every secret value (an MCP server's environment values become empty, only the names stay) and
the "trusted" mark. Import shows what would change first, and only changes anything when told to apply: an
imported MCP server is a command that will run on this computer, so it is shown in full, never marked trusted,
and an existing server or skill of the same name is only replaced when you ask for that."""
from __future__ import annotations

import json
import os
import re
from typing import Any

from agx_env.agents.skillpack import MAX_BYTES, NAME as SKILL_NAME, _front

FORMAT = "agx-bundle/1"
MCP_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,30}$")


def _skills_dir() -> str:
    return os.path.expanduser("~/.agx/skills")


def _mcp_path() -> str:
    import mcpclient
    return mcpclient.CONFIG


def _read_mcp(path: str) -> dict[str, Any]:
    try:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def export_bundle(*, skills_dir: str | None = None, mcp_path: str | None = None) -> dict[str, Any]:
    skills_dir = skills_dir or _skills_dir()
    skills = []
    if os.path.isdir(skills_dir):
        for name in sorted(os.listdir(skills_dir)):
            p = os.path.join(skills_dir, name, "SKILL.md")
            if os.path.isfile(p) and not os.path.islink(p) and SKILL_NAME.match(name):
                with open(p, encoding="utf-8") as fh:
                    text = fh.read(MAX_BYTES + 1)
                if len(text) <= MAX_BYTES:
                    skills.append({"name": name, "text": text})
    servers = {}
    for name, rec in ((_read_mcp(mcp_path or _mcp_path()).get("mcpServers")) or {}).items():
        if isinstance(rec, dict) and rec.get("command"):
            servers[name] = {"command": rec["command"], "args": [str(a) for a in rec.get("args") or []],
                             "env": {k: "" for k in (rec.get("env") or {})}}
    return {"format": FORMAT, "skills": skills, "mcp_servers": servers}


def _check(bundle: Any) -> dict[str, Any]:
    if not isinstance(bundle, dict) or bundle.get("format") != FORMAT:
        raise ValueError("that file is not an AGX bundle")
    return bundle


def preview(bundle: Any, *, skills_dir: str | None = None, mcp_path: str | None = None) -> dict[str, Any]:
    """What importing would do, item by item: add, replace (needs the replace choice), or skip with a reason."""
    b = _check(bundle)
    skills_dir = skills_dir or _skills_dir()
    have_mcp = (_read_mcp(mcp_path or _mcp_path()).get("mcpServers")) or {}
    items = []
    for s in b.get("skills") or []:
        name, text = str(s.get("name", "")), str(s.get("text", ""))
        meta, _ = _front(text)
        if not SKILL_NAME.match(name) or len(text) > MAX_BYTES or not meta.get("description"):
            items.append({"kind": "skill", "name": name[:64], "action": "skip", "why": "not a valid skill"})
        else:
            exists = os.path.exists(os.path.join(skills_dir, name, "SKILL.md"))
            items.append({"kind": "skill", "name": name, "action": "replace" if exists else "add",
                          "detail": meta["description"][:200]})
    for name, rec in (b.get("mcp_servers") or {}).items():
        if not MCP_NAME.match(str(name)) or not isinstance(rec, dict) or not isinstance(rec.get("command"), str) or not rec["command"]:
            items.append({"kind": "mcp", "name": str(name)[:64], "action": "skip", "why": "not a valid server"})
            continue
        line = " ".join([rec["command"], *[str(a) for a in rec.get("args") or []]])
        items.append({"kind": "mcp", "name": name, "action": "replace" if name in have_mcp else "add",
                      "detail": line[:300], "env": sorted((rec.get("env") or {}).keys())})
    return {"items": items}


def apply(bundle: Any, *, replace: bool = False, skills_dir: str | None = None, mcp_path: str | None = None) -> dict[str, Any]:
    """Do what preview said. Items that would replace something are left alone unless replace is true."""
    skills_dir = skills_dir or _skills_dir()
    mcp_path = mcp_path or _mcp_path()
    plan = preview(bundle, skills_dir=skills_dir, mcp_path=mcp_path)
    b = _check(bundle)
    done, left = [], []
    for it in plan["items"]:
        if it["action"] == "skip" or (it["action"] == "replace" and not replace):
            left.append(it["kind"] + ":" + it["name"])
            continue
        if it["kind"] == "skill":
            text = next(s["text"] for s in b["skills"] if s.get("name") == it["name"])
            d = os.path.join(skills_dir, it["name"])
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "SKILL.md"), "w", encoding="utf-8") as fh:
                fh.write(text)
        else:
            raw = _read_mcp(mcp_path)
            rec = b["mcp_servers"][it["name"]]
            mine = ((raw.get("mcpServers") or {}).get(it["name"]) or {}).get("env") or {}
            raw.setdefault("mcpServers", {})[it["name"]] = {       # a replaced server keeps the secrets already set for it
                "command": rec["command"], "args": [str(a) for a in rec.get("args") or []],
                "env": {k: mine.get(k, "") for k in (rec.get("env") or {})}, "trust": False}
            os.makedirs(os.path.dirname(mcp_path), exist_ok=True)
            fd = os.open(mcp_path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(raw, fh, indent=2)
            os.replace(mcp_path + ".tmp", mcp_path)
        done.append(it["kind"] + ":" + it["name"])
    return {"ok": True, "applied": done, "left": left}
