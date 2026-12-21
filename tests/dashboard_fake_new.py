"""Starts the dashboard as a new user has it: no key, no opencode, no local model, and no way out to the network.
Test use only."""
import os
import runpy
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.pop("AGX_OFFLINE", None)                       # offline mode has a message of its own

import providers  # noqa: E402


def refuse(*a, **kw):
    raise urllib.error.URLError("no network in this test")


urllib.request.urlopen = refuse
providers.key_for = lambda prov: ""
providers.opencode_bin = lambda: None
providers.ollama_up = providers.localai_up = lambda *a, **kw: False
sys.argv = [os.path.join(ROOT, "dashboard.py")]
runpy.run_path(os.path.join(ROOT, "dashboard.py"), run_name="__main__")
