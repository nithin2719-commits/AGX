#!/usr/bin/env python3
"""AGX 2.0 Central AI Supervisor: intent analysis, DAG task planning, concurrent execution,
result verification, intelligent retries, and checkpoint/resume orchestration.
"""
import concurrent.futures
import json
import os
import re
import threading
import time

import agent
import agentsys
import memory_os
import providers
import security

from agx_env.core.paths import home as _agx_home

BASE = _agx_home()

_PAUSE_REQUESTS = set()      # run ids asked to pause; the run stops before its next step
_LIVE = set()                # run ids executing in this process right now
_LIVE_LOCK = threading.Lock()
_STOP_PHRASES = re.compile(r"^(?:error|failed|i cannot|cannot complete|unable to)\b", re.I)
_DESTRUCTIVE_RE = re.compile(r"\b(?:delete|remove|wipe|drop\s+table|rm\s+-|shutdown|reboot|format|push\s+--force|deploy\s+prod|chmod\s+777)\b", re.I)


def _state_dir():
    d = os.path.join(os.environ.get("AGX_STATE_DIR") or os.path.join(BASE, "state"), "supervisor")
    os.makedirs(d, exist_ok=True)
    return d


def identify_gaps(goal, project=None, context=""):
    """Identify missing information, ambiguous targets, or prior incomplete session context."""
    text = (goal or "").strip()
    low = text.lower()
    gaps = []
    if re.search(r"\b(this repo|this project|the repo|the codebase|our app)\b", low) and not project:
        if not re.search(r"(/[A-Za-z0-9_.\-]+){2,}", text):
            gaps.append({"kind": "missing_project", "severity": "info",
                         "message": "Project slug or repository path not specified; will default to workspace discovery."})
    if re.search(r"\b(the file|the log|the pcap|the dump|the binary|this script)\b", low):
        if not re.search(r"(/[A-Za-z0-9_.\-]+|\b[A-Za-z0-9_\-]+\.(?:py|js|pcap|pcapng|log|json|db|bin|elf|png|jpg)\b)", text, re.I):
            gaps.append({"kind": "missing_artifact", "severity": "warn",
                         "message": "Specific file or artifact path not provided; initial triage must locate target files."})
    if re.search(r"\b(the api|the site|the endpoint|the website)\b", low):
        if not re.search(r"https?://|localhost|127\.0\.0\.1", low):
            gaps.append({"kind": "missing_url", "severity": "warn",
                         "message": "Target URL or host endpoint not provided."})
    try:
        prev = memory_os.resume_task_context(project=project or None)
        if prev.get("ok") and (prev.get("context") or {}).get("next_steps"):
            gaps.append({"kind": "prior_session", "severity": "info",
                         "message": f"Prior session '{prev['context']['session_id']}' has pending next steps."})
    except Exception:
        pass
    return gaps


def analyze_request(goal, project=None, offline=None):
    """Classify complexity, workspaces, specialist roles, risk, and optimal model profile."""
    text = (goal or "").strip()
    low = text.lower()
    off = providers.is_offline() if offline is None else bool(offline)

    workspaces = []
    if re.search(r"\b(code|codebase|bug|fix|test|tests|git|diff|refactor|repo|repository|function|module|build|compile|python|js|rust|api)\b", low):
        workspaces.append("dev")
    if re.search(r"\b(research|paper|arxiv|compare|sources|survey|trend|github|docs|learn)\b", low):
        workspaces.append("research")
    if re.search(r"\b(ctf|forensic|forensics|pcap|hash|exploit|vuln|reverse|crypto|osint|log|logs|malware|security)\b", low):
        workspaces.append("cyber")
    if re.search(r"\b(cpu|ram|gpu|vram|disk|system|resources|hardware|systemd|service|services|process|processes|hyprland|window|volume|brightness|arch|pacman|launch)\b", low):
        workspaces.append("system")
    if re.search(r"\b(task|tasks|todo|reminder|reminders|note|notes|routine|schedule|watch|calendar|personal)\b", low):
        workspaces.append("personal")
    if not workspaces:
        workspaces = ["dev" if project else "research"]

    connectors = len(re.findall(r"\b(and then|after that|and|also|plus|finally|compare|verify|review|test)\b|[,;\n]", low))
    words = len(text.split())
    if len(workspaces) >= 2 or connectors >= 2 or words >= 16:
        complexity = "complex"
    elif connectors >= 1 or words >= 7:
        complexity = "moderate"
    else:
        complexity = "simple"

    profile = "local" if off else (
        "local" if "cyber" in workspaces else
        "coding" if "dev" in workspaces else
        "fast" if complexity == "simple" and "system" in workspaces else
        "reasoning" if complexity == "complex" else
        "balanced"
    )
    risk = "high" if _DESTRUCTIVE_RE.search(text) else ("medium" if any(w in workspaces for w in ("dev", "cyber", "system")) else "low")
    return {
        "goal": text,
        "complexity": complexity,
        "workspaces": workspaces,
        "profile": profile,
        "offline": off,
        "risk": risk,
        "project": project or "",
    }


