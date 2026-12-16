# AGX 4.1 — agent lifecycle test results

New file: `tests/test_supervisor_lifecycle.py` (16 tests; a fake runner stands in for the agents; throwaway state).
All pass. Older coverage kept: `test_agx2_os.py::test_04…`, `test_agx3_os.py::test_supervisor_gaps_adaptive_replan_approval_cancel_and_recovery`.

| Scenario | Result |
|---|---|
| Failed step stops the run; steps after it do not run | pass |
| **Resume after failure retries only the failed step, finished work is not redone** | pass — **failed before the fix** (resume re-failed at once) |
| Cancel a paused run: stays cancelled | pass |
| **Resume of a cancelled run is refused; `restart=True` runs it again; asking twice does not slip through** | pass — fixed (it was held only by a leftover flag) |
| Cancel a finished run: no change | pass |
| Resume a completed run: no work, still completed | pass |
| Cancel while two steps run at once: both stop, the next step never starts | pass |
| Three 0.4 s independent steps finish in under 1 s (truly parallel) | pass |
| Six runs at once keep separate state and goals | pass |
| Cancelling one run does not touch another | pass |
| A hung step times out and fails the run (per-step `timeout_s`) | pass |
| Interrupted (crashed) run is found and resumes from its checkpoint, running only what is left | pass |
| Half-written checkpoint file ignored; corrupt checkpoint skipped | pass |

UI: Command Center → Supervisor shows a run's status and step count; **Retry** now appears for failed runs
(Resume for paused/interrupted, Cancel for running/paused/awaiting approval).

Limits: the tests use a fake agent, not real models. A timed-out step's worker thread is abandoned, not killed (see architecture report).
Not tested: multi-agent coordination with real models. The Pause and Resume buttons, their web actions and page updates are tested end to end in `tests/test_web_pause.py` (added 2026-12-16; see final report §3b).

## Added 2026-12-16
- A run is saved as `running` before its first step, so it can be listed, paused, cancelled or recovered at once.
- **Pause** (new, with a button in the Command Center): stops before the next step, the running step finishes; resume completes the run. Pausing a finished or unknown run is refused.
