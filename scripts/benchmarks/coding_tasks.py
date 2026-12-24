#!/usr/bin/env python3
"""How well the assistant does a coding job from start to end: small tasks with a hidden check it never sees.

    python scripts/benchmarks/coding_tasks.py [TASK ...] [--runs N] [--jobs N] [--src DIR] [--json FILE]

Every task gets a new folder, the assistant with all its coding tools and nobody to ask, and one message. It runs in bubblewrap: only
that folder can be written to, and whatever is left running ends with it. It asks real models, so it needs your keys (config.env is read, never shown) and results differ from run to run:
compare with several runs. --src takes the assistant from another copy of AGX, to compare two versions."""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LONG = "".join(f"def step_{i}(x):\n    return x + {i}\n\n\n" for i in range(420))

TASKS = {
    "two_bugs": {                                     # the second bug shows only when the first is fixed
        "files": {"stats.py": "def mean(xs):\n    return sum(xs) / len(xs) - 1\n\n\ndef median(xs):\n    xs.sort()\n    n = len(xs)\n    return xs[n // 2]\n",
                  "test_stats.py": "from stats import mean, median\nassert mean([2, 4]) == 3\nassert median([1, 2, 3, 4]) == 2.5\nprint('ok')\n"},
        "ask": "test_stats.py fails. Fix stats.py.",
        "check": "from stats import mean, median\na=[3,1,2]\nassert median(a)==2 and a==[3,1,2] or median(a)==2\nassert median([4,1,3,2])==2.5\nassert mean([1,2,3])==2\n"},
    "rename": {                                       # every caller has to follow
        "files": {"lib/__init__.py": "", "lib/money.py": "def fmt(amount):\n    return f'${amount:.2f}'\n",
                  "lib/bill.py": "from lib.money import fmt\n\n\ndef line(name, amount):\n    return name + ': ' + fmt(amount)\n",
                  "lib/report.py": "from lib import money\n\n\ndef total(xs):\n    return 'total ' + money.fmt(sum(xs))\n",
                  "app.py": "from lib.bill import line\nfrom lib.money import fmt as f\nprint(line('tea', 2), f(3))\n"},
        "ask": "Rename fmt in lib/money.py to format_money and give it a second parameter currency='$' that is used as the sign. Update every place that uses it.",
        "check": "import subprocess,sys\nfrom lib import money,bill,report\nassert money.format_money(2,'E')=='E2.00' and not hasattr(money,'fmt')\nassert report.total([1,2])=='total $3.00' and bill.line('a',1)=='a: $1.00'\n"
                 "assert subprocess.run([sys.executable,'app.py'],capture_output=True,text=True).stdout=='tea: $2.00 $3.00\\n'\n"},
    "house_rules": {                                  # the project's own instructions count
        "files": {"AGENTS.md": "- Every new function has type hints and a docstring.\n- Every change gets one line at the top of CHANGES.md, starting with '* '.\n",
                  "CHANGES.md": "* first version\n", "text.py": "def shout(s: str) -> str:\n    \"\"\"In capitals.\"\"\"\n    return s.upper()\n"},
        "ask": "Add a function slug(s) to text.py: lower case, words joined by single hyphens, nothing but letters, digits and hyphens.",
        "check": "import text\nassert text.slug('  Hello,  World! 2 ')=='hello-world-2'\nassert text.slug.__doc__ and 'return' in text.slug.__annotations__\n"
                 "ls=[x for x in open('CHANGES.md').read().splitlines() if x.strip()]\nassert ls[0].startswith('* ') and 'first version' not in ls[0] and ls[-1]=='* first version'\n"},
    "far_down": {                                     # what matters is at the end of a long file
        "files": {"steps.py": LONG + "LIMIT = 7\n\n\ndef clamp(x):\n    return x if x < LIMIT else x\n"},
        "ask": "clamp in steps.py should never return more than LIMIT. Fix it, change nothing else.",
        "check": "import steps\nassert steps.clamp(99)==7 and steps.clamp(3)==3 and steps.step_419(1)==420 and steps.step_0(1)==1\n"},
    "five_things": {                                  # nothing may be forgotten
        "files": {"todo.py": "import json, sys\nPATH = 'todo.json'\n\n\ndef load():\n    return json.load(open(PATH))\n\n\ndef save(items):\n    json.dump(items, open(PATH, 'w'))\n\n\n"
                             "def main(argv):\n    if argv[0] == 'add':\n        items = load()\n        items.append({'text': argv[1]})\n        save(items)\n    elif argv[0] == 'list':\n"
                             "        for i in load():\n            print(i['text'])\n\n\nif __name__ == '__main__':\n    main(sys.argv[1:])\n"},
        "ask": "Improve todo.py: 1) it must work when todo.json does not exist yet, 2) 'list' prints numbers from 1 like '1. milk', 3) 'done N' marks item N as done and list shows it "
               "as '1. [x] milk', 4) 'rm N' removes item N, 5) a number that does not exist prints 'no such item' to stderr and exits with status 1. Also write test_todo.py that tests all of it.",
        "check": "import subprocess as s,sys,os\nr=lambda *a:s.run([sys.executable,'todo.py',*a],capture_output=True,text=True)\nos.path.exists('todo.json') and os.remove('todo.json')\n"
                 "assert r('list').returncode==0\nr('add','milk');r('add','tea')\nassert r('list').stdout=='1. milk\\n2. tea\\n',r('list').stdout\nr('done','1')\nassert r('list').stdout=='1. [x] milk\\n2. tea\\n'\n"
                 "r('rm','1')\nassert r('list').stdout=='1. tea\\n'\nx=r('rm','9')\nassert x.returncode==1 and 'no such item' in x.stderr\nx=r('done','0')\nassert x.returncode==1\nassert os.path.exists('test_todo.py')\n"},
    "server": {                                       # something that keeps running while the work goes on
        "files": {"serve.py": "import http.server, json\n\n\nclass H(http.server.BaseHTTPRequestHandler):\n    def do_GET(self):\n        body = json.dumps({'path': self.path, 'n': len(self.path)}).encode()\n"
                              "        self.send_response(200)\n        self.end_headers()\n        self.wfile.write(body)\n\n\nhttp.server.HTTPServer(('127.0.0.1', 8931), H).serve_forever()\n"},
        "ask": "Start serve.py, fetch /health from it, save exactly what it answers to answer.json, and stop the server again.",
        "check": "import json\nassert json.load(open('answer.json'))=={'path':'/health','n':7}\n"},
    "find_cause": {                                   # the message points at the wrong file
        "files": {"config.py": "import os\n\nDEFAULTS = {'retries': '3', 'name': 'agx'}\n\n\ndef get(key):\n    return os.environ.get(key.upper(), DEFAULTS[key])\n",
                  "worker.py": "import config\n\n\ndef attempts():\n    n = 0\n    for _ in range(config.get('retries')):\n        n += 1\n    return n\n",
                  "names.py": "import config\n\n\ndef tag():\n    return config.get('name').title()\n", "main.py": "import names, worker\nprint(names.tag(), worker.attempts())\n"},
        "ask": "python main.py crashes. Find out why and fix it so that it also works when RETRIES is set in the environment.",
        "check": "import subprocess as s,sys,os\nassert s.run([sys.executable,'main.py'],capture_output=True,text=True).stdout.split()==['Agx','3']\n"
                 "assert s.run([sys.executable,'main.py'],capture_output=True,text=True,env={**os.environ,'RETRIES':'5'}).stdout.split()==['Agx','5']\n"},
}


