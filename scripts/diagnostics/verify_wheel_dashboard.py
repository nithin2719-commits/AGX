#!/usr/bin/env python3
"""LIVE packaging check: the dashboard runs from a clean pip install, with no Git checkout.

For the wheel and the sdist, each in a fresh virtual environment:
  * install the built artifact (dependencies come from the package index);
  * from a neutral folder, with a temporary HOME, offline, on a free port: `agx --version`,
    `agx --help`, `agx diagnose`, then `agx up`;
  * fetch the dashboard HTML, CSS and JavaScript over HTTP and compare them byte for byte
    with the source web/ folder; the installed agx_env/web files must match too;
  * `agx status`, `agx down`; nothing may be written into site-packages;
  * wheel only: hide the installed UI files and check `agx up` fails with an actionable error and
    the page answers 503 with the fix, then restore them.

Usage:
  python scripts/diagnostics/verify_wheel_dashboard.py [--wheel-python PY] [--sdist-python PY]
                                                     [--dist DIR] [--keep]
Exit status 0 only when every check passes. Never touches port 8765 or the real HOME.
"""

from __future__ import annotations

import hashlib
import argparse
import glob
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
UI_FILES = ("index.html", "login.html", "app.css", "app.js")
RESULTS: list[dict] = []


def ui_build():
    """The name dashboard.py gives the web app's files, so an open page notices an update."""
    h = hashlib.sha256()
    for name in ("index.html", "app.js", "app.css"):
        with open(os.path.join(REPO, "web", name), "rb") as f:
            h.update(f.read())
    return h.hexdigest()[:12]


def check(name: str, ok: bool, detail: str = "") -> bool:
    RESULTS.append({"check": name, "ok": bool(ok), "detail": detail})
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f": {detail}" if detail else ""), flush=True)
    return bool(ok)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    assert port != 8765
    return port


def fetch(url: str, host: str | None = None):
    req = urllib.request.Request(url, headers={"Host": host} if host else {})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), e.read()
    except Exception as e:  # connection refused etc.
        return None, "", str(e).encode()


