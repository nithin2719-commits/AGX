"""One crew run (run.sh) with a stand-in agent: what it does when the chosen model is gone, the plan is used up, nobody is signed in,
or a task never gets done. Each of these used to end as "(no commit)" and start all over at the next tick."""
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AGENT = r'''#!/usr/bin/env bash
# a stand-in for claude and agy: writes down how it was called, then does what $FAKE says
printf '%s\n' "$*" > "$FAKE_LOG.$(ls "$FAKE_LOG".* 2>/dev/null | wc -l)"
case "$FAKE" in
  gone)   [[ "$*" == *"--model old-name"* ]] && { echo 'error: invalid model selection (--model "old-name"): not recognized as a known model'; exit 1; } ;;
  limit)  echo "You've hit your 5-hour limit · resets $RESETS"; exit 1 ;;
  signin) echo "Error: authentication required. Run 'agy' to log in, then retry."; exit 1 ;;
  idle)   echo "I looked at it, and I am not allowed to run the tests."; exit 0 ;;
esac
echo change >> work.txt
sed -i '0,/^- \[ \]/s//- [x]/' .agent-team/backlog.md
git add -A && git commit -qm "Write the first thing"
echo done
'''


@unittest.skipUnless(shutil.which("bash") and shutil.which("git") and shutil.which("flock") and os.uname().sysname == "Linux" if hasattr(os, "uname") else False,
                     "the crew runs on Linux")
class CrewRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="agx-crew-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.app, self.proj, self.bin = (os.path.join(self.tmp, d) for d in ("app", "demo", "bin"))
        for d in (os.path.join(self.app, "crew"), self.bin, os.path.join(self.proj, ".agent-team")):
            os.makedirs(d)
        for f in ("run.sh", "permissions.sh"):
            shutil.copy(os.path.join(ROOT, "crew", f), os.path.join(self.app, "crew"))
        self.write(os.path.join(self.app, "config.env"), f'LOGDIR="{self.tmp}/logs"\n')
        self.write(os.path.join(self.app, "settings.json"), '{\n  "model_claude": "opus",\n  "model_agy": "old-name"\n}\n')
        for name in ("claude", "agy"):
            self.write(os.path.join(self.bin, name), AGENT, 0o755)
        self.write(os.path.join(self.proj, ".agent-team", "backlog.md"), "# demo\n\n- [ ] Write the `first` thing with a \\b in it\n- [ ] Write the second thing\n- [ ] (S) a small one\n")
        self.write(os.path.join(self.proj, ".agent-team", "PROGRESS.md"), "# progress\n")
        self.write(os.path.join(self.proj, ".agent-team", ".gitignore"), "status-*.json\n.session-*\n.lock\n.queue-*\n")
        for c in (["init", "-q"], ["config", "user.name", "t"], ["config", "user.email", "t@example.org"], ["add", "-A"], ["commit", "-qm", "start"]):
            subprocess.run(["git", "-C", self.proj, *c], check=True, capture_output=True)

    def write(self, path, text, mode=0o644):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(path, mode)

    def read(self, name):
        with open(os.path.join(self.proj, ".agent-team", name), encoding="utf-8") as f:
            return f.read()

    def run_agent(self, agent, fake="", **env):
        """The agent's status afterwards, and how often it was really started."""
        log = os.path.join(self.tmp, f"calls-{time.time_ns()}")
        r = subprocess.run(["bash", os.path.join(self.app, "crew", "run.sh"), agent, self.proj], capture_output=True, text=True, timeout=60,
                           env=dict({k: v for k, v in os.environ.items() if not k.startswith("AGX_")}, PATH=self.bin + os.pathsep + os.environ["PATH"], FAKE=fake, FAKE_LOG=log,
                                    AGX_STATE_DIR=os.path.join(self.tmp, "state"), HOME=self.tmp, **env))
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = []
        for n in range(9):
            if not os.path.exists(f"{log}.{n}"):
                break
            with open(f"{log}.{n}", encoding="utf-8") as f:
                calls.append(f.read())
        return json.loads(self.read(f"status-{agent}.json")), calls

    def test_the_task_is_named_and_a_finished_one_is_logged(self):
        st, calls = self.run_agent("claude")
        self.assertEqual((st["state"], st["note"]), ("done", ""))
        self.assertEqual(len(calls), 1)
        self.assertIn("Your task is this line of backlog.md", calls[0])
        self.assertIn("Write the `first` thing with a \\b in it", calls[0])
        self.assertIn("--model opus", calls[0])
        self.assertRegex(self.read("PROGRESS.md"), r"\| claude \| Write the first thing")

    def test_a_model_that_is_gone_does_not_stop_the_agent(self):
        st, calls = self.run_agent("agy", "gone")
        self.assertEqual(st["state"], "done")
        self.assertEqual(st["note"], "model old-name is gone, it ran on its default")
        self.assertEqual(["--model" in c for c in calls], [True, False])

    def test_a_used_up_plan_waits_until_it_has_room_again(self):
        soon = time.time() + 7200
        st, calls = self.run_agent("claude", "limit", RESETS=time.strftime("%I:%M%p", time.localtime(soon)).lower())
        self.assertEqual(st["state"], "limit")
        self.assertIn("its plan is used up until", st["task"])
        self.assertNotIn("no commit", self.read("PROGRESS.md"))
        with open(os.path.join(self.tmp, "state", "crew", "claude.limit"), encoding="utf-8") as f:
            self.assertAlmostEqual(int(f.read().split("\t")[0]), soon, delta=90)
        st, calls = self.run_agent("claude")
        self.assertEqual((st["state"], calls), ("limit", []))                       # not even started
        self.assertEqual(self.run_agent("agy", "gone")[0]["state"], "done")         # the other one still works
        self.write(os.path.join(self.tmp, "state", "crew", "claude.limit"), "1\tlong ago\n")
        self.assertEqual(self.run_agent("claude")[0]["state"], "done")

    def test_a_time_that_has_passed_today_means_tomorrow_and_no_time_means_an_hour(self):
        for resets, ahead in ((time.strftime("%I:%M%p", time.localtime(time.time() - 3600)).lower(), 23 * 3600), ("", 3600),
                              (time.strftime("%b %d, %I:%M%p", time.localtime(time.time() + 3 * 86400)) + " (Asia/Kolkata)", None)):
            self.run_agent("claude", "limit", RESETS=resets)
            path = os.path.join(self.tmp, "state", "crew", "claude.limit")
            with open(path, encoding="utf-8") as f:
                at = int(f.read().split("\t")[0]) - time.time()
            if ahead:
                self.assertAlmostEqual(at, ahead, delta=120)
            else:
                self.assertTrue(2 * 86400 < at < 4 * 86400, at)                      # a date, in the zone it names
            self.write(path, "")

    def test_an_agent_that_is_signed_out_says_so_and_costs_the_task_nothing(self):
        for _ in range(4):
            st, calls = self.run_agent("agy", "signin")
            self.assertEqual(len(calls), 1)
        self.assertEqual(st["state"], "error")
        self.assertIn("authentication required", st["task"])
        self.assertNotIn("no commit", self.read("PROGRESS.md"))
        self.assertIn("first", self.run_agent("agy", "gone")[1][0])                 # still the same task

    def test_a_task_that_stays_open_three_times_gives_way_and_then_waits_for_you(self):
        asked = [self.run_agent("claude", "idle")[1] for _ in range(6)]
        self.assertTrue(all("Write the `first` thing" in c[0].split("Change its")[1][:120] for c in asked[:3]))
        self.assertTrue(all("Write the second thing" in c[0].split("Change its")[1][:120] for c in asked[3:]))
        st, calls = self.run_agent("claude", "idle")
        self.assertEqual((st["state"], calls), ("stuck", []))
        self.assertIn("2 open task(s)", st["task"])
        self.assertEqual(self.read("PROGRESS.md").count("(no commit)"), 6)
        st, calls = self.run_agent("agy", "gone")                                    # the other agent may still try
        self.assertEqual(st["state"], "done")


if __name__ == "__main__":
    unittest.main()
