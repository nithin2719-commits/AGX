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

from agx_env.core.paths import home as _agx_home

BASE = _agx_home()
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


def _history_path():
    return os.path.join(_state_dir(), "agent_history.jsonl")


def _findings_path():
    return os.path.join(_state_dir(), "agent_findings.jsonl")


def set_agent_state(agent_id, state="idle", task="", run_id="", model=""):
    """Update live execution telemetry and workload count for an agent atomically."""
    with _LOCK:
        st = _load("agents_state.json", {})
        if not isinstance(st, dict):
            st = {}
        cur = st.get(agent_id) or {"runs": 0, "successes": 0, "failures": 0, "total_ms": 0.0, "active_tasks": 0}
        cur["state"] = state
        if state in ("running", "retrying"):
            cur["active_tasks"] = max(1, int(cur.get("active_tasks", 0)) + (1 if cur.get("current_task") != str(task or "")[:180] else 0))
        elif state in ("idle", "error", "paused", "cancelled"):
            cur["active_tasks"] = 0
        cur["current_task"] = str(task or "")[:180]
        cur["run_id"] = str(run_id or "")[:64]
        if model:
            cur["model"] = str(model)[:100]
        cur["updated_at"] = time.time()
        st[agent_id] = cur
        _save("agents_state.json", st)
    security.emit_os_event("agent.state", {"state": state, "task": str(task or "")[:140], "model": model}, run_id=str(run_id or ""), agent=agent_id)
    return cur


def record_agent_perf(agent_id, ok, duration_ms=0.0, error="", task="", run_id="", model=""):
    """Record completion/failure stats and append structured execution history."""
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
        cur["active_tasks"] = 0
        cur["total_ms"] = round(float(cur.get("total_ms", 0.0)) + max(0.0, float(duration_ms)), 1)
        cur["avg_ms"] = round(cur["total_ms"] / max(cur["runs"], 1), 1)
        prev_task = cur.get("current_task", "")
        prev_run = cur.get("run_id", "")
        prev_model = cur.get("model", "")
        cur["current_task"] = ""
        cur["updated_at"] = time.time()
        st[agent_id] = cur
        _save("agents_state.json", st)
        rec = {
            "ts": cur["updated_at"],
            "agent": agent_id,
            "run_id": str(run_id or prev_run or ""),
            "task": str(task or prev_task or "")[:160],
            "model": str(model or prev_model or ""),
            "ok": bool(ok),
            "duration_ms": round(max(0.0, float(duration_ms)), 1),
            "error": str(error or "")[:200],
        }
        try:
            with open(_history_path(), "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError:
            pass
    return cur


def agent_history(agent_id=None, run_id=None, limit=50):
    """Return persistent agent execution history newest-first."""
    try:
        with open(_history_path(), encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return []
    out = []
    for raw in reversed(lines):
        if not raw.strip():
            continue
        try:
            rec = json.loads(raw)
        except ValueError:
            continue
        if agent_id and rec.get("agent") != agent_id:
            continue
        if run_id and rec.get("run_id") != run_id:
            continue
        out.append(rec)
        if len(out) >= max(1, min(int(limit or 50), 200)):
            break
    return out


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
            "active_tasks": int(rt.get("active_tasks", 0)),
            "current_task": rt.get("current_task", ""),
            "run_id": rt.get("run_id", ""),
            "last_error": rt.get("last_error", ""),
            "runs": runs,
            "success_rate": round(100.0 * succ / runs, 1) if runs else None,
            "avg_ms": rt.get("avg_ms", 0.0),
            "updated_at": rt.get("updated_at", 0.0),
        })
    return rows


