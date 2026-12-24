#!/usr/bin/env python3
"""Your own web search engine: SearXNG in a container, at http://127.0.0.1:8888.

Without a search key AGX could only fall back to Wikipedia. SearXNG is an
open-source metasearch engine that you run yourself: it asks Google, Bing,
DuckDuckGo, Brave, Wikipedia and others for you and merges the results, with
no account, no key and no tracking. It listens on this machine only.

It runs in Docker when Docker is up, else in Podman, which needs neither root
nor a daemon. When it is found switched off (after a restart, say), wake()
starts it again in the background.

  localsearch.py setup      start it (the image is pulled once) and use it for web_search
  localsearch.py status
  localsearch.py stop | start | remove
"""
import json, os, secrets, shutil, subprocess, sys, threading, time, urllib.parse, urllib.request

NAME = "agx-searxng"
IMAGE = os.environ.get("AGX_SEARXNG_IMAGE", "docker.io/searxng/searxng:latest")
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
outgoing:
  request_timeout: 2.0          # one slow engine must not hold up the rest
  max_request_timeout: 3.0
search:
  safe_search: 0
  formats:
    - html
    - json
"""


class SearchSetupError(Exception):
    pass


_ENGINE = {"name": "", "at": 0.0}


def engine():
    """'docker' when its daemon answers, else 'podman', else a SearchSetupError that says what to do."""
    if _ENGINE["name"] and time.time() - _ENGINE["at"] < 120:
        return _ENGINE["name"]
    why = []
    for name in ("docker", "podman"):
        if not shutil.which(name):
            continue
        try:
            r = subprocess.run([name, "info"], capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            why.append(f"{name} does not answer")
            continue
        if r.returncode == 0:
            _ENGINE.update(name=name, at=time.time())
            return name
        why.append(f"{name}: " + ((r.stderr or "").strip().splitlines()[-1:] or ["not running"])[0][:160])
    raise SearchSetupError("needs Podman or Docker. " + ("; ".join(why) if why else
                           "Install one: sudo pacman -S podman (it needs no root to run)"))


def _run(*args, timeout=60):
    tool = engine()
    try:
        return subprocess.run([tool, *args], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise SearchSetupError(f"{tool} {args[0]} took too long") from None


def _state():
    """'running', 'stopped' or '' (no container)."""
    r = _run("container", "inspect", "-f", "{{.State.Running}}", NAME)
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


def _conf():
    """Its settings folder: one for each engine, as Docker's container takes over the owner of its own."""
    return CONF + ("-podman" if engine() == "podman" else "")


def _settings():
    os.makedirs(_conf(), exist_ok=True)
    p = os.path.join(_conf(), "settings.yml")
    if not os.path.exists(p):
        with open(p, "w") as f:
            f.write(SETTINGS.format(secret=secrets.token_hex(24)))
    return p


def setup(wait=90, say=print):
    """Start SearXNG (creating it the first time) and save its address as
    AGX's search engine. Returns the URL."""
    _settings()
    st = _state()
    if st == "stopped":
        say("starting your SearXNG…")
        r = _run("start", NAME)
        if r.returncode:
            raise SearchSetupError(f"could not start it: {(r.stderr or r.stdout).strip()[-200:]}")
    elif not st:
        say("first run: fetching SearXNG (about 70 MB, once)…")
        r = _run("run", "-d", "--name", NAME, "--restart", "unless-stopped", "-p", f"127.0.0.1:{PORT}:8080",
                 "-v", f"{_conf()}:/etc/searxng", "-e", f"SEARXNG_BASE_URL={URL}/", IMAGE, timeout=900)
        if r.returncode:
            raise SearchSetupError(f"{engine()} run failed: " + (r.stderr or r.stdout).strip()[-300:])
    t0 = time.time()
    while time.time() - t0 < wait:
        if answers():
            break
        time.sleep(1.5)
    else:
        logs = _run("logs", "--tail", "15", NAME).stdout[-800:]
        raise SearchSetupError(f"SearXNG started but does not answer on {URL} yet.\n{logs}")
    import agent
    agent.save_setting("searxng", URL)
    return URL


_WAKE = {"at": 0.0, "thread": None}


def wake():
    """Start the engine again in the background if it was set up here and is switched off. Never waits, and tries at most
    once in five minutes. True when a start was begun."""
    if os.environ.get("SEARXNG_URL", "").rstrip("/") != URL or time.time() - _WAKE["at"] < 300:
        return False
    _WAKE["at"] = time.time()

    def go():
        try:
            if not answers(2):
                setup(say=lambda m: None)
        except Exception:                          # nothing to start it with: search goes on with the other engines
            pass
    _WAKE["thread"] = threading.Thread(target=go, name="searxng-wake", daemon=True)
    _WAKE["thread"].start()
    return True


def status():
    import providers                              # loads config.env: is SEARXNG_URL set?
    try:
        st = _state()
    except SearchSetupError as e:
        return {"container": "", "error": str(e), "url": URL, "answers": False}
    return {"container": st or "none", "engine": engine(), "url": URL, "answers": st == "running" and answers(),
            "in_use": os.environ.get("SEARXNG_URL", "").rstrip("/") == URL}


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        if cmd == "setup":
            print(f"ready: {setup()} (saved as SEARXNG_URL)")
        elif cmd == "status":
            print(json.dumps(status(), indent=1))
        elif cmd in ("stop", "start"):
            done = _run(cmd, NAME)
            print((done.stdout or done.stderr).strip())
        elif cmd == "remove":
            print((_run("rm", "-f", NAME).stdout).strip() or "removed")
        else:
            sys.exit(__doc__)
    except SearchSetupError as e:
        sys.exit(f"search: {e}")
