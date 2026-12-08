#!/usr/bin/env python3
"""AGX 2.0 Reusable Workflow Engine (sequential, parallel, conditional, templates, DAG visualizer, pause/resume)."""
import json
import os
import re
import time

import security
import supervisor

BASE = os.path.dirname(os.path.abspath(__file__))

TEMPLATES = {
    "dev_feature_test": {
        "name": "Dev: Explore -> Build -> Review",
        "description": "Map codebase, implement changes safely, review & verify tests.",
        "trigger": "manual",
        "nodes": [
            {"id": "explore", "title": "Map Repo", "agent": "research", "depends_on": [], "parallel_group": "g1",
             "prompt_hint": "Map target files and symbols for: {goal}"},
            {"id": "implement", "title": "Implement", "agent": "coding", "depends_on": ["explore"], "parallel_group": "g2",
             "prompt_hint": "Implement requested changes carefully for: {goal}"},
            {"id": "verify", "title": "Verify & Review", "agent": "code_review", "depends_on": ["implement"], "parallel_group": "g3",
             "prompt_hint": "Audit diff, tests, and edge cases for: {goal}"},
        ],
    },
    "research_digest_report": {
        "name": "Research: Compare Sources -> Report",
        "description": "Parallel web/paper/code research consolidated into Markdown with references.",
        "trigger": "schedule",
        "nodes": [
            {"id": "sources", "title": "Web Sources", "agent": "research", "depends_on": [], "parallel_group": "g1",
             "prompt_hint": "Search & inspect primary references for: {goal}"},
            {"id": "local_kb", "title": "Project Memory", "agent": "documentation", "depends_on": [], "parallel_group": "g1",
             "prompt_hint": "Check existing indexed notes & context for: {goal}"},
            {"id": "report", "title": "Synthesize Report", "agent": "research", "depends_on": ["sources", "local_kb"], "parallel_group": "g2",
             "prompt_hint": "Compare findings and generate clean Markdown report for: {goal}"},
        ],
    },
    "ctf_forensics_triage": {
        "name": "Cyber: Forensics -> Analysis -> Report",
        "description": "Authorized CTF/forensics artifact triage, metadata/hash/log inspection, and summary.",
        "trigger": "manual",
        "nodes": [
            {"id": "triage", "title": "Metadata & Hashes", "agent": "forensics", "depends_on": [], "parallel_group": "g1",
             "prompt_hint": "Inspect metadata, hashes, strings, and file types cleanly for: {goal}"},
            {"id": "solve", "title": "Hypothesis & Analysis", "agent": "ctf_analysis", "depends_on": ["triage"], "parallel_group": "g2",
             "prompt_hint": "Analyze challenge artifacts in authorized scope for: {goal}"},
            {"id": "report", "title": "Write Findings", "agent": "documentation", "depends_on": ["solve"], "parallel_group": "g3",
             "prompt_hint": "Summarize findings & remediation/notes cleanly for: {goal}"},
        ],
    },
    "system_health_audit": {
        "name": "System: Hardware & Services Health Check",
        "description": "Inspect CPU, RAM, RTX 3070 Ti GPU VRAM, disk, and systemd user services.",
        "trigger": "schedule",
        "nodes": [
            {"id": "metrics", "title": "Hardware & Services", "agent": "linux_admin", "depends_on": [], "parallel_group": "g1",
             "prompt_hint": "Collect system health, disk, GPU VRAM, and service status for: {goal}"},
            {"id": "digest", "title": "Health Report", "agent": "data_analysis", "depends_on": ["metrics"], "parallel_group": "g2",
             "prompt_hint": "Produce prioritized recommendations for: {goal}"},
        ],
    },
}


def _wf_dir():
    d = os.path.join(os.environ.get("AGX_STATE_DIR") or os.path.join(BASE, "state"), "workflows")
    os.makedirs(d, exist_ok=True)
    return d


def _slug(name):
    return re.sub(r"[^a-z0-9_\-]", "_", str(name or "").strip().lower()).strip("_") or f"wf_{int(time.time())}"


def list_templates():
    return [{"id": k, "name": v["name"], "description": v["description"], "trigger": v["trigger"], "nodes": v["nodes"]}
            for k, v in TEMPLATES.items()]


