#!/usr/bin/env python3
"""Multi-agent crew workflows & autonomous goal loops for AGX.

Inspired by CrewAI (role/goal/task handoff across specialized agents) and AutoGPT
(iterative plan -> act -> reflect/verify goal loops with stagnation recovery).
Runs directly on AGX's configured cloud/local providers and sandboxed tools;
also detects native `crewai` when present in the environment.
"""
import importlib.util
import json
import os
import re
import time

import agentsys
import providers

CREW_PRESETS = {
    "research_build_review": [
        {"role": "Researcher", "goal": "Gather facts, code paths, and constraints accurately",
         "task": "Investigate the codebase or topic for: {goal}. Return concrete findings, file paths, and key details."},
        {"role": "Planner & Builder", "goal": "Produce an actionable design or verified solution from findings",
         "task": "Using the Researcher findings below, design the exact solution/implementation steps for: {goal}.\n\nFindings:\n{context}"},
        {"role": "Reviewer", "goal": "Audit edge cases, security risks, and verification steps",
         "task": "Review the proposed solution below for bugs, missing checks, and security issues regarding: {goal}.\n\nProposal:\n{context}"},
    ],
    "code_audit": [
        {"role": "Code Mapper", "goal": "Map modules, entry points, and trust boundaries",
         "task": "Map the files and components involved in: {goal}. List entry points and state flows."},
        {"role": "Security & Quality Auditor", "goal": "Identify concrete vulnerabilities, logic bugs, and failure modes",
         "task": "Audit these modules for security, reliability, and concurrency issues regarding: {goal}.\n\nMap:\n{context}"},
        {"role": "Remediation Lead", "goal": "Prioritize fixes by impact and verification command",
         "task": "Produce a prioritized remediation plan with exact checks for: {goal}.\n\nAudit:\n{context}"},
    ],
    "ctf_triage": [
        {"role": "Classifier", "goal": "Identify challenge category, binary/service format, and primitive",
         "task": "Inspect files/artifacts for: {goal}. Identify format, protections, or protocol without guessing."},
        {"role": "Exploit Analyst", "goal": "Form 2-3 evidence-backed attack paths and select the sharpest check",
         "task": "Based on evidence below, derive concrete exploit/solve steps for: {goal}.\n\nEvidence:\n{context}"},
    ],
    "debate": [
        {"role": "Proposer", "goal": "Propose the strongest direct architecture or solution with clear trade-offs",
         "task": "Propose a complete technical approach for: {goal}."},
        {"role": "Critic", "goal": "Challenge weak assumptions, failure modes, and blind spots",
         "task": "Critique and stress-test the proposal below for: {goal}.\n\nProposal:\n{context}"},
        {"role": "Judge", "goal": "Synthesize the decisive final plan incorporating valid critiques",
         "task": "Reconcile the proposal and critique below into a final verified plan for: {goal}.\n\nDebate:\n{context}"},
    ],
    "collaborative": [
        {"role": "Investigator", "goal": "Collect primary facts, code references, and direct observations",
         "task": "Investigate primary evidence and constraints for: {goal}."},
        {"role": "Implementer", "goal": "Design or apply solution backed by investigated evidence",
         "task": "Produce concrete solution steps based on findings for: {goal}.\n\nContext:\n{context}"},
        {"role": "Critic", "goal": "Challenge weak assumptions, test failure modes, and check contradictions",
         "task": "Independently critique and verify claims for: {goal}.\n\nContext:\n{context}"},
        {"role": "Reviewer", "goal": "Reconcile evidence and issue final verified conclusion",
         "task": "Reconcile findings and critiques, resolving any conflicts for: {goal}.\n\nContext:\n{context}"},
    ],
}


def crew_status():
    """Return CrewAI runtime detection and built-in role presets."""
    return {
        "native_crewai": importlib.util.find_spec("crewai") is not None,
        "presets": {k: [s["role"] for s in v] for k, v in CREW_PRESETS.items()},
    }


def _collect_agent_run(prompt, tools, cwd=None, max_steps=8, project=None, approve=None):
    import agent
    text, steps, error, model = "", [], "", ""
    for kind, val in agent.run([{"role": "user", "content": prompt}],
                              tools=tools, approve=approve, cwd=cwd,
                              max_steps=max_steps, project=project):
        if kind == "delta":
            text += val
        elif kind == "model":
            model = val
        elif kind == "tool_done":
            steps.append(val.get("summary") or val.get("name", ""))
        elif kind == "error":
            error = val
    return {"text": text.strip(), "steps": steps, "error": error, "model": model}