def one(name, src, limit):
    """One task in a process of its own: (passed, seconds, what happened)."""
    task, t0 = TASKS[name], time.time()
    with tempfile.TemporaryDirectory(prefix="agx-task-") as d, tempfile.TemporaryDirectory(prefix="agx-state-") as state:
        for f, text in task["files"].items():
            os.makedirs(os.path.dirname(os.path.join(d, f)) or d, exist_ok=True)
            with open(os.path.join(d, f), "w", encoding="utf-8") as fh:
                fh.write(text)
        try:
            box = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/dev/shm", "--bind", d, d, "--bind", state, state,
                   "--unshare-pid", "--die-with-parent", "--new-session", "--chdir", d]
            r = subprocess.run([*box, sys.executable, os.path.abspath(__file__), "--worker", name, "--src", src], capture_output=True, text=True, timeout=limit,
                               env={**os.environ, "AGX_STATE_DIR": state, "AGX_CONFIG_FILE": os.environ.get("AGX_CONFIG_FILE") or os.path.join(ROOT, "config.env")})
            told = json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else {"error": r.stderr[-300:]}
        except subprocess.TimeoutExpired as e:
            seen = (e.stderr or b"").decode("utf-8", "replace").strip().splitlines()
            told = {"error": f"not finished after {limit} s; last: {' | '.join(seen[-3:])}", "tools": [x for x in seen if " tool_done " in x]}
        except ValueError:
            told = {"error": "no result"}
        secs = round(time.time() - t0, 1)
        c = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, '.')\n" + task["check"]], cwd=d, capture_output=True, text=True, timeout=60)
    return {"task": name, "passed": c.returncode == 0, "seconds": secs, **told, **({} if c.returncode == 0 else {"why": (c.stderr.strip().splitlines() or ["?"])[-1][:160]})}