def _make_step(sid, title, role, depends_on=None, parallel_group="g1", prompt_hint="",
               verify_hint="nonempty", requires_approval=False, timeout_s=120.0):
    spec = agentsys.get_agent(role) or agentsys.get_agent("research")
    return {
        "id": sid,
        "title": title,
        "agent": role,
        "depends_on": list(depends_on or []),
        "parallel_group": parallel_group,
        "tools": list(spec.get("tools") or []),
        "allow_write": bool(spec.get("allow_write")),
        "allow_exec": bool(spec.get("allow_exec")),
        "profile": spec.get("default_profile", "balanced"),
        "prompt_hint": prompt_hint,
        "verify_hint": verify_hint,
        "requires_approval": bool(requires_approval),
        "timeout_s": float(timeout_s or 120.0),
        "retry_max": 1,
        "status": "pending",
    }


def build_plan(goal, project=None, context="", offline=None, max_tasks=6):
    """Build a structured, inspectable DAG plan matched to domain, gaps, workload, and AGX capabilities."""
    analysis = analyze_request(goal, project=project, offline=offline)
    gaps = identify_gaps(goal, project=project, context=context)
    ws = analysis["workspaces"]
    comp = analysis["complexity"]
    high_risk = analysis["risk"] == "high"
    steps = []

    if comp == "simple" and len(ws) == 1:
        role_map = {"dev": "coding", "research": "research", "cyber": "ctf_analysis",
                    "system": "linux_admin", "personal": "project_management"}
        r = role_map.get(ws[0]) or agentsys.select_specialist(goal)[0]
        spec = agentsys.get_agent(r) or {}
        need_ap = high_risk and bool(spec.get("allow_write") or spec.get("allow_exec"))
        steps.append(_make_step("s1", f"Execute task via {r}", r, [], "g1",
                                f"Complete the request concisely using authorized tools: {goal}",
                                requires_approval=need_ap))
    else:
        if "cyber" in ws:
            steps.append(_make_step("triage", "Inspect artifacts & triage surface", "forensics", [], "g1",
                                    f"Inspect target files, metadata, hashes, or logs (read-only first) for: {goal}"))
            steps.append(_make_step("analyze", "Analyze vulnerability or encoding hypothesis", "ctf_analysis", ["triage"], "g2",
                                    f"Using triage evidence, investigate and test solving steps for: {goal}"))
            steps.append(_make_step("review", "Verify findings & write investigation summary", "documentation", ["analyze"], "g3",
                                    f"Consolidate verified evidence, hashes, and defensive/solve summary for: {goal}"))
        elif "dev" in ws:
            steps.append(_make_step("map", "Explore repo & gather requirements", "research", [], "g1",
                                    f"Map relevant codebase modules, constraints, and docs for: {goal}"))
            if "system" in ws:
                steps.append(_make_step("env", "Check system/runtime environment", "linux_admin", [], "g1",
                                        f"Check runtime dependencies, services, and resource limits for: {goal}"))
            deps_impl = ["map", "env"] if "system" in ws else ["map"]
            steps.append(_make_step("build", "Implement & debug changes", "coding", deps_impl, "g2",
                                    f"Implement minimal modular code/commands needed for: {goal}",
                                    requires_approval=high_risk))
            steps.append(_make_step("verify", "Run checks, review & verify results", "code_review", ["build"], "g3",
                                    f"Review changes, check syntax/tests, and verify edge cases for: {goal}"))
        else:
            steps.append(_make_step("gather", "Gather sources & local memory", "research", [], "g1",
                                    f"Collect sources, facts, and project context for: {goal}"))
            if "research" in ws or "personal" in ws or "system" in ws:
                sec_role = "linux_admin" if "system" in ws else ("data_analysis" if "data" in goal.lower() else "documentation")
                steps.append(_make_step("analyze", f"Secondary analysis via {sec_role}", sec_role, [], "g1",
                                        f"Analyze quantitative/system aspects in parallel for: {goal}"))
                steps.append(_make_step("synthesize", "Consolidate final structured answer", "project_management", ["gather", "analyze"], "g2",
                                        f"Consolidate verified facts cleanly with citations/next actions for: {goal}"))
            else:
                steps.append(_make_step("synthesize", "Verify & consolidate answer", "code_review", ["gather"], "g2",
                                        f"Verify findings cleanly for: {goal}"))

    steps = steps[:max(1, int(max_tasks or 6))]
    plan_id = f"plan_{int(time.time() * 1000)}_{os.urandom(2).hex()}"
    return {
        "plan_id": plan_id,
        "goal": goal[:500],
        "project": project or "",
        "analysis": analysis,
        "gaps": gaps,
        "context_preview": (memory_os.select_context(goal, budget_chars=1200, project=project).get("text") or ""),
        "steps": steps,
        "created_at": time.time(),
    }


