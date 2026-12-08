#!/usr/bin/env python3
"""AGX 2.0 Central AI Supervisor: intent analysis, DAG task planning, concurrent execution,
result verification, intelligent retries, and checkpoint/resume orchestration.
"""
import concurrent.futures
import json
import os
import re
import time

import agent
import agentsys
import memory_os
import providers
import security

BASE = os.path.dirname(os.path.abspath(__file__))

_STOP_PHRASES = re.compile(r"^(?:error|failed|i cannot|cannot complete|unable to)\b", re.I)


def _state_dir():
    d = os.path.join(os.environ.get("AGX_STATE_DIR") or os.path.join(BASE, "state"), "supervisor")
    os.makedirs(d, exist_ok=True)
    return d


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
    risk = "medium" if any(w in workspaces for w in ("dev", "cyber", "system")) else "low"
    return {
        "goal": text,
        "complexity": complexity,
        "workspaces": workspaces,
        "profile": profile,
        "offline": off,
        "risk": risk,
        "project": project or "",
    }


def _make_step(sid, title, role, depends_on=None, parallel_group="g1", prompt_hint="", verify_hint="nonempty"):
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
        "retry_max": 1,
        "status": "pending",
    }


def build_plan(goal, project=None, context="", offline=None, max_tasks=6):
    """Build a structured, inspectable DAG plan matched to domain & actual AGX capabilities."""
    analysis = analyze_request(goal, project=project, offline=offline)
    ws = analysis["workspaces"]
    comp = analysis["complexity"]
    steps = []

    if comp == "simple" and len(ws) == 1:
        role_map = {"dev": "coding", "research": "research", "cyber": "ctf_analysis",
                    "system": "linux_admin", "personal": "project_management"}
        r = role_map.get(ws[0], "research")
        steps.append(_make_step("s1", f"Execute task via {r}", r, [], "g1",
                                f"Complete the request concisely using authorized tools: {goal}"))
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
                                    f"Implement minimal modular code/commands needed for: {goal}"))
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
        "analysis": analysis,
        "context_preview": (memory_os.select_context(goal, budget_chars=1200, project=project).get("text") or ""),
        "steps": steps,
        "created_at": time.time(),
    }


def verify_output(step, text, raw_res=None):
    """Detect failed, empty, refused, or error subtask results before downstream consumption."""
    res = raw_res or {}
    if res.get("error"):
        return False, str(res["error"])[:200]
    cleaned = (text or "").strip()
    if len(cleaned) < 8:
        return False, "empty or trivially short agent output"
    first_line = cleaned.splitlines()[0].strip()
    if _STOP_PHRASES.match(first_line) and len(cleaned) < 160:
        return False, f"agent reported failure: {first_line[:120]}"
    return True, "ok"


def _default_step_runner(step, prompt, approve=None, cwd=None, project=None):
    """Default AGX agent runner honoring agent permissions, policy, and profile routing."""
    spec = agentsys.get_agent(step["agent"]) or {}
    tools = list(step.get("tools") or [])
    allow_w = bool(step.get("allow_write", spec.get("allow_write")))
    allow_e = bool(step.get("allow_exec", spec.get("allow_exec")))

    def scoped_approve(tool_name, args):
        ok, reason = security.check_tool_policy(
            tool_name, args, allowed_tools=tools if tools else None,
            allow_write=allow_w, allow_exec=allow_e, approve=approve,
        )
        return ok

    # Respect per-agent configured model override cleanly
    mcfg = providers.agent_model(step["agent"])
    quick = step.get("profile") == "fast"
    text_parts, steps_log, err, model_used = [], [], "", ""
    msgs = [{"role": "user", "content": f"{spec.get('prompt', '')}\n\n{prompt}"}]
    for ev, val in agent.run(
        msgs, tools=tools, approve=scoped_approve, cwd=cwd, max_steps=6, project=project, quick=quick
    ):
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
            rec = json.load(open(os.path.join(d, fn), encoding="utf-8"))
            rows.append({
                "run_id": rec.get("run_id"),
                "goal": (rec.get("goal") or "")[:140],
                "status": rec.get("status", "unknown"),
                "completed_steps": len(rec.get("done_ids") or []),
                "total_steps": len(rec.get("steps") or []),
                "updated_at": rec.get("updated_at", 0),
            })
        except Exception:
            continue
        if len(rows) >= limit:
            break
    return rows


