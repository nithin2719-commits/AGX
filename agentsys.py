#!/usr/bin/env python3
"""AGX 2.0 Specialist Multi-Agent Ecosystem (12 templates, dynamic agents, messaging, permissions, telemetry)."""
import json
import os
import re
import threading
import time

import memory_os
import providers
import security

BASE = os.path.dirname(os.path.abspath(__file__))
_LOCK = threading.Lock()

TEMPLATES = {
    "research": {
        "title": "Research Analyst",
        "description": "Web research, source comparison, paper & repository investigation, citations.",
        "default_profile": "balanced",
        "workspaces": ["research", "dev"],
        "tools": ["web_search", "read_url", "knowledge_search", "trend_watch", "search_chats"],
        "allow_write": False,
        "allow_exec": False,
        "prompt": "You are the Research Analyst. Gather verifiable sources, compare claims, cite URLs/paths accurately, and highlight gaps.",
    },
    "coding": {
        "title": "Software Engineer",
        "description": "Code generation, refactoring, architecture edits inside authorized repos.",
        "default_profile": "coding",
        "workspaces": ["dev"],
        "tools": ["repo_map", "list_files", "read_file", "search_files", "find_files", "edit_file", "write_file", "make_dir", "knowledge_search"],
        "allow_write": True,
        "allow_exec": False,
        "prompt": "You are the Coding Specialist. Write minimal, modular, well-tested code respecting existing repository conventions.",
    },
    "debugging": {
        "title": "Debugging Specialist",
        "description": "Root-cause localization, stack trace analysis, regression isolation, verification.",
        "default_profile": "coding",
        "workspaces": ["dev", "system"],
        "tools": ["read_file", "search_files", "find_files", "repo_map", "run_command", "run_code"],
        "allow_write": True,
        "allow_exec": True,
        "prompt": "You are the Debugging Specialist. Reproduce issues from logs/tests, pinpoint root causes with evidence, and verify fixes.",
    },
    "code_review": {
        "title": "Code Reviewer",
        "description": "Read-only audit of diffs, bugs, security issues, modularity, and test coverage.",
        "default_profile": "reasoning",
        "workspaces": ["dev", "cyber"],
        "tools": ["read_file", "search_files", "find_files", "repo_map", "knowledge_search"],
        "allow_write": False,
        "allow_exec": False,
        "prompt": "You are the Code Reviewer. Audit logic correctness, edge cases, duplication, and security boundaries strictly without guessing.",
    },
    "linux_admin": {
        "title": "Linux Systems Admin",
        "description": "Arch Linux, Hyprland, systemd user services, processes, disk, and GPU diagnostics.",
        "default_profile": "fast",
        "workspaces": ["system"],
        "tools": ["computer", "run_command", "read_file", "search_files"],
        "allow_write": False,
        "allow_exec": True,
        "prompt": "You are the Linux Admin on Arch + Hyprland. Prefer safe read-only inspection first; never bypass command approval.",
    },
    "cyber_learning": {
        "title": "Cybersecurity Tutor & Lab Guide",
        "description": "Defensive/offensive concepts, lab setup guidance, vulnerability mechanics (authorized use only).",
        "default_profile": "local",
        "workspaces": ["cyber", "research"],
        "tools": ["knowledge_search", "read_file", "web_search", "read_url"],
        "allow_write": False,
        "allow_exec": False,
        "prompt": "You are the Cybersecurity Learning Specialist. Teach defensive hardening and authorized lab methodologies clearly.",
    },
    "ctf_analysis": {
        "title": "CTF Analyst",
        "description": "Authorized CTF challenge triage across crypto, rev, pwn, web, forensics, and scripting.",
        "default_profile": "local",
        "workspaces": ["cyber"],
        "tools": ["list_files", "read_file", "search_files", "find_files", "run_code", "run_command"],
        "allow_write": True,
        "allow_exec": True,
        "prompt": "You are the CTF Analyst. Form falsifiable hypotheses from evidence in challenge artifacts and solve methodically inside authorized scope.",
    },
    "forensics": {
        "title": "Digital Forensics Investigator",
        "description": "File metadata, binary inspection, log correlation, PCAP & timeline analysis.",
        "default_profile": "local",
        "workspaces": ["cyber", "system"],
        "tools": ["list_files", "read_file", "search_files", "run_command", "run_code"],
        "allow_write": False,
        "allow_exec": True,
        "prompt": "You are the Forensics Investigator. Preserve artifact integrity (read-only analysis first) and cite hashes, offsets, and timestamps.",
    },
    "osint": {
        "title": "OSINT Investigator",
        "description": "Public repository, feed, domain/entity open-source footprint correlation.",
        "default_profile": "research" if False else "balanced",
        "workspaces": ["cyber", "research"],
        "tools": ["web_search", "read_url", "trend_watch", "knowledge_search"],
        "allow_write": False,
        "allow_exec": False,
        "prompt": "You are the OSINT Investigator. Correlate only public open-source references accurately and report provenance links.",
    },
    "documentation": {
        "title": "Documentation Engineer",
        "description": "README updates, architecture specs, API docs, changelog summaries.",
        "default_profile": "fast",
        "workspaces": ["dev", "research", "personal"],
        "tools": ["read_file", "repo_map", "list_files", "write_file", "edit_file"],
        "allow_write": True,
        "allow_exec": False,
        "prompt": "You are the Documentation Specialist. Keep docs accurate to observed code symbols, commands, and paths.",
    },
    "data_analysis": {
        "title": "Data Analyst",
        "description": "CSV, JSON, log metrics, statistical summaries, and structured reports.",
        "default_profile": "coding",
        "workspaces": ["dev", "research", "system"],
        "tools": ["read_file", "search_files", "run_code", "knowledge_search"],
        "allow_write": False,
        "allow_exec": True,
        "prompt": "You are the Data Analyst. Compute exact counts, percentiles, and trends via sandboxed scripts without estimating numbers.",
    },
    "project_management": {
        "title": "Project Coordinator",
        "description": "Milestone planning, dependency ordering, task checklists, blockers, and digests.",
        "default_profile": "reasoning",
        "workspaces": ["personal", "dev"],
        "tools": ["todo", "search_chats", "knowledge_search", "project_note"],
        "allow_write": False,
        "allow_exec": False,
        "prompt": "You are the Project Management Specialist. Track dependencies, risks, blockers, and concrete verifiable next actions.",
    },
}