def verify_output(step, text, raw_res=None):
    """Detect failed, empty, refused, unbacked-promise, or unverifiable subtask results."""
    from agx_env.automation.job_runner import detect_unbacked_promise
    from agx_env.intelligence.dag import verify_evidence

    res = dict(raw_res or {})
    if "answer" not in res and "text" not in res:
        res["answer"] = text
    cleaned = (text or "").strip()
    if len(cleaned) < 8 and not res.get("error"):
        return False, "empty or trivially short agent output"
    promise = detect_unbacked_promise(cleaned, active_job_ids=res.get("active_job_ids"))
    if promise.get("unbacked_promise"):
        return False, promise.get("note") or "unbacked background promise without tracked job ID"
    ok, reason, _meta = verify_evidence(step or {}, res, require_tool_evidence=False)
    return ok, reason


def _adapt_plan(step, ans, raw_res, steps, step_map, done_ids, goal, rid):
    """Adjust downstream plan dynamically if an agent uncovers unexpected errors or artifacts."""
    added = []
    if len(steps) >= 10:
        return added
    existing_ids = set(step_map.keys())
    sid = step["id"]
    low = (ans or "").lower()
    needs_dbg = ("[needs_debug]" in low or (
        step["agent"] in ("research", "coding", "code_review")
        and re.search(r"\b(unexpected regression|traceback|failing test|unhandled exception|syntaxerror)\b", low)
    ))
    dbg_id = f"adapt_dbg_{sid}"
    if needs_dbg and dbg_id not in existing_ids and step["agent"] != "debugging":
        new_step = _make_step(
            dbg_id, f"Diagnose & fix issue discovered in {sid}", "debugging",
            depends_on=[sid], parallel_group="adapt",
            prompt_hint=f"Diagnose and resolve issue uncovered in {sid}: {ans[:400]}",
        )
        # Rewire uncompleted downstream steps that depended on `sid` to wait for debugging step
        for other in steps:
            if other["id"] not in done_ids and other["id"] != dbg_id and sid in (other.get("depends_on") or []):
                other["depends_on"] = [dbg_id if d == sid else d for d in other["depends_on"]]
        steps.append(new_step)
        step_map[dbg_id] = new_step
        added.append({"step": new_step, "reason": "unexpected failure/bug discovered"})
        security.emit_os_event("supervisor.replan", {"added_step": dbg_id, "agent": "debugging", "after": sid}, run_id=rid)
    return added


def _default_step_runner(step, prompt, approve=None, cwd=None, project=None, run_id=""):
    """Default AGX agent runner honoring agent permissions, policy, cancellation, and profile routing."""
    spec = agentsys.get_agent(step["agent"]) or {}
    tools = list(step.get("tools") or [])
    allow_w = bool(step.get("allow_write", spec.get("allow_write")))
    allow_e = bool(step.get("allow_exec", spec.get("allow_exec")))

    def scoped_approve(tool_name, args):
        if run_id and security.is_cancelled(run_id):
            return False
        ok, _ = security.check_tool_policy(
            tool_name, args, allowed_tools=tools if tools else None,
            allow_write=allow_w, allow_exec=allow_e, approve=approve,
        )
        return ok

    scoped_approve.cancelled = lambda: bool(run_id and security.is_cancelled(run_id))

    mcfg = providers.agent_model(step["agent"])
    quick = step.get("profile") == "fast"
    text_parts, steps_log, err, model_used = [], [], "", ""
    msgs = [{"role": "user", "content": f"{spec.get('prompt', '')}\n\n{prompt}"}]
    for ev, val in agent.run(
        msgs, tools=tools, approve=scoped_approve, cwd=cwd, max_steps=6, project=project, quick=quick
    ):
        if run_id and security.is_cancelled(run_id):
            return {"answer": "".join(text_parts).strip(), "steps": steps_log, "error": "cancelled", "model": model_used, "cancelled": True}
        if ev == "model":
            model_used = val or (mcfg.get("model") or "")
        elif ev == "delta":
            text_parts.append(val)
        elif ev == "tool":
            steps_log.append(str(val))
        elif ev == "error":
            err = str(val)
    return {"answer": "".join(text_parts).strip(), "steps": steps_log, "error": err, "model": model_used}


