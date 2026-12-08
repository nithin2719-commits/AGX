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


def run_crew(goal, roles=None, preset="research_build_review", cwd=None, project=None, runner=None):
    """Execute a sequential multi-role agent crew with handoff context."""
    goal = (goal or "").strip()
    if not goal:
        return {"error": "a crew needs a non-empty goal"}
    import agent
    run_fn = runner or (lambda p, **kw: _collect_agent_run(p, tools=agent.HELPER_TOOLS, cwd=cwd, project=project, max_steps=6))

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
    context = "(Initial task — no prior specialist output yet.)"
    for stage in stages:
        prompt = (f"You are playing the role of **{stage['role']}**.\n"
                  f"Role objective: {stage['goal']}\n\n"
                  + stage["task"].replace("{goal}", goal).replace("{context}", context[:8000]))
        res = run_fn(prompt, role=stage["role"], cwd=cwd, project=project)
        answer = (res.get("text") or "").strip() or f"(no output: {res.get('error') or 'empty'})"
        transcript.append({
            "role": stage["role"],
            "goal": stage["goal"],
            "answer": answer[:8000],
            "steps": list(res.get("steps") or [])[:15],
            "model": res.get("model") or "",
        })
        context = "\n\n".join(f"### {t['role']}\n{t['answer'][:2500]}" for t in transcript)

    final = transcript[-1]["answer"] if transcript else ""
    return {
        "ok": True,
        "goal": goal[:300],
        "preset": preset if not roles else "custom",
        "native_crewai": importlib.util.find_spec("crewai") is not None,
        "stages": transcript,
        "summary": final[:12000],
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
