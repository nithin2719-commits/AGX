"""stop.sh, the red button of the Crew page: it says that it stops every agent and turns off the timers. The timer that runs
the crew (agent-cycle) was not among those it turned off, so three hours later everything started again."""
import os
import shutil
import subprocess
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKER = """#!/usr/bin/env bash
printf '{"state":"working","pid":%s}' $$ > "$2/.agent-team/status-$1.json"
sleep 47 &
wait
"""
CYCLE = """#!/usr/bin/env bash
D="$(cd "$(dirname "$0")/.." && pwd)"
while read -r p; do bash "$D/crew/run.sh" claude "$p"; done < "$D/projects.conf"
"""
SYSTEMCTL = """#!/usr/bin/env bash
echo "$*" >> "$CALLS"
case "$*" in *is-enabled*|*is-active*) [[ " $ON " == *" ${!#} "* ]] ;; esac
"""


@unittest.skipUnless(os.name == "posix" and all(map(shutil.which, ("bash", "pgrep", "ps"))) and os.path.isdir("/proc/self"), "the crew runs on Linux")
class Stop(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="agx-stop-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.app, self.calls = os.path.join(self.tmp, "app"), os.path.join(self.tmp, "calls")
        self.projects = [os.path.join(self.tmp, n) for n in ("one", "two")]
        for d in (os.path.join(self.app, "crew"), os.path.join(self.tmp, "bin"), *(os.path.join(p, ".agent-team") for p in self.projects)):
            os.makedirs(d)
        shutil.copy(os.path.join(ROOT, "crew", "stop.sh"), os.path.join(self.app, "crew"))
        for name, text in (("app/crew/run.sh", WORKER), ("app/crew/cycle.sh", CYCLE), ("bin/systemctl", SYSTEMCTL), ("app/projects.conf", "\n".join(self.projects) + "\n")):
            with open(os.path.join(self.tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
            os.chmod(os.path.join(self.tmp, name), 0o755)

    def start(self, *cmd):
        p = subprocess.Popen(["bash", *cmd], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.wait()))
        return p

    def works_on(self, project, timeout=10):
        end, f = time.time() + timeout, os.path.join(project, ".agent-team", "status-claude.json")
        while not (os.path.exists(f) and os.path.getsize(f)) and time.time() < end:
            time.sleep(.05)
        self.assertTrue(os.path.exists(f), project)

    def stop(self, *args, on=""):
        r = subprocess.run(["bash", os.path.join(self.app, "crew", "stop.sh"), *args], capture_output=True, text=True, timeout=30,
                           env=dict(os.environ, PATH=os.path.join(self.tmp, "bin") + os.pathsep + os.environ["PATH"], CALLS=self.calls, ON=on))
        return r.stdout

    def test_everything_stops_the_cycle_and_its_timer_too(self):
        cycle = self.start(os.path.join(self.app, "crew", "cycle.sh"))
        self.works_on(self.projects[0])
        said = self.stop("--timers", on="agent-cycle.timer")
        self.assertIsNotNone(cycle.wait(5))
        self.assertFalse(os.path.exists(os.path.join(self.projects[1], ".agent-team", "status-claude.json")), "the next project never started")
        with open(self.calls, encoding="utf-8") as f:
            self.assertIn("--user disable --now agent-cycle.timer\n", f.read())
        self.assertIn("timers off: agent-cycle.timer", said)

    def test_timers_that_are_off_are_left_alone(self):
        self.assertIn("no timer was on", self.stop("--timers"))
        with open(self.calls, encoding="utf-8") as f:
            self.assertNotIn("disable", f.read())

    def test_stopping_one_project_leaves_the_others_and_the_cycle(self):
        other = self.start(os.path.join(self.app, "crew", "run.sh"), "agy", self.projects[1])
        cycle = self.start(os.path.join(self.app, "crew", "cycle.sh"))
        self.works_on(self.projects[0])
        self.stop(self.projects[0])
        self.works_on(self.projects[1])                                  # the cycle went on
        self.assertIsNone(cycle.poll())
        self.assertIsNone(other.poll(), "a worker on another project is not touched")
        self.stop()
        self.assertIsNotNone(cycle.wait(5))
        self.assertIsNotNone(other.wait(5))


if __name__ == "__main__":
    unittest.main()
