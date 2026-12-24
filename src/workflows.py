#!/usr/bin/env python3
"""AGX 2.0 Reusable Workflow Engine (sequential, parallel, conditional, templates, DAG visualizer, pause/resume)."""
import json
import os
import re
import time

import security
import supervisor

from agx_env.core.paths import home as _agx_home

BASE = _agx_home()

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


def _history_path():
    return os.path.join(_wf_dir(), "history.jsonl")


def list_templates():
    return [{"id": k, "name": v["name"], "description": v["description"], "trigger": v["trigger"], "nodes": v["nodes"]}
            for k, v in TEMPLATES.items()]


def save_workflow(wf):
    """Persist workflow definition with automatic immutable version history snapshots."""
    wid = _slug(wf.get("id") or wf.get("name"))
    prev = get_workflow(wid) if wid not in TEMPLATES else None
    versions = list((prev or {}).get("versions") or [])
    cur_ver = int((prev or {}).get("version") or 0)
    new_nodes = list(wf.get("nodes") or [])
    if prev and (prev.get("nodes") != new_nodes or prev.get("schedule", "") != str(wf.get("schedule") or "") or prev.get("condition", "") != str(wf.get("condition") or "")):
        versions.append({
            "version": max(1, cur_ver),
            "updated_at": prev.get("updated_at") or time.time(),
            "nodes": list(prev.get("nodes") or []),
            "schedule": prev.get("schedule", ""),
            "condition": prev.get("condition", ""),
        })
        versions = versions[-10:]
    next_ver = (cur_ver + 1) if prev else max(1, int(wf.get("version") or 1))
    rec = {
        "id": wid,
        "name": str(wf.get("name") or wid)[:100],
        "description": str(wf.get("description") or "")[:300],
        "trigger": str(wf.get("trigger") or "manual")[:30],
        "schedule": str(wf.get("schedule") or (prev or {}).get("schedule") or "")[:80],
        "schedule_spec": wf.get("schedule_spec") or (prev or {}).get("schedule_spec"),
        "next_run": wf.get("next_run") or (prev or {}).get("next_run"),
        "condition": str(wf.get("condition") or "")[:200],
        "requires_approval": bool(wf.get("requires_approval", (prev or {}).get("requires_approval", False))),
        "approved": bool(wf.get("approved", (prev or {}).get("approved", False))),
        "approved_at": float(wf.get("approved_at") or (prev or {}).get("approved_at") or 0.0),
        "version": next_ver,
        "versions": versions,
        "nodes": new_nodes,
        "updated_at": time.time(),
    }
    p = os.path.join(_wf_dir(), f"{wid}.json")
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=2)
    os.replace(tmp, p)
    return rec


def list_workflows():
    out = []
    d = _wf_dir()
    for fn in sorted(os.listdir(d)):
        if fn.endswith(".json") and not fn.startswith("run_"):
            try:
                with open(os.path.join(d, fn), encoding="utf-8") as fh:
                    out.append(json.load(fh))
            except Exception:
                continue
    return out


