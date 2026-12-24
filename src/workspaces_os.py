#!/usr/bin/env python3
"""AGX 2.0 Dedicated Workspaces (Development, Research, Cybersecurity/Forensics, System, Personal)."""
import base64
import codecs
from collections import Counter
import hashlib
import json
import math
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import time
import urllib.parse

import agent
import fileanalyze
import hud
import memory_os
import proactive
import providers
import repomap
import routines
import security
import watchers

from agx_env.core.paths import home as _agx_home

BASE = _agx_home()


def _state_dir():
    d = os.environ.get("AGX_STATE_DIR") or os.path.join(BASE, "state")
    os.makedirs(d, exist_ok=True)
    return d


# ================================================================== A. DEVELOPMENT WORKSPACE
def _resolve_repo(path=None, project=None):
    if project:
        p = agent.get_project(project) if hasattr(agent, "get_project") else None
        if isinstance(p, dict) and p.get("path") and os.path.isdir(p["path"]):
            return p["path"]
        cand = os.path.join(agent.PROJECTS, re.sub(r"[^a-z0-9_-]", "", project.lower()), "files")
        if os.path.isdir(cand):
            return cand
    cand = os.path.abspath(os.path.expanduser(path)) if path else BASE
    return cand if os.path.isdir(cand) else BASE


def dev_overview(path=None, project=None):
    """Git status/branch/log, repo map summary, and test runner detection for Dev workspace."""
    root = _resolve_repo(path=path, project=project)
    # .git is a directory in a plain clone but a file in a worktree or a submodule: both are git
    git_info = {"is_git": os.path.exists(os.path.join(root, ".git"))}
    if git_info["is_git"]:
        def g(*args):
            try:
                return subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, timeout=3).stdout.strip()
            except Exception:
                return ""
        git_info["branch"] = g("rev-parse", "--abbrev-ref", "HEAD")
        git_info["dirty_files"] = [l for l in g("status", "--short").splitlines() if l.strip()][:50]
        git_info["recent_commits"] = g("log", "-n", "6", "--oneline").splitlines()

    rmap = {}
    try:
        rmap = repomap.repo_map(root)
    except Exception:
        pass

    runners = []
    if os.path.isdir(os.path.join(root, "tests")) or any(f.endswith(".py") for f in os.listdir(root)):
        runners.append("python3 -m pytest -q")
    if os.path.isfile(os.path.join(root, "package.json")):
        runners.append("npm test")
    if os.path.isfile(os.path.join(root, "Cargo.toml")):
        runners.append("cargo test")

    return {
        "ok": True,
        "workspace": "dev",
        "root": root,
        "git": git_info,
        "files_count": rmap.get("files", 0),
        "repo_map_preview": (rmap.get("map") or "")[:3000],
        "test_runners": runners,
    }


def dev_run_tests(path=None, project=None, sandbox=True, approved=False):
    """Execute detected test suite (requires explicit approval)."""
    if not approved:
        return {"ok": False, "error": "explicit approval required to execute tests"}
    ov = dev_overview(path=path, project=project)
    root = ov["root"]
    cmd = (ov.get("test_runners") or ["python3 -m pytest -q"])[0]
    # The caller's explicit approval stands in for the yes/no; the central policy still decides
    # (dangerous-command rules, unknown-tool deny) and records the decision in the audit log.
    ok_pol, why_pol = security.check_tool_policy("run_command", {"command": cmd},
                                                 approve=lambda *_: True, actor="workspace.dev")
    if not ok_pol:
        return {"ok": False, "command": cmd, "error": f"policy denied: {why_pol}"}
    res = agent.run_command(cmd, root=root, timeout=90, sandbox=bool(sandbox))
    security.audit_event("dev_tests", {"root": root, "cmd": cmd, "exit": res.get("exit")}, ok=(res.get("exit") == 0), actor="workspace.dev")
    return {"ok": res.get("exit") == 0, "command": cmd, **res}


# ================================================================== B. RESEARCH WORKSPACE
def _research_file():
    d = os.path.join(_state_dir(), "research")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "notes.json")