_SPECIALIST_KEYWORDS = {
    "debugging": ("bug", "error", "traceback", "exception", "fail", "failing", "crash", "fix", "regression"),
    "code_review": ("review", "verify", "audit", "diff", "check", "quality", "lint"),
    "coding": ("implement", "build", "create", "refactor", "write code", "patch", "function", "endpoint", "test"),
    "forensics": ("pcap", "memory dump", "forensic", "carve", "exif", "binary", "hash", "artifact"),
    "ctf_analysis": ("ctf", "exploit", "reverse", "pwn", "rop", "crypto", "cipher", "flag"),
    "cybersecurity": ("security", "vuln", "owasp", "cve", "hardening", "defense"),
    "osint": ("osint", "domain", "whois", "recon", "username", "metadata"),
    "linux_admin": ("systemd", "service", "hyprland", "gpu", "vram", "disk", "arch", "pacman", "process"),
    "data_analysis": ("csv", "json", "metric", "statistics", "trend", "benchmark", "profile"),
    "documentation": ("doc", "readme", "report", "summary", "explain", "guide"),
    "project_management": ("plan", "roadmap", "milestone", "todo", "coordinate", "prioritize"),
    "research": ("research", "compare", "survey", "paper", "find", "map", "explore"),
}


def select_specialist(task_or_domain, exclude=(), prefer=()):
    """Dynamically select the best available specialist by domain fit, workload, and historical reliability."""
    text = str(task_or_domain or "").lower()
    agents = list_agents()
    best = None
    best_score = -1e9
    best_reason = ""
    ex = set(exclude or ())
    pref = set(prefer or ())
    for a in agents:
        aid = a["id"]
        if aid in ex:
            continue
        score = 0.0
        matched = []
        if aid in pref:
            score += 4.0
            matched.append("preferred")
        kws = _SPECIALIST_KEYWORDS.get(aid, ())
        kw_hits = [k for k in kws if k in text]
        score += len(kw_hits) * 2.5
        if aid in text:
            score += 3.0
        if kw_hits:
            matched.extend(kw_hits[:3])
        if a["state"] in ("running", "retrying") or a["active_tasks"] > 0:
            score -= 3.0 * max(1, a["active_tasks"])
        if a["success_rate"] is not None:
            score += (a["success_rate"] - 50.0) * 0.02
        if score > best_score:
            best_score = score
            best = a
            best_reason = f"matched {', '.join(matched)}" if matched else "best idle specialist"
    if not best:
        return "research", get_agent("research"), "fallback specialist"
    return best["id"], get_agent(best["id"]), best_reason