def execute_plan(plan, approve=None, runner=None, cwd=None, project=None, max_workers=3, run_id=None, pause_after=None):
    """Execute a DAG plan with dependency ordering, safe concurrency, verification, retries, and checkpoints."""
    steps = [dict(s) for s in (plan.get("steps") or [])]
    if not steps:
        return {"ok": False, "error": "plan has no steps", "results": {}}
    rid = run_id or plan.get("plan_id") or f"sup_{int(time.time() * 1000)}"
    ckpt = load_checkpoint(rid) or {}
    outputs = dict(ckpt.get("outputs") or {})
    done_ids = list(ckpt.get("done_ids") or [])
    step_map = {s["id"]: s for s in steps}
    for s in steps:
        if s["id"] in done_ids:
            s["status"] = "done"

    run_fn = runner or _default_step_runner
    mem_ctx = memory_os.select_context(plan.get("goal", ""), budget_chars=1800, project=project).get("text") or ""
    security.audit_event("supervisor_start", {"run_id": rid, "goal": plan.get("goal", "")[:140], "steps": len(steps)}, actor="supervisor")

    paused = False
    failed = False

    def run_single(step):
        sid = step["id"]
        role = step["agent"]
        dep_ctx = "\n\n".join(
            f"[From {step_map[d]['agent']}/{d}]:\n{str(outputs.get(d, ''))[:1800]}"
            for d in step.get("depends_on") or [] if d in outputs
        )
        base_prompt = (
            f"Overall Goal: {plan.get('goal', '')}\n"
            + (f"Shared Memory Context:\n{mem_ctx}\n\n" if mem_ctx else "")
            + (f"Upstream Handoffs:\n{dep_ctx}\n\n" if dep_ctx else "")
            + f"Your Subtask ({sid}): {step.get('prompt_hint') or step['title']}"
        )
        max_try = max(1, int(step.get("retry_max", 1)) + 1)
        last_err = ""
        for attempt in range(max_try):
            t0 = time.time()
            agentsys.set_agent_state(role, "running" if attempt == 0 else "retrying", step["title"], run_id=rid)
            prompt = base_prompt if attempt == 0 else (
                base_prompt + f"\n\nPrevious attempt failed verification ({last_err}). Fix the gap accurately."
            )
            res = run_fn(step, prompt, approve=approve, cwd=cwd, project=project)
            dt_ms = (time.time() - t0) * 1000.0
            ans = (res.get("answer") or "").strip()
            ok, reason = verify_output(step, ans, res)
            agentsys.record_agent_perf(role, ok=ok, duration_ms=dt_ms, error="" if ok else reason)
            if ok:
                agentsys.send_message(role, "supervisor", f"completed:{sid}", ans[:800], run_id=rid)
                return True, ans, "", res
            last_err = reason
        return False, "", last_err, {}

    while len(done_ids) < len(steps) and not failed and not paused:
        ready = [
            s for s in steps
            if s["id"] not in done_ids and s.get("status") != "failed"
            and all(dep in done_ids for dep in (s.get("depends_on") or []))
        ]
        if not ready:
            failed = True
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
            ok, ans, err, _meta = batch_results[sid]
            if ok:
                s["status"] = "done"
                outputs[sid] = ans
                if sid not in done_ids:
                    done_ids.append(sid)
            else:
                s["status"] = "failed"
                s["error"] = err
                failed = True
            _save_checkpoint(rid, {
                "run_id": rid,
                "goal": plan.get("goal", ""),
                "status": "paused" if (pause_after and sid == pause_after and ok) else ("failed" if failed else "running"),
                "done_ids": done_ids,
                "outputs": outputs,
                "steps": steps,
                "updated_at": time.time(),
            })
            if pause_after and sid == pause_after and ok:
                paused = True

    final_status = "paused" if paused else ("failed" if failed else "completed")
    consolidated = "\n\n".join(
        f"### {step_map[sid]['title']} ({step_map[sid]['agent']})\n{outputs[sid]}"
        for sid in done_ids if sid in outputs
    )
    summary_answer = outputs.get(steps[-1]["id"], "") if (not failed and not paused and steps[-1]["id"] in outputs) else consolidated
    record = {
        "ok": final_status == "completed",
        "run_id": rid,
        "goal": plan.get("goal", ""),
        "status": final_status,
        "done_ids": done_ids,
        "outputs": outputs,
        "steps": steps,
        "answer": summary_answer or consolidated,
        "consolidated": consolidated,
        "messages": agentsys.read_messages(run_id=rid),
        "updated_at": time.time(),
    }
    _save_checkpoint(rid, record)
    if final_status == "completed":
        memory_os.add_memory(f"Completed goal: {plan.get('goal', '')[:180]}", scope="task", subject=project or "agx")
    security.audit_event("supervisor_finish", {"run_id": rid, "status": final_status, "done": len(done_ids)}, ok=(final_status != "failed"), actor="supervisor")
    return record


def supervise(goal, project=None, cwd=None, approve=None, runner=None, execute=True, offline=None):
    """End-to-end supervisor entry: analyze -> build plan -> optionally execute & consolidate."""
    plan = build_plan(goal, project=project, offline=offline)
    if not execute:
        return {"ok": True, "planned_only": True, "plan": plan}
    res = execute_plan(plan, approve=approve, runner=runner, cwd=cwd, project=project)
    res["plan"] = plan
    return res