def get_workflow(wid):
    if wid in TEMPLATES:
        return {"id": wid, "version": 1, "versions": [], **TEMPLATES[wid]}
    p = os.path.join(_wf_dir(), f"{_slug(wid)}.json")
    try:
        with open(p, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def delete_workflow(wid):
    p = os.path.join(_wf_dir(), f"{_slug(wid)}.json")
    if os.path.isfile(p):
        os.remove(p)
        return {"ok": True, "id": wid}
    return {"ok": False, "error": "workflow not found"}


def approve_workflow(wid):
    """Explicitly approve a saved/generated workflow for execution."""
    wf = get_workflow(wid)
    if not wf:
        return {"ok": False, "error": f"workflow not found: {wid}"}
    wf["approved"] = True
    wf["approved_at"] = time.time()
    saved = save_workflow(wf)
    security.audit_event("workflow_approved", {"workflow": saved["id"], "version": saved["version"]}, actor="user", risk="medium")
    security.emit_os_event("workflow.approved", {"workflow": saved["id"], "version": saved["version"]})
    return {"ok": True, "workflow": saved}


def revert_workflow(wid, version):
    """Revert a saved workflow to a previously recorded snapshot version."""
    wf = get_workflow(wid)
    if not wf or wid in TEMPLATES:
        return {"ok": False, "error": "saved workflow not found"}
    target_v = int(version)
    snap = next((v for v in (wf.get("versions") or []) if int(v.get("version") or 0) == target_v), None)
    if not snap:
        return {"ok": False, "error": f"version {target_v} not found"}
    wf["nodes"] = list(snap.get("nodes") or [])
    wf["schedule"] = snap.get("schedule", wf.get("schedule", ""))
    wf["condition"] = snap.get("condition", "")
    saved = save_workflow(wf)
    return {"ok": True, "workflow": saved}


def plan_from_nl(description, project=None, trigger="manual"):
    """Compile a natural-language description into a reusable, inspectable workflow DAG (unapproved until inspected)."""
    p = supervisor.build_plan(description, project=project)
    nodes = [
        {
            "id": s["id"],
            "title": s["title"],
            "agent": s["agent"],
            "depends_on": s["depends_on"],
            "parallel_group": s["parallel_group"],
            "prompt_hint": s["prompt_hint"],
            "requires_approval": bool(s.get("requires_approval")),
            "condition": s.get("condition", ""),
            "retry_max": s.get("retry_max", 1),
        }
        for s in p["steps"]
    ]
    wf = {
        "id": _slug(description[:40]),
        "name": description.strip()[:72],
        "description": f"Generated plan ({p['analysis']['complexity']}, {', '.join(p['analysis']['workspaces'])})",
        "trigger": trigger,
        "approved": False,
        "version": 1,
        "nodes": nodes,
        "analysis": p["analysis"],
        "gaps": p.get("gaps") or [],
    }
    wf["dag"] = inspect_dag(wf)
    wf["inspection"] = inspect_workflow(wf)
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
            edges.append({"from": dep, "to": n["id"], "condition": n.get("condition", "")})
    return {"nodes": vnodes, "edges": edges, "layers": (max(depth.values(), default=0) + 1)}


def inspect_workflow(wf_or_id):
    """Pre-execution safety, dependency, conditional, and approval inspection report."""
    wf = get_workflow(wf_or_id) if isinstance(wf_or_id, str) else wf_or_id
    if not wf:
        return {"ok": False, "error": "workflow not found"}
    import agentsys
    dag = wf.get("dag") or inspect_dag(wf)
    parallel_groups = {}
    approval_nodes = []
    write_nodes = []
    exec_nodes = []
    conditionals = []
    for n in wf.get("nodes") or []:
        sp = agentsys.get_agent(n.get("agent", "research")) or {}
        if sp.get("allow_write"):
            write_nodes.append(n["id"])
        if sp.get("allow_exec"):
            exec_nodes.append(n["id"])
        if n.get("requires_approval"):
            approval_nodes.append(n["id"])
        if n.get("condition"):
            conditionals.append({"node": n["id"], "condition": n["condition"]})
        pg = n.get("parallel_group") or "g1"
        parallel_groups.setdefault(pg, []).append(n["id"])
    return {
        "ok": True,
        "id": wf.get("id", ""),
        "name": wf.get("name", ""),
        "version": int(wf.get("version") or 1),
        "versions_count": len(wf.get("versions") or []),
        "approved": bool(wf.get("approved", wf.get("id") in TEMPLATES)),
        "trigger": wf.get("trigger", "manual"),
        "schedule": wf.get("schedule", ""),
        "node_count": len(wf.get("nodes") or []),
        "layers": dag.get("layers", 1),
        "parallel_branches": [ids for ids in parallel_groups.values() if len(ids) > 1],
        "write_nodes": write_nodes,
        "exec_nodes": exec_nodes,
        "approval_nodes": approval_nodes,
        "conditionals": conditionals,
        "dag": dag,
    }


def _eval_node_condition(cond, deps, prior_outputs):
    """Evaluate simple safe branch predicates (`if_contains:X`, `if_not_contains:X`, `if_regex:pat`, `if_ok:node`)."""
    c = str(cond or "").strip()
    if not c or c.lower() == "always":
        return True
    dep_blob = "\n".join(str(prior_outputs.get(d, "")) for d in (deps or [])) or "\n".join(str(v) for v in prior_outputs.values())
    if c.startswith("if_contains:"):
        needle = c.split(":", 1)[1].strip().lower()
        return needle in dep_blob.lower()
    if c.startswith("if_not_contains:"):
        needle = c.split(":", 1)[1].strip().lower()
        return needle not in dep_blob.lower()
    if c.startswith("if_regex:"):
        pat = c.split(":", 1)[1].strip()
        try:
            return bool(re.search(pat, dep_blob, re.I))
        except re.error:
            return False
    if c.startswith("if_ok:"):
        target = c.split(":", 1)[1].strip()
        txt = str(prior_outputs.get(target, ""))
        return bool(txt) and not txt.startswith("[SKIPPED_BY_CONDITION")
    return True


def _record_history(entry):
    try:
        with open(_history_path(), "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


def workflow_history(wid=None, limit=30):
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
        if wid and rec.get("workflow_id") != wid:
            continue
        out.append(rec)
        if len(out) >= max(1, min(int(limit or 30), 200)):
            break
    return out


def schedule_workflow(wid, schedule_text="every day at 9am", goal="", project=None, register_routine=True):
    """Attach a cron/natural-language schedule to a workflow and register an active routine."""
    wf = get_workflow(wid)
    if not wf:
        return {"ok": False, "error": f"workflow not found: {wid}"}
    import routines
    spec = routines.parse_schedule(schedule_text)
    nxt = routines.next_run(spec)
    wf["trigger"] = "schedule"
    wf["schedule"] = str(schedule_text).strip()
    wf["schedule_spec"] = spec
    wf["next_run"] = nxt
    saved = save_workflow(wf)
    routine_rec = None
    if register_routine:
        try:
            prompt = (
                f"Execute AGX workflow '{saved['id']}' ({saved['name']})"
                + (f" for goal: {goal}" if goal else "")
                + f". Summarize progress cleanly."
            )
            routine_rec = routines.add(f"wf-{saved['id']}", schedule_text, prompt, project=project)
        except Exception:
            routine_rec = None
    security.audit_event("workflow_scheduled", {"workflow": saved["id"], "schedule": schedule_text}, actor="user")
    return {"ok": True, "workflow": saved, "schedule": spec, "next_run": nxt, "routine": routine_rec}


def run_workflow(wf_or_id, goal="", approve=None, runner=None, cwd=None, project=None,
                 run_id=None, pause_after=None, condition_fn=None, require_approval=False):
    """Execute or resume a saved/template/NL workflow via supervisor DAG checkpointing and branching."""
    wf = get_workflow(wf_or_id) if isinstance(wf_or_id, str) else wf_or_id
    if not wf:
        return {"ok": False, "error": f"workflow not found: {wf_or_id}"}
    need_approval = bool(require_approval or wf.get("requires_approval"))
    if need_approval and not wf.get("approved") and wf.get("id") not in TEMPLATES:
        return {
            "ok": False,
            "awaiting_approval": True,
            "error": "workflow must be inspected and approved before execution",
            "workflow_id": wf.get("id"),
            "inspection": inspect_workflow(wf),
        }
    if condition_fn and not condition_fn(wf):
        return {"ok": True, "skipped": True, "reason": "condition evaluated false", "workflow_id": wf.get("id")}
    g = (goal or wf.get("name") or "Execute workflow").strip()
    node_meta = {}
    steps = []
    for n in wf.get("nodes") or []:
        node_meta[n["id"]] = dict(n)
        steps.append({
            **supervisor._make_step(
                n["id"], n.get("title", n["id"]), n.get("agent", "research"),
                n.get("depends_on"), n.get("parallel_group", "g1"),
                str(n.get("prompt_hint") or n.get("title") or g).replace("{goal}", g),
                requires_approval=bool(n.get("requires_approval")),
            ),
            "condition": n.get("condition", ""),
            "retry_max": int(n.get("retry_max", 1)),
            "optional": bool(n.get("optional", False)),
            "required": bool(n.get("required", not n.get("optional", False))),
        })

    from agx_env.intelligence.dag import validate_dag

    base_runner = runner or supervisor._default_step_runner
    dag_ok, dag_errs = validate_dag(steps)
    if not dag_ok:
        return {"ok": False, "error": "; ".join(dag_errs), "workflow_id": wf.get("id")}
    observed_outputs = {}
    skipped_nodes = []
    failed_required_nodes = []

    def gated_runner(step, prompt, **kw):
        sid = step["id"]
        meta = node_meta.get(sid, {})
        # If an upstream dependency failed, this node cannot falsely succeed.
        for dep in (step.get("depends_on") or []):
            if dep in failed_required_nodes:
                err_msg = f"upstream required node '{dep}' failed"
                failed_required_nodes.append(sid)
                return {"answer": "", "error": err_msg, "steps": []}
        cond = step.get("condition") or meta.get("condition") or ""
        if cond and not _eval_node_condition(cond, step.get("depends_on"), observed_outputs):
            if sid not in skipped_nodes:
                skipped_nodes.append(sid)
            out_msg = f"[SKIPPED_BY_CONDITION: {cond}]"
            observed_outputs[sid] = out_msg
            return {"answer": out_msg, "skipped": True, "error": "", "steps": []}
        res = base_runner(step, prompt, **kw)
        if isinstance(res, dict):
            if res.get("answer"):
                observed_outputs[sid] = res["answer"]
            if res.get("error") and not meta.get("optional", False) and sid not in failed_required_nodes:
                failed_required_nodes.append(sid)
        return res

    t0 = time.time()
    rid = run_id or f"wf_{wf.get('id', 'run')}_{int(time.time() * 1000)}"
    plan = {"plan_id": rid, "goal": g, "project": project or "", "steps": steps}
    res = supervisor.execute_plan(plan, approve=approve, runner=gated_runner, cwd=cwd, project=project,
                                  run_id=rid, pause_after=pause_after)
    for st in res.get("steps") or []:
        sid = st.get("id")
        if st.get("status") == "failed" and not node_meta.get(sid, {}).get("optional", False):
            if sid not in failed_required_nodes:
                failed_required_nodes.append(sid)
    if failed_required_nodes:
        res["ok"] = False
        if res.get("status") == "completed":
            res["status"] = "failed"
        res["failed_nodes"] = list(failed_required_nodes)
    res["workflow_id"] = wf.get("id")
    res["workflow_name"] = wf.get("name")
    res["version"] = int(wf.get("version") or 1)
    res["skipped_nodes"] = skipped_nodes
    _record_history({
        "run_id": rid,
        "workflow_id": wf.get("id"),
        "workflow_name": wf.get("name"),
        "version": res["version"],
        "status": res.get("status"),
        "ok": bool(res.get("ok")),
        "skipped_nodes": skipped_nodes,
        "failed_nodes": failed_required_nodes,
        "duration_ms": round((time.time() - t0) * 1000.0, 1),
        "ts": time.time(),
    })
    security.audit_event("workflow_run", {"workflow": wf.get("id"), "status": res.get("status"), "skipped": skipped_nodes, "failed": failed_required_nodes}, ok=res.get("ok", False), actor="workflows")
    return res