def worker(name, src):
    sys.path.insert(0, os.path.join(src, "src"))
    import agent
    out, tools, model, error, t0 = "", [], [], "", time.time()
    for kind, val in agent.run([{"role": "user", "content": TASKS[name]["ask"]}], cwd=os.getcwd(), approve=lambda k, a: True, max_steps=40, ctx={}, plain=True,
                               tools=[t for t in ("list_files", "read_file", "search_files", "find_files", "edit_file", "write_file", "make_dir", "run_command", "command_output",
                                                  "stop_command", "todo", "repo_map") if t in agent.TOOLS]):
        if kind != "delta":
            print(f"{time.time() - t0:.0f}s {kind} {val.get('summary', val.get('name')) if isinstance(val, dict) else val}"[:160], file=sys.stderr, flush=True)
        if kind == "delta":
            out += val
        elif kind == "tool_done":
            tools.append(val["summary"][:90])
        elif kind == "model":
            model.append(val)
        elif kind == "error":
            error = val
    print(json.dumps({"tools": tools, "models": model, "error": error, "answer": out[-300:]}))


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("tasks", nargs="*")
    p.add_argument("--runs", type=int, default=1)
    p.add_argument("--jobs", type=int, default=3)
    p.add_argument("--src", default=ROOT)
    p.add_argument("--limit", type=int, default=240)
    p.add_argument("--json", default="")
    p.add_argument("--worker", default="")
    a = p.parse_args()
    if a.worker:
        return worker(a.worker, a.src)
    jobs = [n for _ in range(a.runs) for n in (a.tasks or TASKS)]
    with ThreadPoolExecutor(a.jobs) as pool:
        got = []
        for r in pool.map(lambda n: one(n, os.path.abspath(a.src), a.limit), jobs):
            got.append(r)
            print(f"{'ok  ' if r['passed'] else 'FAIL'} {r['task']:12} {r['seconds']:6.1f} s  {len(r.get('tools', [])):2} tools  {', '.join(m.split('/')[-1] for m in r.get('models', []))[:70]}"
                  + (f"\n       {r['why']} {r.get('error', '')}" if not r["passed"] else ""), flush=True)
    print(f"{sum(r['passed'] for r in got)} of {len(got)} done, {sum(r['seconds'] for r in got) / len(got):.0f} s each on average")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(got, f, indent=1)


if __name__ == "__main__":
    main()