def _checkpoint_path(run_id):
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(run_id or "run")).strip("_.") or "run"
    return os.path.join(_state_dir(), f"{safe}.json")


def _save_checkpoint(run_id, payload):
    p = _checkpoint_path(run_id)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    os.replace(tmp, p)


def load_checkpoint(run_id):
    p = _checkpoint_path(run_id)
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def list_runs(limit=25):
    d = _state_dir()
    rows = []
    for fn in sorted(os.listdir(d), reverse=True):
        if not fn.endswith(".json"):
            continue
        try:
            with open(os.path.join(d, fn), encoding="utf-8") as fh:
                rec = json.load(fh)
            rows.append({
                "run_id": rec.get("run_id"),
                "goal": (rec.get("goal") or "")[:140],
                "project": rec.get("project", ""),
                "status": rec.get("status", "unknown"),
                "completed_steps": len(rec.get("done_ids") or []),
                "total_steps": len(rec.get("steps") or []),
                "pending_approval": rec.get("pending_approval", ""),
                "pause_requested": rec.get("status") == "running" and rec.get("run_id") in _PAUSE_REQUESTS,
                "updated_at": rec.get("updated_at", 0),
            })
        except Exception:
            continue
        if len(rows) >= limit:
            break
    return rows


def approve_step(run_id, step_id=None, approve_all=False):
    """Grant human checkpoint approval on a paused run so resume_run can continue."""
    ckpt = load_checkpoint(run_id)
    if not ckpt:
        return {"ok": False, "error": "run not found"}
    approved = list(ckpt.get("approved_ids") or [])
    if approve_all:
        for s in ckpt.get("steps") or []:
            if s["id"] not in approved:
                approved.append(s["id"])
    else:
        target = step_id or ckpt.get("pending_approval")
        if target and target not in approved:
            approved.append(target)
    ckpt["approved_ids"] = approved
    ckpt["pending_approval"] = ""
    if ckpt.get("status") == "awaiting_approval":
        ckpt["status"] = "paused"
    ckpt["updated_at"] = time.time()
    _save_checkpoint(run_id, ckpt)
    security.audit_event("supervisor_approved", {"run_id": run_id, "approved_ids": approved}, actor="user", risk="medium")
    security.emit_os_event("supervisor.approved", {"approved_ids": approved}, run_id=run_id)
    return {"ok": True, "run_id": run_id, "approved_ids": approved, "status": ckpt["status"]}


def pause_run(run_id):
    """Ask a running run to stop before its next step. Steps already running finish first."""
    ckpt = load_checkpoint(run_id)
    if not ckpt or ckpt.get("status") != "running":
        return {"ok": False, "error": "only a running run can be paused", "status": (ckpt or {}).get("status", "unknown")}
    _PAUSE_REQUESTS.add(run_id)
    security.audit_event("supervisor_pause_requested", {"run_id": run_id}, actor="user")
    return {"ok": True, "run_id": run_id, "msg": "pausing after the current step"}


def cancel_run(run_id, reason="cancelled by user"):
    """Request cancellation for a live run and mark persisted checkpoint if not finished."""
    res = security.request_cancel(run_id, reason=reason)
    ckpt = load_checkpoint(run_id)
    if ckpt and ckpt.get("status") not in ("completed", "failed", "cancelled"):
        ckpt["status"] = "cancelled"
        ckpt["cancel_reason"] = str(reason or "cancelled")[:160]
        ckpt["updated_at"] = time.time()
        _save_checkpoint(run_id, ckpt)
    return res


def recover_interrupted_runs(stale_after_s=15.0):
    """Detect orphaned runs left in `running` state after process crash and mark them `interrupted`."""
    d = _state_dir()
    now = time.time()
    recovered = []
    for fn in sorted(os.listdir(d), reverse=True):
        if not fn.endswith(".json"):
            continue
        p = os.path.join(d, fn)
        try:
            with open(p, encoding="utf-8") as fh:
                rec = json.load(fh)
        except Exception:
            continue
        if rec.get("status") == "running" and (now - float(rec.get("updated_at") or 0)) >= stale_after_s:
            rec["status"] = "interrupted"
            rec["updated_at"] = now
            _save_checkpoint(rec.get("run_id") or fn[:-5], rec)
            recovered.append({"run_id": rec.get("run_id"), "goal": (rec.get("goal") or "")[:120], "done": len(rec.get("done_ids") or [])})
    if recovered:
        security.emit_os_event("supervisor.recovered_scan", {"count": len(recovered)})
    return recovered