def research_notes(action="list", title="", url="", summary="", tags=None, note_id=""):
    path = _research_file()
    try:
        with open(path, encoding="utf-8") as rf:
            rows = json.load(rf)
        if not isinstance(rows, list):
            rows = []
    except (OSError, ValueError):
        rows = []
    if action == "add":
        item = {
            "id": f"res_{int(time.time() * 1000)}_{os.urandom(2).hex()}",
            "title": security.redact_secrets((title or url or "Research Note")[:140]),
            "url": str(url or "")[:400],
            "summary": security.redact_secrets((summary or "")[:3000]),
            "tags": [str(t)[:24] for t in (tags or [])][:10],
            "created_at": time.time(),
        }
        rows.insert(0, item)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(rows[:200], f, indent=2)
        memory_os.add_memory(f"Research note: {item['title']} - {item['summary'][:180]}", scope="project", subject="research", tags=item["tags"])
        return {"ok": True, "item": item, "count": len(rows)}
    if action == "delete" and note_id:
        rows = [r for r in rows if r.get("id") != note_id]
        with open(path, "w", encoding="utf-8") as f:
            json.dump(rows, f, indent=2)
        return {"ok": True, "count": len(rows)}
    return {"ok": True, "notes": rows[:50], "count": len(rows)}


def research_fetch_source(url):
    """Fetch and scan a source URL safely with structured metadata & injection defense."""
    res = agent.read_url(url)
    if res.get("error"):
        return {"ok": False, **res}
    return {"ok": True, "url": url, "title": res.get("title") or url,
            "excerpt": (res.get("text") or "")[:3500], "raw_keys": list(res.keys())}


def research_generate_report(title, items):
    """Format compared sources/notes cleanly into downloadable Markdown with citations."""
    lines = [f"# {title or 'AGX Research Report'}", f"_Generated {time.strftime('%Y-%m-%d %H:%M')}_", ""]
    refs = []
    for idx, it in enumerate(items or [], 1):
        nm = it.get("title") or f"Source {idx}"
        u = it.get("url") or ""
        sm = it.get("summary") or it.get("excerpt") or ""
        lines.append(f"## {idx}. {nm}")
        if u:
            lines.append(f"- Source: {u}")
            refs.append(f"[{idx}] {nm}: {u}")
        lines.append("")
        lines.append(sm[:2000])
        lines.append("")
    if refs:
        lines.append("## References")
        lines.extend(refs)
    md = "\n".join(lines)
    d = os.path.join(_state_dir(), "research")
    os.makedirs(d, exist_ok=True)
    slug = re.sub(r"[^a-z0-9_-]", "_", (title or "report").lower()).strip("_") or "report"
    out_file = os.path.join(d, f"{slug}.md")
    with open(out_file, "w", encoding="utf-8") as f:
        f.write(md)
    return {"ok": True, "path": out_file, "markdown": md}


# ================================================================== C. CYBERSECURITY WORKSPACE
_HASH_PATTERNS = [
    (re.compile(r"^[a-fA-F0-9]{32}$"), ["MD5", "NTLM"]),
    (re.compile(r"^[a-fA-F0-9]{40}$"), ["SHA-1", "RIPEMD-160"]),
    (re.compile(r"^[a-fA-F0-9]{64}$"), ["SHA-256", "SHA3-256"]),
    (re.compile(r"^[a-fA-F0-9]{128}$"), ["SHA-512", "Whirlpool"]),
    (re.compile(r"^\$2[aby]\$\d{2}\$"), ["bcrypt"]),
    (re.compile(r"^\$6\$"), ["sha512crypt (Linux shadow)"]),
    (re.compile(r"^[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+$"), ["JWT token"]),
]


