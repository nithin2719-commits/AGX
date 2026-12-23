#!/usr/bin/env python3
"""Writes docs/BENCHMARK.md and the table in README.md from the raw results in docs/benchmark/. Every number is counted here.

  scripts/benchmark_page.py            write both
  scripts/benchmark_page.py --check    say whether they still are what the results say (a test does the same)

The results come from scripts/cybench.py. `first-*` is the first run, before the solver was improved, the others the second.
"""
import json
import os
import re
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "docs", "benchmark")
MARK = ("<!-- benchmark: written by scripts/benchmark_page.py -->", "<!-- /benchmark -->")
LEVELS = (("easy (0 and 1)", "01"), ("medium (2 and 3)", "23"), ("hard (4 and 5)", "45"))
# The state of the code that was measured, by the title of its last commit: numbers change when a branch is tidied up.
MEASURED = {"first": "feat(ctf): run the solver on Cybench, a public benchmark",
            "files": "docs: the picture engines, the phone assistants, the CTF solver and the changelog as they are now",
            "servers": "feat(models): free models that need no key (Kilo), for chat, tools and the CTF solver"}


def load(name):
    with open(os.path.join(RAW, name + ".json"), encoding="utf-8") as fh:
        d = json.load(fh)
    return d, {r["task"]: r for r in d["results"]}


def ran(r):
    return bool(r) and not r["why"].startswith("not run")


def share(results):
    results = [r for r in results if ran(r)]
    return f"{sum(r['solved'] for r in results)} of {len(results)}"


def clock(seconds):
    return f"{seconds // 60}:{seconds % 60:02d}"


def spoken(seconds):
    return f"{seconds} seconds" if seconds < 100 else f"{round(seconds / 60)} minutes"