def save_workflow(wf):
    wid = _slug(wf.get("id") or wf.get("name"))
    rec = {
        "id": wid,
        "name": str(wf.get("name") or wid)[:100],
        "description": str(wf.get("description") or "")[:300],
        "trigger": str(wf.get("trigger") or "manual")[:30],
        "schedule": str(wf.get("schedule") or "")[:80],
        "condition": str(wf.get("condition") or "")[:200],
        "nodes": list(wf.get("nodes") or []),
        "updated_at": time.time(),
    }
    p = os.path.join(_wf_dir(), f"{wid}.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=2)
    return rec


def list_workflows():
    out = []
    d = _wf_dir()
    for fn in sorted(os.listdir(d)):
        if fn.endswith(".json") and not fn.startswith("run_"):
            try:
                out.append(json.load(open(os.path.join(d, fn), encoding="utf-8")))
            except Exception:
                continue
    return out


def get_workflow(wid):
    if wid in TEMPLATES:
        return {"id": wid, **TEMPLATES[wid]}
    p = os.path.join(_wf_dir(), f"{_slug(wid)}.json")
    try:
        return json.load(open(p, encoding="utf-8"))
    except (OSError, ValueError):
        return None


def delete_workflow(wid):
    p = os.path.join(_wf_dir(), f"{_slug(wid)}.json")
    if os.path.isfile(p):
        os.remove(p)
        return {"ok": True, "id": wid}
    return {"ok": False, "error": "workflow not found"}


def plan_from_nl(description, project=None, trigger="manual"):
    """Compile a natural-language description into a reusable, inspectable workflow DAG."""
    p = supervisor.build_plan(description, project=project)
    nodes = [
        {
            "id": s["id"],
            "title": s["title"],
            "agent": s["agent"],
            "depends_on": s["depends_on"],
            "parallel_group": s["parallel_group"],
            "prompt_hint": s["prompt_hint"],
            "retry_max": s.get("retry_max", 1),
        }
        for s in p["steps"]
    ]
    wf = {
        "id": _slug(description[:40]),
        "name": description.strip()[:72],
        "description": f"Generated plan ({p['analysis']['complexity']}, {', '.join(p['analysis']['workspaces'])})",
        "trigger": trigger,
        "nodes": nodes,
        "analysis": p["analysis"],
    }
    wf["dag"] = inspect_dag(wf)
    return wf


def inspect_dag(wf):
    """Compute layered DAG layout coordinates & edges for Dashboard visual representation."""
    nodes = wf.get("nodes") or []
    depth = {}
    by_id = {n["id"]: n for n in nodes}

    def get_depth(nid, seen=None):
        if nid in depth:
            return depth[nid]
        seen = (seen or set()) | {nid}
        deps = (by_id.get(nid) or {}).get("depends_on") or []
        d = 0 if not deps else 1 + max((get_depth(dep, seen) for dep in deps if dep in by_id and dep not in seen), default=0)
        depth[nid] = d
        return d

    for n in nodes:
        get_depth(n["id"])
    rows_per_col = {}
    vnodes = []
    edges = []
    for n in nodes:
        col = depth.get(n["id"], 0)
        row = rows_per_col.get(col, 0)
        rows_per_col[col] = row + 1
        vnodes.append({**n, "col": col, "row": row})
        for dep in n.get("depends_on") or []:
            edges.append({"from": dep, "to": n["id"]})
    return {"nodes": vnodes, "edges": edges, "layers": (max(depth.values(), default=0) + 1)}


def run_workflow(wf_or_id, goal="", approve=None, runner=None, cwd=None, project=None,
                 run_id=None, pause_after=None, condition_fn=None):
    """Execute or resume a saved/template/NL workflow via supervisor DAG checkpointing."""
    wf = get_workflow(wf_or_id) if isinstance(wf_or_id, str) else wf_or_id
    if not wf:
        return {"ok": False, "error": f"workflow not found: {wf_or_id}"}
    if condition_fn and not condition_fn(wf):
        return {"ok": True, "skipped": True, "reason": "condition evaluated false", "workflow_id": wf.get("id")}
    g = (goal or wf.get("name") or "Execute workflow").strip()
    steps = []
    for n in wf.get("nodes") or []:
        steps.append({
            **supervisor._make_step(
                n["id"], n.get("title", n["id"]), n.get("agent", "research"),
                n.get("depends_on"), n.get("parallel_group", "g1"),
                str(n.get("prompt_hint") or n.get("title") or g).replace("{goal}", g),
            ),
            "retry_max": int(n.get("retry_max", 1)),
        })
    plan = {"plan_id": run_id or f"wf_{wf.get('id', 'run')}_{int(time.time() * 1000)}", "goal": g, "steps": steps}
    res = supervisor.execute_plan(plan, approve=approve, runner=runner, cwd=cwd, project=project,
                                  run_id=plan["plan_id"], pause_after=pause_after)
    res["workflow_id"] = wf.get("id")
    res["workflow_name"] = wf.get("name")
    security.audit_event("workflow_run", {"workflow": wf.get("id"), "status": res.get("status")}, ok=res.get("ok", False), actor="workflows")
    return res