def run_crew(goal, roles=None, preset="research_build_review", cwd=None, project=None, runner=None, run_id=None):
    """Execute a multi-role agent crew with full-context handoffs, shared findings, and conflict checks."""
    goal = (goal or "").strip()
    if not goal:
        return {"error": "a crew needs a non-empty goal"}
    import agent
    run_fn = runner or (lambda p, **kw: _collect_agent_run(p, tools=agent.HELPER_TOOLS, cwd=cwd, project=project, max_steps=6))
    rid = run_id or f"crew_{int(time.time() * 1000)}"

    if isinstance(roles, list) and roles:
        stages = []
        for idx, r in enumerate(roles[:4], 1):
            if isinstance(r, dict):
                stages.append({
                    "role": str(r.get("role") or f"Specialist {idx}")[:40],
                    "goal": str(r.get("goal") or goal)[:200],
                    "task": str(r.get("task") or f"Complete step {idx} for: {{goal}}\n\nContext:\n{{context}}"),
                })
            else:
                stages.append({
                    "role": str(r)[:40],
                    "goal": goal[:200],
                    "task": f"As {r}, address: {{goal}}\n\nPrevious context:\n{{context}}",
                })
    else:
        key = (preset or "research_build_review").strip().lower()
        stages = CREW_PRESETS.get(key) or CREW_PRESETS["research_build_review"]

    transcript = []
    findings = []
    context = "(Initial task — no prior specialist output yet.)"
    prev_role = "supervisor"
    for stage in stages:
        if transcript:
            h = agentsys.handoff(
                prev_role, stage["role"], rid, goal,
                artifacts=transcript[-1].get("steps"), findings=findings[-4:],
                notes=transcript[-1]["answer"][:600],
            )
            context_block = h["prompt_context"] + "\n\n" + context
        else:
            context_block = context
        prompt = (f"You are playing the role of **{stage['role']}**.\n"
                  f"Role objective: {stage['goal']}\n\n"
                  + stage["task"].replace("{goal}", goal).replace("{context}", context_block[:8000]))
        res = run_fn(prompt, role=stage["role"], cwd=cwd, project=project)
        answer = (res.get("text") or "").strip() or f"(no output: {res.get('error') or 'empty'})"
        verdict = "fail" if re.search(r"\b(failed|broken|vulnerable|invalid|needs_fix)\b", answer, re.I) else "ok"
        f = agentsys.record_finding(
            rid, stage["role"], answer[:800],
            evidence=list(res.get("steps") or [])[:5], topic=goal[:80], verdict=verdict,
        )
        findings.append(f)
        transcript.append({
            "role": stage["role"],
            "goal": stage["goal"],
            "answer": answer[:8000],
            "steps": list(res.get("steps") or [])[:15],
            "model": res.get("model") or "",
        })
        prev_role = stage["role"]
        context = "\n\n".join(f"### {t['role']}\n{t['answer'][:2500]}" for t in transcript)

    conflicts = agentsys.detect_conflicts(findings)
    final = transcript[-1]["answer"] if transcript else ""
    return {
        "ok": True,
        "run_id": rid,
        "goal": goal[:300],
        "preset": preset if not roles else "custom",
        "native_crewai": importlib.util.find_spec("crewai") is not None,
        "stages": transcript,
        "findings": findings,
        "conflicts": conflicts,
        "summary": final[:12000],
    }


def run_collaborative_crew(goal, roles=None, reviewer_role="code_review", cwd=None, project=None, runner=None):
    """Run specialist investigations first, detect conflicts, and reconcile via independent reviewer verification."""
    rid = f"collab_{int(time.time() * 1000)}"
    selected_roles = list(roles or ["research", "coding"])
    cr = run_crew(goal, roles=selected_roles, cwd=cwd, project=project, runner=runner, run_id=rid)
    if not cr.get("ok"):
        return cr
    collab = agentsys.collaborate(
        topic=goal[:160],
        findings=cr.get("findings") or [],
        reviewer_role=reviewer_role,
        run_id=rid,
        runner=runner,
        project=project,
    )
    return {
        **cr,
        "collaboration": collab,
        "verified": collab.get("verified", False),
        "verdict": collab.get("verdict", ""),
        "summary": collab.get("review") or cr.get("summary", ""),
    }


def run_goal(goal, cwd=None, project=None, approve=None, max_phases=3, runner=None):
    """AutoGPT-style iterative plan -> execute -> verify/reflect loop for multi-step goals."""
    goal = (goal or "").strip()
    if not goal:
        return {"error": "empty goal"}
    import agent
    max_phases = max(1, min(int(max_phases or 3), 5))
    phases = []
    run_fn = runner or (lambda p, **kw: _collect_agent_run(
        p,
        tools=None if approve else list(agent.HELPER_TOOLS) + ["knowledge_search", "trend_watch"],
        cwd=cwd, max_steps=8, project=project, approve=approve,
    ))
    history = ""
    completed = False
    for phase in range(1, max_phases + 1):
        prompt = (
            f"Autonomous Goal Execution (Phase {phase}/{max_phases}):\n"
            f"Goal: {goal}\n\n"
            + (f"Previous Phase Results:\n{history[-6000:]}\n\n" if history else "")
            + "Work methodically: use tools to inspect, execute, and verify. "
              "At the end of this phase, include `[GOAL_COMPLETE]` ONLY if the goal is completely verified and done; "
              "otherwise summarize what progressed and what remains."
        )
        res = run_fn(prompt, phase=phase, cwd=cwd, project=project)
        ans = (res.get("text") or "").strip()
        done_flag = "[GOAL_COMPLETE]" in ans
        clean_ans = ans.replace("[GOAL_COMPLETE]", "").strip()
        phases.append({
            "phase": phase,
            "done": done_flag,
            "answer": clean_ans[:8000],
            "steps": list(res.get("steps") or [])[:20],
            "error": res.get("error") or "",
        })
        history = "\n\n".join(f"Phase {p['phase']}: {p['answer'][:2000]}" for p in phases)
        if done_flag or res.get("error"):
            completed = done_flag
            break
    return {
        "ok": not (phases and phases[-1].get("error")),
        "completed": completed,
        "goal": goal[:300],
        "phases": phases,
        "answer": phases[-1]["answer"] if phases else "",
    }


