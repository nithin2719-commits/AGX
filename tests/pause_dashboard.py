"""The real dashboard, with only the agents replaced, for tests/test_web_pause.py. A goal starting "e2e" is planned as
three steps in a row; each step logs that it started and then waits until the test releases it (a file in
$AGX_STATE_DIR/gate). Everything else (web actions, supervisor, checkpoints, events) is the shipped code."""
import os
import runpy
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import supervisor

GATE = os.path.join(os.environ["AGX_STATE_DIR"], "gate")
os.makedirs(GATE, exist_ok=True)
_real_plan = supervisor.build_plan


def build_plan(goal, project=None, context="", offline=None, max_tasks=6):
    if not goal.startswith("e2e"):
        return _real_plan(goal, project=project, context=context, offline=offline, max_tasks=max_tasks)
    steps = [supervisor._make_step("a", "First", "research", [], "g1"), supervisor._make_step("b", "Second", "coding", ["a"], "g2"),
             supervisor._make_step("c", "Third", "code_review", ["b"], "g3")]
    return {"ok": True, "plan_id": goal.replace(" ", "-"), "goal": goal, "project": project or "", "steps": steps,
            "analysis": {"complexity": "multi_step", "workspaces": []}, "gaps": []}


def runner(step, prompt, **kw):
    goal = prompt.split("Overall Goal: ", 1)[1].split("\n", 1)[0]
    with open(os.path.join(GATE, "started.log"), "a") as f:
        f.write(f"{goal}:{step['id']}\n")
    go = os.path.join(GATE, f"{goal.replace(' ', '-')}.{step['id']}.go")
    end = time.time() + 40
    while not os.path.exists(go) and time.time() < end:
        time.sleep(0.05)
    return {"answer": f"finished step {step['id']} of {goal} with a complete and checked answer", "error": ""}


supervisor.build_plan = build_plan
supervisor._default_step_runner = runner
sys.argv = [os.path.join(ROOT, "src", "dashboard.py")]
runpy.run_path(sys.argv[0], run_name="__main__")
