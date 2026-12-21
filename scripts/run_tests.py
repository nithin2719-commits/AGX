#!/usr/bin/env python3
"""Run the tests side by side: each test file gets a process of its own, so one file cannot disturb another.

usage: python3 scripts/run_tests.py [-j N] [--no-browser | --browser] [NAME ...]

NAME is a part of a file name (voice, web_ctf, agx4). Without one, everything runs. Exits 1 when a file fails; its output
is shown at the end."""

import argparse
import concurrent.futures
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def files(names, browser=None):
    out = []
    for d, _, fs in os.walk(os.path.join(ROOT, "tests")):
        for f in sorted(fs):
            if not (f.startswith("test_") and f.endswith(".py")):
                continue
            rel = os.path.relpath(os.path.join(d, f), ROOT).replace(os.sep, "/")
            if browser is not None and browser != f.startswith("test_web"):
                continue
            if not names or any(n in rel for n in names):
                out.append(rel)
    # the big ones first: nobody waits at the end for one that started late
    return sorted(out, key=lambda r: -os.path.getsize(os.path.join(ROOT, r)))


def run(rel, limit):
    t0 = time.time()
    try:
        p = subprocess.run([sys.executable, "-W", "ignore", "-m", "unittest", rel[:-3].replace("/", ".")], cwd=ROOT,
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=limit)
        text, code = p.stdout.decode("utf-8", "replace"), p.returncode
    except subprocess.TimeoutExpired as e:
        text, code = (e.stdout or b"").decode("utf-8", "replace") + f"\nstill running after {limit} s: stopped", 1
    ran = re.findall(r"^Ran (\d+) tests?", text, re.M)
    skipped = re.findall(r"skipped=(\d+)", text)
    # a file whose every test was skipped, or that has none to run here, is not a failure (Python 3.12+ exits 5 for it)
    ok = code == 0 or code == 5 and "NO TESTS RAN" in text
    return rel, ok, int(ran[-1]) if ran else 0, int(skipped[-1]) if skipped else 0, time.time() - t0, text


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("names", nargs="*", metavar="NAME")
    ap.add_argument("-j", "--jobs", type=int, default=max(2, (os.cpu_count() or 4) // 2))
    ap.add_argument("--limit", type=int, default=600, help="seconds one file may take")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--browser", dest="browser", action="store_true", default=None, help="only the tests of the web app")
    g.add_argument("--no-browser", dest="browser", action="store_false", help="all but those")
    a = ap.parse_args(argv)
    todo = files(a.names, a.browser)
    if not todo:
        print("no test file has that name", file=sys.stderr)
        return 2
    t0, bad, tests, skips = time.time(), [], 0, 0
    with concurrent.futures.ThreadPoolExecutor(max(1, a.jobs)) as pool:
        for f in concurrent.futures.as_completed([pool.submit(run, r, a.limit) for r in todo]):
            rel, ok, n, s, secs, text = f.result()
            tests, skips = tests + n, skips + s
            print(f"{'ok  ' if ok else 'FAIL'} {rel:<62} {n:>4} tests{f', {s} skipped' if s else '':<13} {secs:6.1f} s", flush=True)
            if not ok:
                bad.append((rel, text))
    for rel, text in bad:
        print(f"\n{'=' * 100}\n{rel}\n{'=' * 100}\n{text[-12000:]}")
    print(f"\n{len(todo) - len(bad)} of {len(todo)} files passed · {tests} tests, {skips} skipped · {time.time() - t0:.0f} s"
          + (f"\nfailed: {', '.join(r for r, _ in bad)}" if bad else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