def _graph_state_file(graph_id):
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(graph_id or "")).strip("_.") or "graph"
    d = os.path.join(providers.STATE, "graphs")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, f"{safe}.json")


def run_graph(goal, nodes, edges=None, graph_id=None, cwd=None, project=None, runner=None):
    """LangGraph-style checkpointed multi-node workflow with conditional routing and resume.

    Saves per-node state after every step under ``~/.agx/state/graphs/<graph_id>.json``
    so interrupted runs can resume from the next incomplete node.
    """
    node_list = []
    node_map = {}
    if isinstance(nodes, dict):
        for nid, spec in nodes.items():
            row = dict(spec) if isinstance(spec, dict) else {"role": str(nid), "task": str(spec)}
            row["id"] = str(nid)
            node_list.append(row)
            node_map[row["id"]] = row
    else:
        for i, spec in enumerate(nodes or []):
            row = dict(spec) if isinstance(spec, dict) else {"role": str(spec), "task": f"{spec}: {{goal}}"}
            nid = str(row.get("id") or f"n{i+1}")
            row["id"] = nid
            node_list.append(row)
            node_map[nid] = row
    if not node_list:
        return {"ok": False, "error": "empty graph nodes", "phases": []}

    gid = graph_id or f"graph_{int(time.time() * 1000)}"
    state_file = _graph_state_file(gid)
    state = {"graph_id": gid, "goal": goal[:400], "done_nodes": [], "outputs": {}, "phases": [], "updated_at": time.time()}
    if graph_id and os.path.isfile(state_file):
        try:
            with open(state_file, encoding="utf-8") as sf:
                saved = json.load(sf)
            if isinstance(saved, dict) and isinstance(saved.get("outputs"), dict):
                state.update(saved)
        except Exception:
            pass

    order = [n["id"] for n in node_list]
    max_hops = len(order) * 3 + 4
    cur = order[0]
    hops = 0
    while cur and cur in node_map and hops < max_hops:
        hops += 1
        node = node_map[cur]
        if cur in state["done_nodes"] and cur in state["outputs"]:
            out_text = state["outputs"][cur]
        else:
            prior = "\n\n".join(f"[{k}] {str(v)[:1800]}" for k, v in state["outputs"].items())
            tmpl = node.get("task") or "{goal}\n\nContext:\n{context}"
            prompt = (
                f"Node: {node.get('role', cur)}\n"
                + tmpl.replace("{goal}", goal).replace("{context}", prior or "(initial node)")
            )
            tools = tuple(node["tools"]) if node.get("tools") else None
            max_steps = int(node.get("max_steps") or 8)
            if runner is not None:
                res = runner(prompt, tools=tools, max_steps=max_steps, cwd=cwd, project=project)
            else:
                res = _collect_agent_run(prompt, tools=tools or (), max_steps=max_steps, cwd=cwd, project=project)
            out_text = (res.get("answer") or "").strip()
            err = res.get("error") or ""
            state["outputs"][cur] = out_text
            if not err and cur not in state["done_nodes"]:
                state["done_nodes"].append(cur)
            state["phases"].append({
                "node": cur,
                "role": node.get("role", cur),
                "answer": out_text[:4000],
                "error": err,
                "steps": list(res.get("steps") or [])[:20],
            })
            state["updated_at"] = time.time()
            try:
                tmp = f"{state_file}.tmp"
                with open(tmp, "w", encoding="utf-8") as fh:
                    json.dump(state, fh, indent=2)
                os.replace(tmp, state_file)
            except Exception:
                pass
            if err:
                break

        nxt = None
        if callable(edges):
            nxt = edges(cur, out_text, state)
        elif isinstance(edges, dict):
            nxt = edges.get(cur)
        elif isinstance(node.get("next"), str):
            nxt = node.get("next")
        elif callable(node.get("next")):
            nxt = node["next"](out_text, state)
        else:
            idx = order.index(cur)
            nxt = order[idx + 1] if idx + 1 < len(order) else None
        cur = None if not nxt or nxt == "END" else str(nxt)

    last_err = state["phases"][-1].get("error") if state["phases"] else ""
    last_ans = state["phases"][-1].get("answer", "") if state["phases"] else ""
    return {
        "ok": not last_err,
        "graph_id": gid,
        "state_file": state_file,
        "done_nodes": list(state["done_nodes"]),
        "outputs": dict(state["outputs"]),
        "phases": state["phases"],
        "answer": last_ans,
    }