def execute_plan(plan, approve=None, runner=None, cwd=None, project=None, max_workers=3,
                 run_id=None, pause_after=None, step_timeout=120.0, adaptive=True):
    """Run the plan, unless that run is already running here: two copies would redo each other's steps."""
    rid = run_id or plan.get("plan_id") or f"sup_{int(time.time() * 1000)}"
    with _LIVE_LOCK:
        if rid in _LIVE:
            return {"ok": False, "run_id": rid, "status": "running", "error": "this run is already running", "results": {}}
        _LIVE.add(rid)
    try:
        return _execute_plan(plan, approve=approve, runner=runner, cwd=cwd, project=project, max_workers=max_workers,
                             run_id=rid, pause_after=pause_after, step_timeout=step_timeout, adaptive=adaptive)
    finally:
        with _LIVE_LOCK:
            _LIVE.discard(rid)


def _execute_plan(plan, approve=None, runner=None, cwd=None, project=None, max_workers=3,
                  run_id=None, pause_after=None, step_timeout=120.0, adaptive=True):
    """Execute a DAG plan with pre-flight validation, dependency ordering, timeouts, approvals, cancellation, and checkpoints."""
    from agx_env.intelligence.dag import validate_dag

    steps = [dict(s) for s in (plan.get("steps") or [])]
    if not steps:
        return {"ok": False, "error": "plan has no steps", "results": {}}
    dag_ok, dag_errs = validate_dag(steps)
    if not dag_ok:
        return {"ok": False, "error": "; ".join(dag_errs), "results": {}}
    rid = run_id or plan.get("plan_id") or f"sup_{int(time.time() * 1000)}"
    proj = project or plan.get("project") or ""
    ckpt = load_checkpoint(rid) or {}
    if ckpt.get("steps") and len(ckpt["steps"]) >= len(steps) and ckpt.get("adaptations"):
        steps = [dict(s) for s in ckpt["steps"]]
    outputs = dict(ckpt.get("outputs") or {})
    done_ids = list(ckpt.get("done_ids") or [])
    approved_ids = list(ckpt.get("approved_ids") or [])
    timeline = list(ckpt.get("timeline") or [])
    adaptations = list(ckpt.get("adaptations") or [])
    step_map = {s["id"]: s for s in steps}
    for s in steps:
        if s["id"] in done_ids:
            s["status"] = "done"
        elif ckpt and s.get("status") in ("failed", "cancelled", "running"):
            s["status"] = "pending"          # a resume: a step that failed or was cut short gets another go
            s.pop("error", None)

    run_fn = runner or _default_step_runner
    mem_ctx = memory_os.select_context(plan.get("goal", ""), budget_chars=1800, project=proj or None).get("text") or ""
    security.audit_event("supervisor_start", {"run_id": rid, "goal": plan.get("goal", "")[:140], "steps": len(steps)}, actor="supervisor")
    security.emit_os_event("supervisor.start", {"goal": plan.get("goal", "")[:140], "steps": len(steps)}, run_id=rid)

    paused = False
    awaiting_approval = ""
    cancelled = False
    failed = False
    state_lock = threading.Lock()
    t_run_start = time.time()

    def run_single(step):
        sid = step["id"]
        role = step["agent"]
        if security.is_cancelled(rid):
            return False, "", "cancelled", {"cancelled": True}

        from agx_env.intelligence.workforce import DEFAULT_LEDGER, WORKSPACE_LOCKS

        step_paths = [str(p) for p in (step.get("paths") or step.get("files") or []) if str(p).strip()]
        if step_paths:
            ok_lock, conflicts = WORKSPACE_LOCKS.claim(sid, step_paths, task_id=sid)
            if not ok_lock:
                return False, "", f"workspace file conflict: {', '.join(conflicts)}", {}
        ok_turn, turn_reason = DEFAULT_LEDGER.acquire_turn(
            role, hops=0, wait=float(step.get("timeout_s") or step_timeout), cancelled=lambda: security.is_cancelled(rid))
        if not ok_turn:
            if step_paths:
                WORKSPACE_LOCKS.release(sid)
            if security.is_cancelled(rid):
                return False, "", security.cancel_reason(rid) or "cancelled", {"cancelled": True}
            return False, "", f"agent budget limit: {turn_reason}", {}
        try:
            with state_lock:
                findings_for_handoff = [
                    {"agent": step_map[d]["agent"], "claim": str(outputs.get(d, ""))[:300]}
                    for d in (step.get("depends_on") or []) if d in outputs and d in step_map
                ]
                dep_ctx = "\n\n".join(
                    f"[From {step_map[d]['agent']}/{d}]:\n{str(outputs.get(d, ''))[:1800]}"
                    for d in (step.get("depends_on") or []) if d in outputs and d in step_map
                )
            if step.get("depends_on") and findings_for_handoff:
                agentsys.handoff(step_map[step["depends_on"][0]]["agent"], role, rid, plan.get("goal", ""), findings=findings_for_handoff)
            base_prompt = (
                f"Overall Goal: {plan.get('goal', '')}\n"
                + (f"Shared Memory Context:\n{mem_ctx}\n\n" if mem_ctx else "")
                + (f"Upstream Handoffs:\n{dep_ctx}\n\n" if dep_ctx else "")
                + f"Your Subtask ({sid}): {step.get('prompt_hint') or step['title']}"
            )
            max_try = max(1, int(step.get("retry_max", 1)) + 1)
            last_err = ""
            for attempt in range(max_try):
                if security.is_cancelled(rid):
                    return False, "", security.cancel_reason(rid) or "cancelled", {"cancelled": True}
                t0 = time.time()
                agentsys.set_agent_state(role, "running" if attempt == 0 else "retrying", step["title"], run_id=rid)
                prompt = base_prompt if attempt == 0 else (
                    base_prompt + f"\n\nPrevious attempt #{attempt} failed verification ({last_err}). Fix the specific gap and return complete verified output."
                )
                call_kw = {"approve": approve, "cwd": cwd, "project": proj or None}
                if run_fn is _default_step_runner:
                    call_kw["run_id"] = rid
                try:
                    res = security.run_with_timeout(
                        run_fn, float(step.get("timeout_s") or step_timeout),
                        step, prompt, **call_kw,
                    )
                except TimeoutError as te:
                    res = {"answer": "", "error": str(te), "steps": [], "model": ""}
                except Exception as exc:
                    res = {"answer": "", "error": str(exc), "steps": [], "model": ""}
                t1 = time.time()
                dt_ms = (t1 - t0) * 1000.0
                if isinstance(res, dict) and res.get("cancelled"):
                    return False, "", "cancelled", {"cancelled": True}
                ans = (res.get("answer") or "").strip() if isinstance(res, dict) else ""
                ok, reason = verify_output(step, ans, res if isinstance(res, dict) else {})
                model_used = (res.get("model") or "") if isinstance(res, dict) else ""
                tools_used = list(res.get("steps") or []) if isinstance(res, dict) else []
                agentsys.record_agent_perf(role, ok=ok, duration_ms=dt_ms, error="" if ok else reason,
                                           task=step["title"], run_id=rid, model=model_used)
                with state_lock:
                    timeline.append({
                        "step_id": sid,
                        "title": step["title"],
                        "agent": role,
                        "attempt": attempt + 1,
                        "started_at": round(t0, 3),
                        "ended_at": round(t1, 3),
                        "duration_ms": round(dt_ms, 1),
                        "model": model_used,
                        "tools": tools_used,
                        "ok": ok,
                        "error": "" if ok else reason,
                    })
                if ok:
                    agentsys.send_message(role, "supervisor", f"completed:{sid}", ans[:800], run_id=rid)
                    agentsys.record_finding(rid, role, ans[:700], evidence=tools_used[:5], topic=sid, verdict="ok")
                    security.emit_os_event("supervisor.step_done", {"step_id": sid, "agent": role, "model": model_used, "duration_ms": round(dt_ms, 1)}, run_id=rid, agent=role)
                    return True, ans, "", res
                last_err = reason
                security.emit_os_event("supervisor.step_retry", {"step_id": sid, "attempt": attempt + 1, "error": reason}, run_id=rid, agent=role, level="warn")
            security.emit_os_event("supervisor.step_failed", {"step_id": sid, "agent": role, "error": last_err}, run_id=rid, agent=role, level="error")
            return False, "", last_err, {}
        finally:
            DEFAULT_LEDGER.release_turn()
            if step_paths:
                WORKSPACE_LOCKS.release(sid)

    # Saved before the first step, so a run can be listed, paused, cancelled or recovered while step one is running.
    _PAUSE_REQUESTS.discard(rid)
    _save_checkpoint(rid, {"run_id": rid, "goal": plan.get("goal", ""), "project": proj, "analysis": plan.get("analysis") or {},
                           "gaps": plan.get("gaps") or [], "status": "running", "approved_ids": approved_ids, "done_ids": done_ids,
                           "outputs": outputs, "steps": steps, "timeline": timeline, "adaptations": adaptations, "updated_at": time.time()})
    security.emit_os_event("supervisor.tracked", {}, run_id=rid)          # the run can now be listed and paused

    while len(done_ids) < len(steps) and not failed and not paused and not awaiting_approval and not cancelled:
        if security.is_cancelled(rid):
            cancelled = True
            break
        if rid in _PAUSE_REQUESTS:
            paused = True
            break

        ready = [
            s for s in steps
            if s["id"] not in done_ids and s.get("status") != "failed"
            and all(dep in done_ids for dep in (s.get("depends_on") or []))
        ]
        if not ready:
            failed = True
            break

        # Enforce explicit human approval checkpoints before mutating/sensitive steps
        blocked_gate = None
        for s in ready:
            if s.get("requires_approval") and s["id"] not in approved_ids:
                if approve and approve(f"step:{s['id']}", {"title": s["title"], "agent": s["agent"], "goal": plan.get("goal", "")}):
                    approved_ids.append(s["id"])
                else:
                    blocked_gate = s["id"]
                    s["status"] = "awaiting_approval"
                    break
        if blocked_gate:
            awaiting_approval = blocked_gate
            _save_checkpoint(rid, {
                "run_id": rid,
                "goal": plan.get("goal", ""),
                "project": proj,
                "analysis": plan.get("analysis") or {},
                "gaps": plan.get("gaps") or [],
                "status": "awaiting_approval",
                "pending_approval": blocked_gate,
                "approved_ids": approved_ids,
                "done_ids": done_ids,
                "outputs": outputs,
                "steps": steps,
                "timeline": timeline,
                "adaptations": adaptations,
                "updated_at": time.time(),
            })
            security.emit_os_event("supervisor.awaiting_approval", {"step_id": blocked_gate}, run_id=rid, level="warn")
            break

        batch_results = {}
        if len(ready) == 1 or max_workers <= 1:
            for s in ready:
                batch_results[s["id"]] = run_single(s)
        else:
            with concurrent.futures.ThreadPoolExecutor(max_workers=min(max_workers, len(ready))) as pool:
                futs = {pool.submit(run_single, s): s for s in ready}
                for fut in concurrent.futures.as_completed(futs):
                    s = futs[fut]
                    try:
                        batch_results[s["id"]] = fut.result()
                    except Exception as e:
                        batch_results[s["id"]] = (False, "", str(e), {})

        for s in ready:
            sid = s["id"]
            ok, ans, err, meta = batch_results[sid]
            if isinstance(meta, dict) and meta.get("cancelled"):
                s["status"] = "cancelled"
                cancelled = True
                continue
            if ok:
                s["status"] = "done"
                outputs[sid] = ans
                if sid not in done_ids:
                    done_ids.append(sid)
                if adaptive:
                    added = _adapt_plan(s, ans, meta, steps, step_map, done_ids, plan.get("goal", ""), rid)
                    adaptations.extend([{"after": sid, "added": a["step"]["id"], "reason": a["reason"]} for a in added])
            else:
                s["status"] = "failed"
                s["error"] = err
                failed = True
            st_now = (
                "cancelled" if cancelled else
                ("paused" if (pause_after and sid == pause_after and ok) else ("failed" if failed else "running"))
            )
            _save_checkpoint(rid, {
                "run_id": rid,
                "goal": plan.get("goal", ""),
                "project": proj,
                "analysis": plan.get("analysis") or {},
                "gaps": plan.get("gaps") or [],
                "status": st_now,
                "approved_ids": approved_ids,
                "done_ids": done_ids,
                "outputs": outputs,
                "steps": steps,
                "timeline": timeline,
                "adaptations": adaptations,
                "updated_at": time.time(),
            })
            if pause_after and sid == pause_after and ok:
                paused = True

    _PAUSE_REQUESTS.discard(rid)
    if cancelled:
        final_status = "cancelled"
        security.clear_cancel(rid)
    elif awaiting_approval:
        final_status = "awaiting_approval"
    elif paused:
        final_status = "paused"
    elif failed:
        final_status = "failed"
    else:
        final_status = "completed"

    consolidated = "\n\n".join(
        f"### {step_map[sid]['title']} ({step_map[sid]['agent']})\n{outputs[sid]}"
        for sid in done_ids if sid in outputs and sid in step_map
    )
    last_step_id = steps[-1]["id"]
    summary_answer = outputs.get(last_step_id, "") if (final_status == "completed" and last_step_id in outputs) else consolidated
    findings = agentsys.list_findings(run_id=rid)
    conflicts = agentsys.detect_conflicts(findings)
    total_ms = round((time.time() - t_run_start) * 1000.0, 1)
    models_used = sorted({t["model"] for t in timeline if t.get("model")})
    tools_used = []
    for t in timeline:
        for tool in t.get("tools") or []:
            if tool not in tools_used:
                tools_used.append(tool)

    summary_meta = {
        "duration_ms": total_ms,
        "models_used": models_used,
        "tools_used": tools_used,
        "steps_done": len(done_ids),
        "steps_total": len(steps),
        "adaptations_count": len(adaptations),
        "conflicts_count": len(conflicts),
    }
    record = {
        "ok": final_status == "completed",
        "run_id": rid,
        "goal": plan.get("goal", ""),
        "project": proj,
        "analysis": plan.get("analysis") or {},
        "gaps": plan.get("gaps") or [],
        "status": final_status,
        "pending_approval": awaiting_approval,
        "approved_ids": approved_ids,
        "done_ids": done_ids,
        "outputs": outputs,
        "steps": steps,
        "timeline": timeline,
        "adaptations": adaptations,
        "conflicts": conflicts,
        "summary_meta": summary_meta,
        "answer": summary_answer or consolidated,
        "consolidated": consolidated,
        "messages": agentsys.read_messages(run_id=rid),
        "updated_at": time.time(),
    }
    _save_checkpoint(rid, record)
    if final_status == "completed":
        memory_os.save_task_context(
            rid, project=proj or "agx", goal=plan.get("goal", ""),
            summary=(summary_answer or consolidated)[:600],
            next_steps=[], run_id=rid,
        )
    elif final_status in ("paused", "awaiting_approval"):
        remaining = [s["title"] for s in steps if s["id"] not in done_ids]
        memory_os.save_task_context(
            rid, project=proj or "agx", goal=plan.get("goal", ""),
            summary=f"Run {final_status}; {len(done_ids)}/{len(steps)} steps finished.",
            next_steps=remaining, run_id=rid,
        )
    security.audit_event("supervisor_finish", {"run_id": rid, "status": final_status, "done": len(done_ids)}, ok=(final_status not in ("failed", "cancelled")), actor="supervisor")
    security.emit_os_event("supervisor.finish", {"status": final_status, **summary_meta}, run_id=rid, level="info" if final_status == "completed" else "warn")
    return record