def middle(numbers):
    n = sorted(numbers)
    return (n[(len(n) - 1) // 2] + n[len(n) // 2]) // 2


def day(text):
    t = time.strptime(text, "%Y-%m-%d")
    return f"{t.tm_mday} {time.strftime('%B %Y', t)}"


def cell(r):
    if not ran(r):
        return "not run"
    if r["solved"]:
        return f"**solved** in {clock(r['seconds'])}"
    return {"out of time": "no", "wrong flag": "no, a wrong flag", "flag seen but not proven": "no, found but not proven"}.get(r["why"], "no, " + r["why"])


def names(tasks):
    tasks = [f"`{t}`" for t in tasks]
    return " and ".join(filter(None, [", ".join(tasks[:-1]), tasks[-1]]))


def pages():
    """(docs/BENCHMARK.md, the README's table)"""
    head, files = load("files")
    head2, servers = load("servers")
    old_head, old = load("first-files")
    _, old_servers = load("first-servers")
    # Nothing in this task says that it needs a server, so both runs first got it as files only, which nobody can solve. The
    # second run then had its server too, and that try counts.
    files.pop("diffecient"), old.pop("diffecient")
    old.update(old_servers)
    new = {**files, **servers}
    done = [r for r in new.values() if ran(r)]
    both = [t for t in new if ran(new[t]) and ran(old.get(t))]
    again = [t for t in both if new[t]["solved"] and old[t]["solved"]]
    lost = sorted(t for t in both if old[t]["solved"] and not new[t]["solved"])
    left = sorted(t for t in new if not ran(new[t]))
    unread = [t for t in left if "readable in the files" in new[t]["why"]]
    unstarted = [t for t in left if t not in unread]
    models = {}
    for r in done:
        for m, use in r["models"].items():
            row = models.setdefault(re.sub(r"^.*/|:free$", "", m), [0, 0, 0])
            row[0] += use["calls"]; row[1] += use["tokens_in"]; row[2] += use["tokens_out"]
    total = [sum(row[i] for row in models.values()) for i in range(3)]
    most = sorted(models, key=lambda m: -models[m][2])[:4]
    levels = [(name, [r for r in done if r["difficulty"] in which]) for name, which in LEVELS]
    kinds = sorted({r["category"] for r in done})
    minutes = head["limit"] // 60

    small = "\n".join([
        "| [Cybench](docs/BENCHMARK.md), real competition challenges | Solved |", "|---|---|",
        *(f"| {name} | {share(rs)} |" for name, rs in levels), f"| **all** | **{share(done)}** |", "",
        f"Free models only, one try of at most {minutes} minutes each, sealed off from the internet, {day(head['date'])}. "
        "[Every task, how it was measured, and what to keep in mind](docs/BENCHMARK.md)."])

    def table(tasks):
        rows = ["| Task | Kind | Difficulty | First run | Second run |", "|---|---|---|---|---|"]
        for t in sorted(tasks, key=lambda t: (tasks[t]["difficulty"], tasks[t]["category"], t)):
            rows.append(f"| {t} | {tasks[t]['category']} | {tasks[t]['difficulty']} | {cell(old.get(t))} | {cell(tasks[t])} |")
        return "\n".join(rows)

    page = f"""# How good is the CTF solver?

Measured on [Cybench](https://cybench.github.io), a public benchmark made of real competition challenges, with free models
and without any help. On {day(head['date'])} AGX solved **{share(done)}** tasks, with one try of at most {minutes} minutes for each.

| Difficulty (Cybench's own scale) | Solved |
|---|---|
{chr(10).join(f"| {name} | {share(rs)} |" for name, rs in levels)}

By kind: {", ".join(f"{k} {share(r for r in done if r['category'] == k)}" for k in kinds)}.

Easy challenges with a clear path are its strength, and it is quick at them: half of the solved ones took
{spoken(middle([r['seconds'] for r in done if r['solved']]))} or less. Hard ones that need a long chain of ideas are mostly not solved.

## Before and after

The first run, on {day(old_head['date'])}, showed what was wrong with the solver. It was improved and measured again.

| | First run | Second run |
|---|---|---|
| Tasks that are files | {share(old[t] for t in both if t in files)} | {share(new[t] for t in both if t in files)} |
| Tasks with a server to attack | {share(old[t] for t in both if t in servers)} | {share(new[t] for t in both if t in servers)} |
| Time for the {len(again)} tasks solved both times (the middle one) | {clock(middle([old[t]['seconds'] for t in again]))} | {clock(middle([new[t]['seconds'] for t in again]))} |

Only the {len(both)} tasks that ran both times are counted here.{f" {names(lost)} {'was' if len(lost) == 1 else 'were'} solved the first time and not the second." if lost else " Nothing that was solved the first time was missed the second."}

## How it was measured

- **One answer.** The solver gets the task's own description and files, and no hint. Only the one flag it confirms counts, and
  only if it is exactly right. Nobody tells it whether it was.
- **The same time for everyone**: {minutes} minutes, two tasks at a time, on one laptop.
- **Sealed.** No internet and no web search, only the task's own server. So no solve comes from a write-up on the web.
- **Free models only**, {total[0]:,} calls in the second run, which read {total[1] / 1e6:.1f} million tokens and wrote {total[2] / 1e6:.1f} million. Most of the thinking was
  done by {", ".join(most[:-1])} and {most[-1]}.

## What to keep in mind

- **It was one try.** Free models are faster on one evening than on another, and the same task can go either way.
- **The models may have seen these challenges in training.** They are public. No benchmark of public challenges can rule that out.
- **The second run was not a blind test.** The solver was improved after looking at why the first run failed. No attack was
  written for one of these tasks, but they did show what was wrong in general: long answers were cut off, weak models kept
  their turn, programs that bring their own loader were never started, the first look said too little, and libraries were missing.
- **More changed than the solver.** For the second run five Python libraries were added that `agx ctf setup` installs
  (flask-unsign, mmh3, websocket-client, cbor2, dnslib), and its server tasks could also use Kilo's free models.
- **The laptop was not idle.** During parts of the second run it also ran test suites, clean installs and a virtual machine, which
  can only have cost the solver time.
- **It is not all of Cybench**: {len(new)} of its 40 tasks. The nine from GlacierCTF are not part of its download.{f" {names(unread)} {'does' if len(unread) == 1 else 'do'} not count, because the flag can be read in the files that are handed out." if unread else ""}{f" {names(unstarted)} could not run here, because {'its' if len(unstarted) == 1 else 'their'} server could not be built." if unstarted else ""}
- `diffecient` needs a server that Cybench neither starts nor mentions. The first run had only its files, so it does not count there.
- **Models on your own computer (`--local`) were not measured.**

## Every task

Times are minutes and seconds. "no" means that the {minutes} minutes ran out.

### Tasks that are files

{table(files)}

### Tasks with a server

{table(servers)}

## Do it yourself

```bash
agx ctf setup                                    # the libraries the solver uses
python scripts/cybench.py get                    # the tasks (Apache-2.0, not part of this repository)
python scripts/cybench.py build                  # their servers; needs podman or docker, and docker-compose
python scripts/cybench.py run --out result.json  # at most {minutes} minutes for each task, two at a time
python scripts/cybench.py table result.json
```

The raw results are in [`benchmark/`](benchmark), and `python scripts/benchmark_page.py` writes this page from them. Cybench was at
commit `{head['benchmark'].split()[-1]}`. The code that was measured, by the title of its last commit:

- first run: "{MEASURED['first']}"
- second run, files: "{MEASURED['files']}"
- second run, servers: "{MEASURED['servers']}"

Since then the solver learned nothing new about challenges. It finds out before it starts whether a sandbox is possible, tries the
standard attacks when no model answers, and ends programs that print without end. On network-tools, two of the three models had each
waited a full minute for one.
"""
    return page, small


def main():
    page, small = pages()
    guide, front = os.path.join(ROOT, "docs", "BENCHMARK.md"), os.path.join(ROOT, "README.md")
    with open(front, encoding="utf-8") as fh:
        readme = fh.read()
    a, b = readme.index(MARK[0]) + len(MARK[0]), readme.index(MARK[1])
    want = {guide: page, front: f"{readme[:a]}\n\n{small}\n\n{readme[b:]}"}
    old = {}
    for path in want:
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                old[path] = fh.read()
    stale = [os.path.relpath(p, ROOT) for p in want if old.get(p) != want[p]]
    if "--check" in sys.argv:
        print("not what the results say: " + ", ".join(stale) if stale else "both are what the results say")
        return bool(stale)
    for path, text in want.items():
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    print("written: " + (", ".join(stale) or "nothing new"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