def build(out: str) -> tuple[str, str]:
    src = os.path.join(out, "src")
    os.makedirs(src)
    files = subprocess.run(["git", "-C", REPO, "ls-files", "-co", "--exclude-standard", "-z"],
                           capture_output=True, check=True).stdout.split(b"\0")
    for rel in (f.decode() for f in files if f):
        if rel.startswith("tests/state/") or not os.path.isfile(os.path.join(REPO, rel)):
            continue
        dst = os.path.join(src, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(os.path.join(REPO, rel), dst)
    dist = os.path.join(out, "dist")
    r = subprocess.run([sys.executable, "-m", "build", "--no-isolation", "--outdir", dist, src],
                       capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit("build failed (needs `build`, `setuptools`, `wheel` in this interpreter):\n" + r.stderr[-3000:])
    return glob.glob(os.path.join(dist, "*.whl"))[0], glob.glob(os.path.join(dist, "*.tar.gz"))[0]


def venv_paths(venv: str) -> tuple[str, str, str]:
    bindir = os.path.join(venv, "Scripts" if os.name == "nt" else "bin")
    py = os.path.join(bindir, "python.exe" if os.name == "nt" else "python")
    agx = os.path.join(bindir, "agx.exe" if os.name == "nt" else "agx")
    site = subprocess.run([py, "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"],
                          capture_output=True, text=True, check=True).stdout.strip()
    return py, agx, site


def site_snapshot(site: str) -> set[str]:
    out = set()
    for root, dirs, files in os.walk(site):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        out.update(os.path.relpath(os.path.join(root, f), site) for f in files if not f.endswith(".pyc"))
    return out


def run_artifact(label: str, artifact: str, python: str, work: str) -> None:
    print(f"\n== {label}: {os.path.basename(artifact)} with {python}", flush=True)
    venv = os.path.join(work, f"venv-{label}")
    subprocess.run([python, "-m", "venv", venv], check=True)
    py, agx, site = venv_paths(venv)
    ver = subprocess.run([py, "-V"], capture_output=True, text=True).stdout.strip()
    r = subprocess.run([py, "-m", "pip", "install", "-q", artifact], capture_output=True, text=True)
    if not check(f"{label}: pip install into a fresh venv ({ver})", r.returncode == 0, r.stderr[-400:].strip()):
        return
    for name in UI_FILES:
        inst = os.path.join(site, "agx_env", "web", name)
        same = os.path.isfile(inst) and open(inst, "rb").read() == open(os.path.join(REPO, "web", name), "rb").read()
        check(f"{label}: installed agx_env/web/{name} matches web/{name}", same)
    before = site_snapshot(site)

    home = os.path.join(work, f"home-{label}")
    neutral = os.path.join(work, f"cwd-{label}")
    os.makedirs(home)
    os.makedirs(neutral)
    port = free_port()
    env = {"PATH": os.path.dirname(agx) + os.pathsep + os.environ.get("PATH", ""), "HOME": home,
           "USERPROFILE": home, "LANG": "C.UTF-8", "AGX_PORT": str(port), "AGX_OFFLINE": "1"}
    for k in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP"):
        if k in os.environ:
            env[k] = os.environ[k]
    agx_cmd = lambda *a: subprocess.run([agx, *a], cwd=neutral, env=env, capture_output=True, text=True, timeout=90)
    base = f"http://127.0.0.1:{port}"
    v = agx_cmd("--version")
    check(f"{label}: `agx --version`", v.returncode == 0 and v.stdout.startswith("agx "), v.stdout.strip())
    h = agx_cmd("--help")
    check(f"{label}: `agx --help`", h.returncode == 0 and len(h.stdout.splitlines()) > 10,
          f"{len(h.stdout.splitlines())} lines")
    d = agx_cmd("diagnose")
    try:
        diag_ok = d.returncode == 0 and "version" in json.loads(d.stdout)
    except Exception:
        diag_ok = False
    check(f"{label}: `agx diagnose` prints valid JSON", diag_ok, f"rc {d.returncode}")
    try:
        up = agx_cmd("up")
        check(f"{label}: `agx up` from a neutral folder", up.returncode == 0, (up.stdout + up.stderr).strip()[-300:])
        status, _, _ = fetch(base + "/api/health")
        check(f"{label}: /api/health", status == 200, f"HTTP {status}")
        status, ctype, body = fetch(base + "/")
        version = re.search(r'^VERSION = "([^"]+)"', open(os.path.join(REPO, "src", "agx_env", "__init__.py"), encoding="utf-8").read(), re.M).group(1)
        src = open(os.path.join(REPO, "web", "index.html"), encoding="utf-8").read().replace("__AGX_VERSION__", version).replace("__AGX_BUILD__", ui_build())
        pattern = "^" + "[A-Za-z0-9_-]+".join(re.escape(part) for part in src.split("__AGX_TOKEN__")).replace("__AGX_WHO__", '[^"<>]*') + "$"
        check(f"{label}: GET / serves web/index.html (token and version filled in)",
              status == 200 and "text/html" in ctype and re.match(pattern, body.decode("utf-8"), re.S) is not None,
              f"HTTP {status}, {len(body)} bytes")
        for path, name, want in (("/app.css", "app.css", "text/css"), ("/app.js", "app.js", "javascript")):
            status, ctype, body = fetch(base + path)
            same = body == open(os.path.join(REPO, "web", name), "rb").read()
            check(f"{label}: GET {path} byte-identical to web/{name}", status == 200 and want in ctype and same,
                  f"HTTP {status}, {ctype}, {len(body)} bytes")
        # A fresh environment has no Pillow (it is optional): the picture routes must say "none", not fail.
        for path in ("/wall.jpg", "/art.jpg"):
            status, _, _ = fetch(base + path)
            check(f"{label}: GET {path} without Pillow answers 404, not a crash", status in (404, 200), f"HTTP {status}")
        check(f"{label}: Pillow really is absent in this fresh environment (the case being tested)",
              subprocess.run([py, "-c", "import PIL"], capture_output=True).returncode != 0)
        # /login is served only to signed-out *remote* (tailnet) browsers; a non-local Host is
        # refused with 403 here by design (DNS-rebinding guard). Load it the way that route does.
        probe = subprocess.run([py, "-c", "import dashboard, sys; t, ok = dashboard.web_asset('login.html'); "
                                "sys.stdout.write(dashboard.WEB + '\\n' + str(ok) + '\\n' + t)"],
                               cwd=neutral, env=env, capture_output=True, text=True, timeout=60)
        web_dir, ok_flag, text = (probe.stdout.split("\n", 2) + ["", "", ""])[:3]
        same = text == open(os.path.join(REPO, "web", "login.html"), encoding="utf-8").read()
        check(f"{label}: dashboard loads login.html from the installed package", ok_flag == "True" and same
              and web_dir == os.path.join(site, "agx_env", "web"), web_dir)
        status, _, _ = fetch(base + "/login", host="agx-remote.invalid")
        check(f"{label}: a non-local Host is still refused (DNS-rebinding guard intact)", status == 403, f"HTTP {status}")
        st = agx_cmd("status")
        try:
            running = json.loads(st.stdout).get("running")
        except Exception:
            running = None
        check(f"{label}: `agx status` reports running", running is True, st.stdout.strip()[-200:])
    finally:
        down = agx_cmd("down")
    check(f"{label}: `agx down`", down.returncode == 0, (down.stdout + down.stderr).strip()[-200:])
    time.sleep(0.5)
    check(f"{label}: port closed after `agx down`", fetch(base + "/api/health")[0] is None)
    added = sorted(site_snapshot(site) - before)
    check(f"{label}: nothing written into site-packages", not added, ", ".join(added[:5]))
    data = os.path.join(home, ".local", "share", "agx") if os.name != "nt" else ""
    if data:
        check(f"{label}: runtime state went to the user data dir", os.path.isdir(os.path.join(data, "state")), data)

    if label != "wheel":
        return
    print(f"-- {label}: UI files removed from the install", flush=True)
    web = os.path.join(site, "agx_env", "web")
    hidden = web + ".hidden"
    os.rename(web, hidden)
    try:
        up = agx_cmd("up")
        out = up.stdout + up.stderr
        check(f"{label}: `agx up` fails with an actionable error when UI files are missing",
              up.returncode != 0 and "web UI files are missing" in out and "AGX_WEB_DIR" in out, out.strip()[-300:])
        status, _, body = fetch(base + "/")
        check(f"{label}: GET / answers 503 with where it looked and the fix",
              status == 503 and b"AGX_WEB_DIR" in body and b"Looked in" in body, f"HTTP {status}")
        status, _, _ = fetch(base + "/api/health")
        check(f"{label}: the API still answers without the UI", status == 200, f"HTTP {status}")
    finally:
        agx_cmd("down")
        os.rename(hidden, web)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--wheel-python", default=sys.executable)
    ap.add_argument("--sdist-python", default=sys.executable)
    ap.add_argument("--dist", help="folder with an already built .whl and .tar.gz")
    ap.add_argument("--keep", action="store_true", help="keep the temporary folder")
    a = ap.parse_args()
    work = tempfile.mkdtemp(prefix="agx-wheelcheck-")
    try:
        if a.dist:
            wheel = glob.glob(os.path.join(a.dist, "*.whl"))[0]
            sdist = glob.glob(os.path.join(a.dist, "*.tar.gz"))[0]
        else:
            wheel, sdist = build(work)
        print(f"artifacts: {os.path.basename(wheel)}, {os.path.basename(sdist)}")
        run_artifact("wheel", wheel, a.wheel_python, work)
        run_artifact("sdist", sdist, a.sdist_python, work)
    finally:
        if a.keep:
            print(f"kept {work}")
        else:
            shutil.rmtree(work, ignore_errors=True)
    failed = [r for r in RESULTS if not r["ok"]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    return 1 if failed or not RESULTS else 0


if __name__ == "__main__":
    sys.exit(main())
