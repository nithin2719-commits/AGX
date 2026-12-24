"""Starts the dashboard with a scripted model behind the CTF solver: the real engine, sandbox and flag check, no
network. A description containing SLOW is worked on until Stop. Test use only."""
import json
import os
import runpy
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import ctfagent  # noqa: E402


def script(prov, model, messages, tools=None, **kw):
    task = messages[1]["content"]
    ran = any(m["role"] == "tool" for m in messages)
    flag = "flag{second_answer}" if "refused these" in task else "flag{first_answer}"
    if "SLOW" in task:
        time.sleep(0.2)
        return "still looking", "", []
    if not ran:
        return "", "", [("shell", json.dumps({"command": "cat data.txt"}))]
    return "", "", [("submit_flag", json.dumps({"flag": flag, "how": "read the file"}))]


ctfagent.ask = script
ctfagent.lineup = lambda local=False: [("fake", "scripted")]
sys.argv = [os.path.join(ROOT, "src", "dashboard.py")]
runpy.run_path(os.path.join(ROOT, "src", "dashboard.py"), run_name="__main__")
