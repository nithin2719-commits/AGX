"""Starts the dashboard as a new user has it: no key, no opencode, no local model, and no way out to the network.
AGX_TEST_SHARED=1: the free models that need no key can be reached. Test use only."""
import os
import runpy
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
os.environ.pop("AGX_OFFLINE", None)                       # offline mode has a message of its own

import providers  # noqa: E402


def refuse(*a, **kw):
    raise urllib.error.URLError("no network in this test")


urllib.request.urlopen = refuse
if os.environ.get("AGX_TEST_SHARED"):
    real = providers.models
    providers.models = lambda prov, refresh=False: ["nvidia/nemotron-3-ultra-550b-a55b:free"] if prov == "kilo" else real(prov, refresh)
providers.key_for = lambda prov: ""
providers.opencode_bin = lambda: None
providers.ollama_up = providers.localai_up = lambda *a, **kw: False
sys.argv = [os.path.join(ROOT, "src", "dashboard.py")]
runpy.run_path(os.path.join(ROOT, "src", "dashboard.py"), run_name="__main__")
