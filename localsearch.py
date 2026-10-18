#!/usr/bin/env python3
"""Your own web search engine: SearXNG in Docker, at http://127.0.0.1:8888.

Without a search key AGX could only fall back to Wikipedia. SearXNG is an
open-source metasearch engine that you run yourself: it asks Google, Bing,
DuckDuckGo, Brave, Wikipedia and others for you and merges the results, with
no account, no key and no tracking. It listens on this machine only.

  localsearch.py setup      start it (the image is pulled once) and use it for web_search
  localsearch.py status
  localsearch.py stop | start | remove
"""
import json, os, secrets, shutil, subprocess, sys, time, urllib.parse, urllib.request

NAME = "agx-searxng"
IMAGE = os.environ.get("AGX_SEARXNG_IMAGE", "searxng/searxng:latest")
PORT = int(os.environ.get("AGX_SEARXNG_PORT", "8888"))
URL = f"http://127.0.0.1:{PORT}"
CONF = os.path.expanduser("~/.agx/searxng")

SETTINGS = """# AGX's own SearXNG (localsearch.py). Only reachable from this machine.
use_default_settings: true
general:
  instance_name: "AGX search"
server:
  secret_key: "{secret}"
  limiter: false
  image_proxy: false
  public_instance: false
search:
  safe_search: 0
  formats:
    - html
    - json
"""


class SearchSetupError(Exception):
    pass


def _docker(*args, timeout=60):
    if not shutil.which("docker"):
        raise SearchSetupError("Docker is not installed (sudo pacman -S docker, then enable it)")
    try:
        return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise SearchSetupError(f"docker {args[0]} took too long") from None


def _state():
    """'running', 'stopped' or '' (no container)."""
    r = _docker("inspect", "-f", "{{.State.Running}}", NAME)
    if r.returncode:
        return ""
    return "running" if r.stdout.strip() == "true" else "stopped"


def answers(timeout=5):
    try:
        url = URL + "/search?" + urllib.parse.urlencode({"q": "agx", "format": "json"})
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "AGX/1.0"}), timeout=timeout) as r:
            return "results" in json.load(r)
    except Exception:
        return False


def _settings():
    os.makedirs(CONF, exist_ok=True)
    p = os.path.join(CONF, "settings.yml")
    if not os.path.exists(p):
        with open(p, "w") as f:
            f.write(SETTINGS.format(secret=secrets.token_hex(24)))
    return p


def setup(wait=90, say=print):
    """Start SearXNG (creating it the first time) and save its address as
    AGX's search engine. Returns the URL."""
    info = _docker("info", timeout=20)
    if info.returncode:
        msg = (info.stderr or "").strip().splitlines()[-1:] or ["docker is not running"]
        raise SearchSetupError(f"Docker is not usable: {msg[0][:200]} (start it: sudo systemctl start docker)")
    _settings()
    st = _state()
    if st == "stopped":
        say("starting your SearXNG…")
        _docker("start", NAME)
    elif not st:
        say("first run: fetching SearXNG (about 70 MB, once)…")
        r = _docker("run", "-d", "--name", NAME, "--restart", "unless-stopped", "-p", f"127.0.0.1:{PORT}:8080",
                    "-v", f"{CONF}:/etc/searxng", "-e", f"SEARXNG_BASE_URL={URL}/", IMAGE, timeout=900)
        if r.returncode:
            raise SearchSetupError("docker run failed: " + (r.stderr or r.stdout).strip()[-300:])
    t0 = time.time()
    while time.time() - t0 < wait:
        if answers():
            break
        time.sleep(1.5)
    else:
        logs = _docker("logs", "--tail", "15", NAME).stdout[-800:]
        raise SearchSetupError(f"SearXNG started but does not answer on {URL} yet.\n{logs}")
    import agent
    agent.save_setting("searxng", URL)
    return URL


def status():
    import providers                              # loads config.env: is SEARXNG_URL set?
    try:
        st = _state()
    except SearchSetupError as e:
        return {"container": "", "error": str(e), "url": URL, "answers": False}
    return {"container": st or "none", "url": URL, "answers": st == "running" and answers(),
            "in_use": os.environ.get("SEARXNG_URL", "").rstrip("/") == URL}


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        if cmd == "setup":
            print(f"ready: {setup()} (saved as SEARXNG_URL)")
        elif cmd == "status":
            print(json.dumps(status(), indent=1))
        elif cmd in ("stop", "start"):
            print((_docker(cmd, NAME).stdout or _docker(cmd, NAME).stderr).strip())
        elif cmd == "remove":
            print((_docker("rm", "-f", NAME).stdout).strip() or "removed")
        else:
            sys.exit(__doc__)
    except SearchSetupError as e:
        sys.exit(f"search: {e}")