def _state_dir():
    d = os.environ.get("AGX_STATE_DIR") or os.path.join(BASE, "state")
    os.makedirs(d, exist_ok=True)
    return d


def _load(name, default):
    p = os.path.join(_state_dir(), name)
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _save(name, data):
    p = os.path.join(_state_dir(), name)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, p)


def custom_agents():
    data = _load("custom-agents.json", {})
    return data if isinstance(data, dict) else {}


def create_agent(agent_id, base_template="research", title="", description="", tools=None,
                 allow_write=None, allow_exec=None, prompt="", profile=""):
    """Dynamically instantiate a custom specialist agent from a built-in template."""
    aid = re.sub(r"[^a-z0-9_\-]", "", str(agent_id or "").strip().lower())
    if not aid or aid in TEMPLATES:
        return {"ok": False, "error": "invalid or reserved agent id"}
    base = TEMPLATES.get(base_template, TEMPLATES["research"])
    spec = {
        "title": (title or f"Custom {base['title']}")[:80],
        "description": (description or base["description"])[:240],
        "default_profile": profile or base["default_profile"],
        "workspaces": list(base["workspaces"]),
        "tools": [str(t) for t in (tools if tools is not None else base["tools"])],
        "allow_write": bool(base["allow_write"] if allow_write is None else allow_write),
        "allow_exec": bool(base["allow_exec"] if allow_exec is None else allow_exec),
        "prompt": (prompt or base["prompt"])[:1200],
        "base_template": base_template,
        "custom": True,
        "created_at": time.time(),
    }
    with _LOCK:
        cur = custom_agents()
        cur[aid] = spec
        _save("custom-agents.json", cur)
    security.audit_event("agent_created", {"id": aid, "base": base_template}, ok=True, actor="agentsys")
    return {"ok": True, "id": aid, "agent": spec}


def delete_agent(agent_id):
    with _LOCK:
        cur = custom_agents()
        if agent_id not in cur:
            return {"ok": False, "error": "custom agent not found"}
        del cur[agent_id]
        _save("custom-agents.json", cur)
    return {"ok": True, "id": agent_id}


def get_agent(agent_id):
    if agent_id in TEMPLATES:
        return {"id": agent_id, "custom": False, **TEMPLATES[agent_id]}
    ca = custom_agents().get(agent_id)
    if ca:
        return {"id": agent_id, "custom": True, **ca}
    return None


def set_agent_state(agent_id, state="idle", task="", run_id="", model=""):
    """Update live execution telemetry for an agent atomically."""
    with _LOCK:
        st = _load("agents_state.json", {})
        if not isinstance(st, dict):
            st = {}
        cur = st.get(agent_id) or {"runs": 0, "successes": 0, "failures": 0, "total_ms": 0.0}
        cur["state"] = state
        cur["current_task"] = str(task or "")[:180]
        cur["run_id"] = str(run_id or "")[:64]
        if model:
            cur["model"] = str(model)[:100]
        cur["updated_at"] = time.time()
        st[agent_id] = cur
        _save("agents_state.json", st)
    return cur