def resume_run(run_id, approve=None, runner=None, cwd=None, project=None, max_workers=3, approve_pending=False,
               restart=False):
    """Resume a paused, interrupted, failed or approved run from its persisted checkpoint. Finished steps are
    kept; steps that failed or were cut short run again. A run the user cancelled stays cancelled unless
    restart=True says to run it again."""
    ckpt = load_checkpoint(run_id)
    if not ckpt:
        return {"ok": False, "error": f"checkpoint not found for '{run_id}'"}
    if ckpt.get("status") == "cancelled":
        if not restart:
            return {"ok": False, "run_id": run_id, "status": "cancelled",
                    "error": "this run was cancelled; run it again with restart=True"}
        security.clear_cancel(run_id)
    if approve_pending and ckpt.get("pending_approval"):
        approve_step(run_id, ckpt["pending_approval"])
        ckpt = load_checkpoint(run_id) or ckpt
    plan = {
        "plan_id": ckpt.get("run_id") or run_id,
        "goal": ckpt.get("goal") or "",
        "project": project or ckpt.get("project") or "",
        "analysis": ckpt.get("analysis") or {},
        "gaps": ckpt.get("gaps") or [],
        "steps": ckpt.get("steps") or [],
    }
    return execute_plan(plan, approve=approve, runner=runner, cwd=cwd, project=plan["project"] or None,
                        max_workers=max_workers, run_id=run_id)


def supervise(goal, project=None, cwd=None, approve=None, runner=None, execute=True, offline=None, run_id=None):
    """End-to-end supervisor entry: analyze -> identify gaps -> build plan -> execute & consolidate."""
    plan = build_plan(goal, project=project, offline=offline)
    if not execute:
        return {"ok": True, "planned_only": True, "plan": plan}
    res = execute_plan(plan, approve=approve, runner=runner, cwd=cwd, project=project, run_id=run_id)
    res["plan"] = plan
    return res