def cyber_hash(value, is_file=False):
    """Compute cryptographic digests OR identify the format of an unknown hash/token string."""
    if is_file:
        p = os.path.abspath(os.path.expanduser(value or ""))
        if not os.path.isfile(p):
            return {"ok": False, "error": "file not found"}
        with open(p, "rb") as hf:
            data = hf.read(20_000_000)
    else:
        raw = (value or "").strip()
        guesses = []
        for pat, names in _HASH_PATTERNS:
            if pat.match(raw):
                guesses.extend(names)
        data = (value or "").encode("utf-8", "replace")
        return {
            "ok": True,
            "mode": "string",
            "identified_as": guesses or ["raw string / unknown format"],
            "md5": hashlib.md5(data).hexdigest(),
            "sha1": hashlib.sha1(data).hexdigest(),
            "sha256": hashlib.sha256(data).hexdigest(),
            "sha512": hashlib.sha512(data).hexdigest(),
        }
    return {
        "ok": True,
        "mode": "file",
        "path": value,
        "size": len(data),
        "md5": hashlib.md5(data).hexdigest(),
        "sha1": hashlib.sha1(data).hexdigest(),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def cyber_encode(text, op="b64d"):
    """Offline encoding/decoding workbench + CyberChef recipe URL generator."""
    src = text or ""
    op_l = (op or "b64d").strip().lower()
    res = ""
    try:
        if op_l == "b64e":
            res = base64.b64encode(src.encode("utf-8")).decode("ascii")
        elif op_l == "b64d":
            padded = src.strip() + "=" * ((4 - len(src.strip()) % 4) % 4)
            res = base64.b64decode(padded, validate=False).decode("utf-8", "replace")
        elif op_l == "hexe":
            res = src.encode("utf-8").hex()
        elif op_l == "hexd":
            res = bytes.fromhex(re.sub(r"\s+", "", src)).decode("utf-8", "replace")
        elif op_l == "urle":
            res = urllib.parse.quote(src, safe="")
        elif op_l == "urld":
            res = urllib.parse.unquote(src)
        elif op_l == "rot13":
            res = codecs.decode(src, "rot_13")
        elif op_l.startswith("xor:"):
            key = op_l.split(":", 1)[1].encode("utf-8") or b"\x00"
            raw = src.encode("latin-1", "replace")
            out = bytes(b ^ key[i % len(key)] for i, b in enumerate(raw))
            res = out.decode("utf-8", "replace")
        elif op_l == "jwt":
            parts = src.strip().split(".")
            if len(parts) < 2:
                return {"ok": False, "error": "not a JWT (need header.payload)"}
            def _dec(p):
                p += "=" * ((4 - len(p) % 4) % 4)
                return json.loads(base64.urlsafe_b64decode(p).decode("utf-8", "replace"))
            res = json.dumps({"header": _dec(parts[0]), "payload": _dec(parts[1])}, indent=2)
        else:
            return {"ok": False, "error": f"unknown op '{op}'"}
    except Exception as e:
        return {"ok": False, "error": str(e)}

    chef_b64 = base64.b64encode(src[:1500].encode("utf-8")).decode("ascii")
    chef_url = f"https://gchq.github.io/CyberChef/#input={urllib.parse.quote(chef_b64)}"
    return {"ok": True, "op": op_l, "output": res, "cyberchef_url": chef_url}


def _shannon_entropy(data):
    if not data:
        return 0.0
    counts = Counter(data)
    n = len(data)
    return round(-sum((c / n) * math.log2(c / n) for c in counts.values()), 3)


def _pcap_summary(data):
    """Zero-dependency offline PCAP parser + optional tshark enrichment."""
    if len(data) < 24:
        return None
    magic = data[:4]
    if magic in (b"\xd4\xc3\xb2\xa1", b"\x4d\x3c\xb2\xa1"):
        endian = "<"
    elif magic in (b"\xa1\xb2\xc3\xd4", b"\xa1\xb2\x3c\x4d"):
        endian = ">"
    else:
        return None
    ver_maj, ver_min, _, _, snaplen, linktype = struct.unpack(endian + "HHiiii", data[4:24])
    off, pkt_count, sizes = 24, 0, []
    while off + 16 <= len(data) and pkt_count < 20000:
        _ts_s, _ts_us, incl_len, _orig_len = struct.unpack(endian + "IIII", data[off:off + 16])
        off += 16
        if incl_len > snaplen + 65536 or off + incl_len > len(data):
            break
        sizes.append(incl_len)
        off += incl_len
        pkt_count += 1
    return {
        "format": "libpcap",
        "version": f"{ver_maj}.{ver_min}",
        "snaplen": snaplen,
        "linktype": linktype,
        "packets": pkt_count,
        "total_bytes": sum(sizes),
    }


def cyber_inspect_artifact(path):
    """Authorized forensics/metadata/PCAP/strings/hash inspection of a local file (read-only)."""
    p = os.path.abspath(os.path.expanduser(path or ""))
    if not os.path.isfile(p):
        return {"ok": False, "error": "artifact file not found"}
    with open(p, "rb") as af:
        data = af.read(10_000_000)
    pcap = _pcap_summary(data)
    strings = re.findall(rb"[\x20-\x7e]{6,120}", data[:500_000])
    exif_out = ""
    if shutil.which("exiftool"):
        try:
            exif_out = subprocess.run(["exiftool", p], capture_output=True, text=True, timeout=4).stdout[:2500]
        except Exception:
            pass
    tshark_out = ""
    if pcap and shutil.which("tshark"):
        try:
            tshark_out = subprocess.run(["tshark", "-r", p, "-c", "20"], capture_output=True, text=True, timeout=5).stdout[:2500]
        except Exception:
            pass
    analyzed, kind = fileanalyze.analyze_file(p)
    return {
        "ok": True,
        "path": p,
        "size": len(data),
        "kind": kind,
        "entropy": _shannon_entropy(data[:500_000]),
        "magic_hex": data[:16].hex(),
        "sha256": hashlib.sha256(data).hexdigest(),
        "pcap": pcap,
        "tshark": tshark_out,
        "exiftool": exif_out,
        "strings_sample": [s.decode("ascii", "replace") for s in strings[:25]],
        "text_preview": analyzed[:2000] if kind != "binary" else "",
    }


def cyber_analyze_logs(text_or_path, limit=40):
    """Extract error patterns, HTTP statuses, auth failures, and IP frequencies from logs."""
    raw = text_or_path or ""
    if len(raw) < 260 and os.path.isfile(os.path.expanduser(raw)):
        with open(os.path.expanduser(raw), encoding="utf-8", errors="replace") as lf:
            raw = lf.read(1_000_000)
    lines = raw.splitlines()
    errs = [l[:220] for l in lines if re.search(r"\b(error|fail|denied|unauthorized|exception|traceback|invalid|40[134]|50\d)\b", l, re.I)]
    ips = Counter(re.findall(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", raw))
    statuses = Counter(re.findall(r'"\s+([1-5]\d\d)\s+\d+', raw))
    return {
        "ok": True,
        "total_lines": len(lines),
        "error_lines": len(errs),
        "top_ips": ips.most_common(10),
        "http_statuses": dict(statuses.most_common(10)),
        "sample_errors": errs[:limit],
    }


def cyber_challenges(action="list", cid="", name="", category="misc", status="open", notes=""):
    d = os.path.join(_state_dir(), "cyber")
    os.makedirs(d, exist_ok=True)
    fp = os.path.join(d, "challenges.json")
    try:
        with open(fp, encoding="utf-8") as cf:
            rows = json.load(cf)
        if not isinstance(rows, list):
            rows = []
    except (OSError, ValueError):
        rows = []
    if action == "add":
        item = {
            "id": f"ctf_{int(time.time() * 1000)}_{os.urandom(2).hex()}",
            "name": (name or "Challenge")[:120],
            "category": (category or "misc").lower()[:30],
            "status": (status or "open").lower()[:24],
            "notes": security.redact_secrets((notes or "")[:3000]),
            "updated_at": time.time(),
        }
        rows.insert(0, item)
        with open(fp, "w", encoding="utf-8") as f:
            json.dump(rows[:200], f, indent=2)
        return {"ok": True, "item": item, "challenges": rows}
    if action == "update" and cid:
        for r in rows:
            if r.get("id") == cid:
                if status:
                    r["status"] = status.lower()[:24]
                if notes:
                    r["notes"] = security.redact_secrets(notes[:3000])
                r["updated_at"] = time.time()
        with open(fp, "w", encoding="utf-8") as f:
            json.dump(rows, f, indent=2)
        return {"ok": True, "challenges": rows}
    if action == "delete" and cid:
        rows = [r for r in rows if r.get("id") != cid]
        with open(fp, "w", encoding="utf-8") as f:
            json.dump(rows, f, indent=2)
        return {"ok": True, "challenges": rows}
    return {"ok": True, "challenges": rows}


# ================================================================== D. SYSTEM WORKSPACE
def system_overview():
    """Cross-platform GPU, CPU/RAM/disk/network/processes/services overview."""
    from agx_env.platforms import system as _plat_sys
    sy = hud._sys_metrics()
    gpu = providers.gpu_stats()
    procs = []
    if shutil.which("ps") and sys.platform != "win32":
        try:
            out = subprocess.run(["ps", "-eo", "pid,comm,%cpu,%mem", "--sort=-%cpu"], capture_output=True, text=True, timeout=2).stdout
            for line in out.splitlines()[1:11]:
                parts = line.split(None, 3)
                if len(parts) == 4:
                    procs.append({"pid": int(parts[0]), "name": parts[1], "cpu": float(parts[2]), "mem": float(parts[3])})
        except Exception:
            pass
    if not procs:
        procs = _plat_sys.top_processes(limit=10)
    services = []
    if sys.platform.startswith("linux") and shutil.which("systemctl"):
        try:
            out = subprocess.run(
                ["systemctl", "--user", "--no-pager", "--no-legend", "--plain", "list-units", "--type=service", "--state=running,failed"],
                capture_output=True, text=True, timeout=3,
            ).stdout
            for line in out.splitlines()[:20]:
                parts = line.split(None, 4)
                if len(parts) >= 4:
                    services.append({"unit": parts[0], "active": parts[2], "sub": parts[3], "desc": parts[4] if len(parts) > 4 else ""})
        except Exception:
            pass
    net = []
    if sys.platform.startswith("linux") and shutil.which("ip"):
        try:
            out = subprocess.run(["ip", "-brief", "addr"], capture_output=True, text=True, timeout=2).stdout
            for line in out.splitlines():
                parts = line.split()
                if parts and parts[0] != "lo":
                    net.append({"iface": parts[0], "state": parts[1] if len(parts) > 1 else "", "addrs": parts[2:]})
        except Exception:
            pass
    if not net:
        net = _plat_sys.network_interfaces()
    h = hud.snapshot()
    return {
        "ok": True,
        "workspace": "system",
        "system": sy,
        "gpu": gpu,
        "network": net,
        "processes": procs,
        "services": services,
        "hyprland": h.get("hyprland"),
        "chrome_ext": h.get("chrome_ext"),
        "runtimes": h.get("runtimes"),
    }


# ================================================================== E. PERSONAL WORKSPACE
def _personal_file():
    return os.path.join(_state_dir(), "personal.json")


def _load_personal():
    default = {"tasks": [], "notes": [], "preferences": {}}
    try:
        with open(_personal_file(), encoding="utf-8") as pf:
            d = json.load(pf)
        if isinstance(d, dict):
            default.update(d)
    except (OSError, ValueError):
        pass
    return default


def _save_personal(data):
    p = _personal_file()
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, p)


def personal_overview():
    d = _load_personal()
    pro = proactive.scan(personal_tasks=d["tasks"])
    return {
        "ok": True,
        "workspace": "personal",
        "tasks": d["tasks"],
        "notes": d["notes"],
        "preferences": memory_os.list_memories(scope="preference", limit=25),
        "routines": routines.list_all(),
        "watchers": watchers.list_all(),
        "notifications": pro.get("suggestions", []),
        "projects": agent.list_projects() if hasattr(agent, "list_projects") else [],
    }


def personal_task(action="add", title="", due_at=None, task_id=""):
    d = _load_personal()
    if action == "add" and (title or "").strip():
        t = {
            "id": f"t_{int(time.time() * 1000)}_{os.urandom(2).hex()}",
            "title": security.redact_secrets(title.strip()[:200]),
            "status": "pending",
            "due_at": float(due_at) if due_at else None,
            "created_at": time.time(),
        }
        d["tasks"].insert(0, t)
        _save_personal(d)
        return {"ok": True, "task": t, "tasks": d["tasks"]}
    if action == "toggle" and task_id:
        for t in d["tasks"]:
            if t.get("id") == task_id:
                t["status"] = "pending" if t.get("status") == "done" else "done"
        _save_personal(d)
        return {"ok": True, "tasks": d["tasks"]}
    if action == "delete" and task_id:
        d["tasks"] = [t for t in d["tasks"] if t.get("id") != task_id]
        _save_personal(d)
        return {"ok": True, "tasks": d["tasks"]}
    return {"ok": False, "error": "invalid personal task operation"}


def personal_note(action="add", text="", note_id=""):
    d = _load_personal()
    if action == "add" and (text or "").strip():
        n = {"id": f"n_{int(time.time() * 1000)}_{os.urandom(2).hex()}",
             "text": security.redact_secrets(text.strip()[:2000]), "created_at": time.time()}
        d["notes"].insert(0, n)
        _save_personal(d)
        memory_os.add_memory(n["text"][:400], scope="note", subject="personal")
        return {"ok": True, "note": n, "notes": d["notes"]}
    if action == "delete" and note_id:
        d["notes"] = [n for n in d["notes"] if n.get("id") != note_id]
        _save_personal(d)
        return {"ok": True, "notes": d["notes"]}
    return {"ok": False, "error": "invalid personal note operation"}