def send_message(from_agent, to_agent, subject, payload, run_id="default", kind="message"):
    """Record a structured agent-to-agent handoff/discussion/finding message cleanly."""
    msg = {
        "id": f"m_{int(time.time() * 1000)}_{os.urandom(2).hex()}",
        "run_id": str(run_id or "default")[:64],
        "kind": str(kind or "message")[:24],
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
    security.emit_os_event("agent.message", {"from": msg["from"], "to": msg["to"], "subject": msg["subject"], "kind": msg["kind"]}, run_id=msg["run_id"], agent=msg["from"])
    return msg


def read_messages(run_id=None, agent_id=None, limit=40):
    p = os.path.join(_state_dir(), "agent_messages.jsonl")
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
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


def record_finding(run_id, agent_id, claim, evidence=None, confidence=0.8, topic="", verdict="finding"):
    """Record a structured shared finding/evidence artifact for verification and conflict checks."""
    rec = {
        "id": f"f_{int(time.time() * 1000)}_{os.urandom(2).hex()}",
        "run_id": str(run_id or "default")[:64],
        "agent": str(agent_id or "agent")[:60],
        "topic": str(topic or "general")[:120],
        "verdict": str(verdict or "finding")[:32].lower(),
        "claim": security.redact_secrets(str(claim or "")[:1200]),
        "evidence": [security.redact_secrets(str(e)[:400]) for e in (evidence or [])[:10]],
        "confidence": max(0.0, min(1.0, float(confidence))),
        "ts": time.time(),
    }
    with _LOCK:
        try:
            with open(_findings_path(), "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError:
            pass
    send_message(agent_id, "all", f"finding:{rec['topic']}", {"verdict": rec["verdict"], "claim": rec["claim"][:400]}, run_id=rec["run_id"], kind="finding")
    return rec


def list_findings(run_id=None, topic=None, limit=50):
    try:
        with open(_findings_path(), encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return []
    out = []
    for raw in reversed(lines):
        if not raw.strip():
            continue
        try:
            rec = json.loads(raw)
        except ValueError:
            continue
        if run_id and rec.get("run_id") != run_id:
            continue
        if topic and topic.lower() not in str(rec.get("topic", "")).lower():
            continue
        out.append(rec)
        if len(out) >= limit:
            break
    out.reverse()
    return out


_POS_VERDICTS = {"pass", "passed", "ok", "safe", "valid", "verified", "approved", "working"}
_NEG_VERDICTS = {"fail", "failed", "unsafe", "invalid", "vulnerable", "rejected", "broken"}


def detect_conflicts(findings):
    """Detect opposing verdicts or mismatched key values across agent findings."""
    items = list(findings or [])
    conflicts = []
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            a, b = items[i], items[j]
            if a.get("agent") == b.get("agent"):
                continue
            va = str(a.get("verdict") or "").lower()
            vb = str(b.get("verdict") or "").lower()
            ca = str(a.get("claim") or "").lower()
            cb = str(b.get("claim") or "").lower()
            same_topic = (a.get("topic") and a.get("topic") == b.get("topic")) or (
                len(set(re.findall(r"[a-z0-9_]{3,}", ca)) & set(re.findall(r"[a-z0-9_]{3,}", cb))) >= 2
            )
            if not same_topic:
                continue
            pol_conflict = (va in _POS_VERDICTS and vb in _NEG_VERDICTS) or (va in _NEG_VERDICTS and vb in _POS_VERDICTS)
            text_pol = (
                (any(w in ca for w in ("passed", "safe", "no issue", "valid", "succeeded"))
                 and any(w in cb for w in ("failed", "vulnerable", "broken", "invalid", "error")))
                or (any(w in cb for w in ("passed", "safe", "no issue", "valid", "succeeded"))
                    and any(w in ca for w in ("failed", "vulnerable", "broken", "invalid", "error")))
            )
            nums_a = set(re.findall(r"\b\d{2,}\b", ca))
            nums_b = set(re.findall(r"\b\d{2,}\b", cb))
            num_conflict = bool(nums_a and nums_b and nums_a != nums_b and a.get("topic") == b.get("topic"))
            if pol_conflict or text_pol or num_conflict:
                conflicts.append({
                    "topic": a.get("topic") or b.get("topic") or "shared_subject",
                    "agents": [a.get("agent"), b.get("agent")],
                    "reason": "opposing_verdict" if (pol_conflict or text_pol) else "numeric_disagreement",
                    "a": a,
                    "b": b,
                })
    return conflicts


def handoff(from_agent, to_agent, run_id, goal, artifacts=None, findings=None, notes="", *, hops=0, history=None):
    """Construct and log a bounded, sanitized handoff bundle between two agents."""
    from agx_env.intelligence.workforce import AgentContract, DEFAULT_LEDGER, MAX_HANDOFF_HOPS, sanitize_handoff_messages

    hop_n = int(hops or 0)
    if hop_n > MAX_HANDOFF_HOPS:
        raise ValueError(f"handoff blocked: hop count {hops} exceeds MAX_HANDOFF_HOPS={MAX_HANDOFF_HOPS}")
    # Counted, but no seat of its own: it only passes notes, and the step that calls it already sits on one. Asking for a
    # second one made a full team wait for itself.
    ok_turn, turn_reason = DEFAULT_LEDGER.acquire_turn(str(to_agent or "worker"), hops=hop_n, place=False)
    if not ok_turn:
        raise ValueError(f"handoff blocked by call ledger: {turn_reason}")
    tpl = get_agent(to_agent) if to_agent else None
    contract = AgentContract(
        role=str(to_agent or "worker"),
        responsibilities=str((tpl or {}).get("description") or (tpl or {}).get("role") or f"Specialist {to_agent}"),
        allowed_tools=tuple((tpl or {}).get("tools") or ()),
        max_handoffs=MAX_HANDOFF_HOPS,
    )
    safe_history = sanitize_handoff_messages(history) if history else []
    bundle = {
        "goal": str(goal or "")[:300],
        "notes": security.redact_secrets(str(notes or "")[:1200]),
        "artifacts": list(artifacts or [])[:15],
        "findings": list(findings or [])[:10],
        "hops": hop_n,
        "history": safe_history[-12:],
        "contract": contract.to_dict(),
    }
    send_message(from_agent, to_agent, f"handoff:{from_agent}->{to_agent}", bundle, run_id=run_id, kind="handoff")
    parts = [f"Handoff from {from_agent} to {to_agent}", f"Goal: {bundle['goal']}"]
    if bundle["notes"]:
        parts.append(f"Notes: {bundle['notes']}")
    if bundle["artifacts"]:
        parts.append("Artifacts: " + ", ".join(str(x) for x in bundle["artifacts"]))
    if bundle["findings"]:
        parts.append("Findings:\n" + "\n".join(
            f"- [{f.get('agent', from_agent)}/{f.get('verdict', 'note')}] {f.get('claim', '')}"
            for f in bundle["findings"]
        ))
    return {"prompt_context": "\n".join(parts), "bundle": bundle}


def collaborate(topic, findings, reviewer_role="code_review", run_id="collab", runner=None, project=None):
    """Run independent verification + conflict reconciliation across agent findings toward consensus."""
    f_list = list(findings or [])
    for f in f_list:
        if not f.get("id"):
            record_finding(run_id, f.get("agent", "worker"), f.get("claim", ""),
                           evidence=f.get("evidence"), confidence=f.get("confidence", 0.8),
                           topic=f.get("topic") or topic, verdict=f.get("verdict", "finding"))
    conflicts = detect_conflicts(f_list)
    digest = "\n".join(
        f"- Agent `{f.get('agent', '?')}` ({f.get('verdict', 'finding')}, conf={f.get('confidence', 0.8)}): "
        f"{f.get('claim', '')} [evidence: {'; '.join(f.get('evidence') or []) or 'none'}]"
        for f in f_list
    )
    conflict_txt = "\n".join(
        f"- CONFLICT ({c['reason']}) between {c['agents'][0]} and {c['agents'][1]}: "
        f"A='{c['a'].get('claim', '')[:120]}' vs B='{c['b'].get('claim', '')[:120]}'"
        for c in conflicts
    )
    review_prompt = (
        f"Collaborative Verification & Critique on: {topic}\n\n"
        f"Specialist Findings:\n{digest or '(none)'}\n\n"
        + (f"Detected Conflicts Requiring Resolution:\n{conflict_txt}\n\n" if conflict_txt else "")
        + "Independently evaluate evidence, resolve any contradictions explicitly, state whether findings are VERIFIED or NEEDS_FIX, and give a concise reconciled consensus."
    )
    if runner is not None:
        res = runner(review_prompt, role=reviewer_role, conflicts=conflicts, findings=f_list)
        review_text = (res.get("answer") or res.get("text") or "").strip() if isinstance(res, dict) else str(res or "").strip()
        model_used = res.get("model", "") if isinstance(res, dict) else ""
    else:
        import router
        out, model_used, _ = router.smart_chat(review_prompt, task="code" if "code" in reviewer_role else "reason", agent_role=reviewer_role)
        review_text = (out or "").strip()

    verified = bool(review_text) and ("NEEDS_FIX" not in review_text.upper() or not conflicts)
    verdict = "verified" if ("VERIFIED" in review_text.upper() and "NEEDS_FIX" not in review_text.upper()) else ("needs_fix" if "NEEDS_FIX" in review_text.upper() else ("disputed" if conflicts else "verified"))
    send_message(reviewer_role, "supervisor", f"consensus:{topic}", review_text[:1000], run_id=run_id, kind="consensus")
    security.emit_os_event("agent.collaborate", {"topic": topic, "conflicts": len(conflicts), "verdict": verdict, "model": model_used}, run_id=run_id, agent=reviewer_role)
    return {
        "ok": True,
        "topic": topic,
        "run_id": run_id,
        "reviewer": reviewer_role,
        "model": model_used,
        "findings_count": len(f_list),
        "conflicts": conflicts,
        "verdict": verdict,
        "verified": verified,
        "review": review_text,
        "discussion": read_messages(run_id=run_id),
    }


def agent_remember(agent_id, fact, tags=None):
    return memory_os.add_memory(fact, scope="agent", subject=agent_id, tags=tags or [agent_id])


def agent_recall(agent_id, query="", limit=6):
    return memory_os.search_memory(query, scope="agent", subject=agent_id, limit=limit)