def record_agent_perf(agent_id, ok, duration_ms=0.0, error=""):
    """Record completion/failure stats for performance tracking."""
    with _LOCK:
        st = _load("agents_state.json", {})
        if not isinstance(st, dict):
            st = {}
        cur = st.get(agent_id) or {"runs": 0, "successes": 0, "failures": 0, "total_ms": 0.0}
        cur["runs"] = int(cur.get("runs", 0)) + 1
        if ok:
            cur["successes"] = int(cur.get("successes", 0)) + 1
            cur["state"] = "idle"
            cur["last_error"] = ""
        else:
            cur["failures"] = int(cur.get("failures", 0)) + 1
            cur["state"] = "error"
            cur["last_error"] = str(error or "")[:200]
        cur["total_ms"] = round(float(cur.get("total_ms", 0.0)) + max(0.0, float(duration_ms)), 1)
        cur["avg_ms"] = round(cur["total_ms"] / max(cur["runs"], 1), 1)
        cur["current_task"] = ""
        cur["updated_at"] = time.time()
        st[agent_id] = cur
        _save("agents_state.json", st)
    return cur


def list_agents():
    """Return every built-in and custom specialist agent merged with live telemetry and model config."""
    runtime = _load("agents_state.json", {})
    all_specs = {}
    for aid, sp in TEMPLATES.items():
        all_specs[aid] = {"id": aid, "custom": False, **sp}
    for aid, sp in custom_agents().items():
        all_specs[aid] = {"id": aid, "custom": True, **sp}
    rows = []
    for aid, sp in all_specs.items():
        rt = runtime.get(aid) or {}
        mcfg = providers.agent_model(aid)
        runs = int(rt.get("runs", 0))
        succ = int(rt.get("successes", 0))
        rows.append({
            "id": aid,
            "title": sp["title"],
            "description": sp["description"],
            "custom": bool(sp.get("custom")),
            "workspaces": sp.get("workspaces", []),
            "tools": sp.get("tools", []),
            "allow_write": bool(sp.get("allow_write")),
            "allow_exec": bool(sp.get("allow_exec")),
            "default_profile": sp.get("default_profile", "balanced"),
            "model_override": mcfg or None,
            "state": rt.get("state", "idle"),
            "current_task": rt.get("current_task", ""),
            "run_id": rt.get("run_id", ""),
            "last_error": rt.get("last_error", ""),
            "runs": runs,
            "success_rate": round(100.0 * succ / runs, 1) if runs else None,
            "avg_ms": rt.get("avg_ms", 0.0),
            "updated_at": rt.get("updated_at", 0.0),
        })
    return rows


def send_message(from_agent, to_agent, subject, payload, run_id="default"):
    """Record a structured agent-to-agent handoff/message cleanly."""
    msg = {
        "id": f"m_{int(time.time() * 1000)}_{os.urandom(2).hex()}",
        "run_id": str(run_id or "default")[:64],
        "from": str(from_agent or "supervisor")[:60],
        "to": str(to_agent or "supervisor")[:60],
        "subject": str(subject or "")[:120],
        "payload": security.redact_obj(payload)[:2400] if isinstance(payload, str) else security.redact_obj(payload),
        "ts": time.time(),
    }
    p = os.path.join(_state_dir(), "agent_messages.jsonl")
    with _LOCK:
        try:
            with open(p, "a", encoding="utf-8") as f:
                f.write(json.dumps(msg, ensure_ascii=False) + "\n")
        except OSError:
            pass
    return msg


def read_messages(run_id=None, agent_id=None, limit=40):
    p = os.path.join(_state_dir(), "agent_messages.jsonl")
    try:
        lines = open(p, encoding="utf-8", errors="replace").read().splitlines()
    except OSError:
        return []
    out = []
    for raw in reversed(lines):
        if not raw.strip():
            continue
        try:
            m = json.loads(raw)
        except ValueError:
            continue
        if run_id and m.get("run_id") != run_id:
            continue
        if agent_id and agent_id not in (m.get("from"), m.get("to")):
            continue
        out.append(m)
        if len(out) >= limit:
            break
    out.reverse()
    return out


def agent_remember(agent_id, fact, tags=None):
    return memory_os.add_memory(fact, scope="agent", subject=agent_id, tags=tags or [agent_id])


def agent_recall(agent_id, query="", limit=6):
    return memory_os.search_memory(query, scope="agent", subject=agent_id, limit=limit)
