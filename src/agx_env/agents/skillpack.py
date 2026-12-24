"""Install skills from a folder of Markdown skills (the layout wshobson/agents and many others use:
<plugin>/skills/<name>/SKILL.md) into ~/.agx/skills, for `use_skill`.

You choose which ones; nothing is fetched from the network here (clone the repository yourself). Each installed
skill says where it came from, and the source's copyright and licence text is kept in THIRD_PARTY_NOTICES.md next
to them, which the MIT licence asks for. Only SKILL.md is copied: a skill's `references/` files are not."""
from __future__ import annotations

import os
import re
from typing import Any

MAX_BYTES = 60_000
NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")


def default_dest() -> str:
    return os.path.expanduser("~/.agx/skills")


def _front(text: str) -> tuple[dict[str, str], str]:
    m = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n?(.*)$", text, re.S)
    if not m:
        return {}, text
    meta: dict[str, str] = {}
    for line in m.group(1).splitlines():
        if re.match(r"^[A-Za-z][\w-]*:", line):
            k, _, v = line.partition(":")
            meta[k.strip()] = v.strip().strip("\"'")
    return meta, m.group(2)


def scan(source: str) -> list[dict[str, Any]]:
    """Every skill found under a folder, whatever its depth up to <plugin>/skills/<name>/SKILL.md."""
    root = os.path.realpath(os.path.expanduser(source))
    if not os.path.isdir(root):
        return []
    found = []
    for dirpath, dirnames, files in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in (".git", "node_modules")]
        depth = os.path.relpath(dirpath, root).count(os.sep)
        if depth > 4:
            dirnames[:] = []
        if "SKILL.md" in files and os.path.basename(os.path.dirname(dirpath)) == "skills":
            p = os.path.join(dirpath, "SKILL.md")
            if os.path.islink(p):                                  # a link could point at any file on this computer
                continue
            try:
                with open(p, encoding="utf-8") as fh:
                    text = fh.read(MAX_BYTES + 1)
            except (OSError, UnicodeDecodeError):
                continue
            meta, _ = _front(text)
            name = (meta.get("name") or os.path.basename(dirpath)).strip().lower()
            found.append({"name": name, "description": meta.get("description", "")[:300], "path": p,
                          "plugin": os.path.basename(os.path.dirname(os.path.dirname(dirpath))), "size": len(text),
                          "ok": bool(NAME.match(name)) and len(text) <= MAX_BYTES and bool(meta.get("description"))})
    return sorted(found, key=lambda s: (s["plugin"], s["name"]))


def _notice(source: str) -> str:
    for n in ("LICENSE", "LICENSE.md", "LICENSE.txt", "COPYING"):
        p = os.path.join(source, n)
        if os.path.isfile(p):
            with open(p, encoding="utf-8", errors="replace") as fh:
                return fh.read().strip()
    return ""


def install(source: str, names: list[str], *, dest: str | None = None, origin: str = "", force: bool = False) -> dict[str, Any]:
    """Copy the named skills. Existing skills of the same name are kept unless force."""
    root = os.path.realpath(os.path.expanduser(source))
    dest = os.path.realpath(dest or default_dest())
    licence = _notice(root)
    if not licence:
        return {"ok": False, "error": "that folder has no LICENSE file, so there is nothing to say the skills may be copied"}
    avail = {s["name"]: s for s in scan(root)}
    done, kept, bad = [], [], []
    for n in names:
        s = avail.get(str(n).strip().lower())
        if not s or not s["ok"]:
            bad.append(n)
            continue
        target = os.path.join(dest, s["name"], "SKILL.md")
        if os.path.exists(target) and not force:
            kept.append(s["name"])
            continue
        with open(s["path"], encoding="utf-8") as fh:
            meta, body = _front(fh.read())
        label = origin or os.path.basename(root)
        desc = re.sub(r"\s+", " ", meta.get("description", ""))
        head = (f"---\nname: {s['name']}\ndescription: {desc}\n"
                f"source: {label} ({s['plugin']}), see THIRD_PARTY_NOTICES.md\n---\n")
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w", encoding="utf-8") as fh:
            fh.write(head + body.lstrip("\n"))
        done.append(s["name"])
    if done:
        notices = os.path.join(dest, "THIRD_PARTY_NOTICES.md")
        marker = f"## {origin or os.path.basename(root)}"
        have = open(notices, encoding="utf-8").read() if os.path.isfile(notices) else ""
        if marker not in have:
            with open(notices, "a", encoding="utf-8") as fh:
                fh.write(f"{marker}\n\nSkills installed from this project keep its licence:\n\n{licence}\n\n")
    return {"ok": True, "installed": done, "kept": kept, "refused": bad, "dest": dest}
