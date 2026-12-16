# AGX 4.1 — final report (2026-12-16, final verification)

Branch `development/agx-4.1` (from `b7fe871`), worktree `~/agx-4.1-sandbox`. **Committed locally only** (approved for this step); nothing is tagged, pushed, merged, released or deployed.
Production `~/agent-team` (3.1.1, `1f3121c`): one approved change only, three CSS lines for the clock in `web/app.css` (backup in `~/AGX-4.1-release/backup/`).
The double-loading fix and everything else below is **not** on production. Evidence: `~/AGX-4.1-release/evidence/`; tools: `~/AGX-4.1-release/tools/`.

## 1. Verdict
**CONDITIONAL GO — fit to review and to commit to the development branch. Not a release, not a production change.**
Conditions: a real-voice speech check (**not yet performed**); your approval for any tag, push, merge or migration; your eyes on the opening on your own screen; Windows stays unverified.

## 2. Feature matrix
| Area | State | Evidence |
|---|---|---|
| Chat: stream, stop (model stops too), regenerate, edit-and-resend (last turn), copy | done | `test_web_chat.py` |
| Chat: export md/json, rename, delete+Undo/Ctrl+Z, code colour, token meter, history trimming, over-long refusal | done | `test_web_chat.py`, `test_chat_limits.py` |
| Chat: edit/regenerate older turns, branching | **not built** | |
| Honest connection state ("Can't reach AGX", lost/back online) | done | `test_web_chat.py` |
| Agents: status, retry failed, cancel, restart cancelled, **pause**, resume, checkpoint recovery, parallel steps | done | `test_supervisor_lifecycle.py`, `test_web_pause.py` |
| Voice: mic flow, refused/missing mic, finish early | done with synthetic audio; real device opens/captures/releases | `test_web_voice.py`, `evidence/voice/real_mic.txt` |
| Voice: interrupting a spoken reply | works with synthetic input (Interrupt button) | `evidence/voice/synthetic_live.jsonl` |
| Voice: recognition of a real person's speech | **NOT VERIFIED** (see §3a) | |
| Voice: talking over a reply, long live sessions, device switching | **not tested** | |
| Pillow | decided **optional** (`pip install "agx[pictures]"`), documented in `docs/PACKAGING.md`, both cases tested | `NoPillow` tests, wheel check |
| Design system document | done | `docs/design-system.md` |

## 3. UI / UX and loading audit
- **Double load fixed:** after the opening the app fades in once; the old second staged reveal and gauges counting from 0 are gone (test).
- **Idle churn:** a refresh that changes nothing writes nothing (test); idle DOM rewrites about 2–3 /s on most screens, home ≈ 7 /s (clock and live gauges).
- **Layout shift:** all screens ≤ 0.03 (Computer was 0.109; now 0.022; test).
- **Requests:** one extra `ws_computer` call at startup; idle polling 18–60 requests/min; the home deck stops polling when you leave it.
- **Loading/error states:** skeletons and reserved space; unreachable server is named; nothing real is hidden.
- Cold start, refresh (short opening, gone at ≈1.9 s), navigation and returning session checked (`evidence/smooth.json`).
- Panels (settings/keys, Look, shortcuts, palette, add repo, agent models, model menu, voice dock) screenshot-reviewed at 1440 and 390 px: consistent, no overflow or errors (`evidence/panels`). They were not redesigned.

## 3a. Voice verification
**Real-voice validation has NOT been performed.** A logged sandbox session was set up for a spoken test; the reply said it was done, but the server recorded
no voice session, transcript or reply (`evidence/voice/user_session.jsonl` holds only `ready`), and the live app showed no voice activity either. Nothing is claimed from it.

What was verified instead:
| Check | Input | Result |
|---|---|---|
| Real microphone opens, captures, releases; app's mic button starts and ends a capture | real Intel ALC285, room sound, levels only | pass (`evidence/voice/real_mic.txt`): opens in 81 ms, signal at 101 ms |
| Whole live turn: speech → text → local model → spoken reply | synthetic fake mic | pass: heard exactly; STT 0.10 s; model first word 4.0 s; speech synthesis 6.2 s for 70 characters (≈ 10 s to audio) |
| Interrupt while speaking; then back to listening; End releases the mic | synthetic | pass |
| Silence produces no text and no message | synthetic silent file | pass (`test_web_voice_silence.py`) |
| Five capture turns in a row, mic released each time | synthetic | pass |
| Refused / missing microphone | simulated | pass |

**Failure observed:** offline, the local model answered "What is the weather like today?" with an invented forecast ("partly cloudy, 75 °F"). Voice replies can state made-up facts when no tool or network is available. Not fixed.
To do the spoken test: `bash ~/AGX-4.1-release/tools/voice_session.sh`, open http://127.0.0.1:8811, use Live Voice; turns are logged to `evidence/voice/user_session.jsonl`.

## 3b. Pause and resume, end to end (`tests/test_web_pause.py`, real dashboard and browser, stand-in agents)
Checked: the button appears while step one runs; one request per click; "Pausing…" is shown and disabled; the step in progress finishes and the next does not start;
no agent is left showing as busy; the page updates by itself to "paused" with Resume; two full pause/resume rounds; each step ran exactly once; a finished run offers no controls;
a second resume of a running run is refused; a click with AGX unreachable says "Could not pause"; pausing a finished run is refused.
**Defects found by this test and fixed** (all three tests failed before the fix):
1. No Pause button during a run's first step (the page only refreshed when a step finished).
2. A second resume could start the same run twice.
3. An unreachable server on Pause, Resume or Cancel went unhandled; failures are now said.
Also hardened: the plan view no longer crashes on a plan without analysis data.

## 4. Opening animation
Redesigned (direction A, pixel iris). Frames: `evidence/opening/` contact sheets; recordings `opening_full.webp`, `opening_reduced_motion.webp` (headless).
Skip by any key or click, reduced motion, first-frame start and clean handover are tested.

### Measured on real hardware (headed Chrome, 2560×1440 at 240 Hz panel, window 1440×880)
| GPU path | Result |
|---|---|
| **Intel Iris Xe (your default), hardware accelerated** | median **238 fps** in opening, settling and at rest; p95 12.5 ms at rest; **startup hitches in the first 3 s: worst 261, 387 and 828 ms** over 3 runs. Main-thread long task only 84–126 ms, so the big stalls are browser/GPU start-up work (not proven) |
| **NVIDIA RTX 3070 Ti (forced offload, not your setup)** | a plain animation runs at 238 fps, but AGX at full motion fell to 9–60 fps after the opening; with animations off 238 fps; with reduced motion 238 fps. Cost comes from animating under large blurred panels. **Not fixed** |
Software-rendering numbers are in the performance report and are separate from these.

## 5. Accessibility
axe-core: **0 violations, 22 screen/size combinations**. Contrast measured on pixels: black wallpaper **0** failures; your wallpaper 0 failures on the last full measure after the timestamp fix; pure-white worst case **3** (Computer screen details, 1.7–2.4:1), down from 53 after bright wallpapers darken the panels.
Not done: full keyboard walk of every screen; screen-reader listening test.

## 6. Performance (measured)
Load ≈ 0.6 s (headless), JS heap 3 MB, idle server 0 % CPU / 104 MB; 300-message chat renders in 16–22 ms. STT 0.13–0.15 s; TTS ≈ real time on CPU. No estimates are mixed into these.

## 7. Security findings
No policy or permission change. New surface: `chat_search`, `pause` (token-checked like the others); `hl()` escaping tested against hostile input.
Open: a timed-out agent step's worker thread is abandoned, not killed; recent chats remain in `localStorage`. Bots, MCP, browser automation and Remote Control were **not** reviewed. See `agx-4.1-security-review.md`.

## 8. Cross-platform
| Platform | Result |
|---|---|
| Arch (native) | **714 tests OK, 4 skipped** |
| Debian 12, Ubuntu 24.04 (containers, non-browser suite) | 714 run on each, 66 skipped, **2 tests FAIL** on each: `TestRunCode.test_python_hello_world` and `test_python_reads_stdin`. Environment-related (`bwrap` cannot create namespaces in a rootless container). They are failures, not passes; the sandbox was not weakened, so `run_code` is **unverified** on both |
| Clean install: wheel and sdist, Python 3.10 venv, no Pillow | **49/49** checks |
| Windows 10/11 | **UNVERIFIED: not tested; no native Windows compatibility is claimed** |
| Firefox, Safari | not tested |

## 9. Remaining defects and gaps
1. Startup hitches in the first 3 s on real hardware (cause not proven).
2. Poor frame rate on the NVIDIA offload path while anything animates.
3. 3 contrast failures on a pure-white wallpaper (Computer screen).
4. Real human speech not verified; talking over a reply, long live sessions, device switching untested.
   Voice is slow on this machine (≈ 10 s from end of speech to spoken reply) and the offline model can invent facts.
5. Edit/regenerate only for the last turn.
6. Abandoned worker thread after a step timeout; `step_timeout` argument has no effect.
7. Live 3.1.1 still has the double loading and the clock timing lag.
8. Windows unverified.

## 10. Rollback
- **Sandbox:** nothing left it. The base commit `b7fe871` is untouched. A full backup of the work is in `~/AGX-4.1-release/backup/`
  (`2026-12-16-work.patch` for changed files, `2026-12-16-untracked.tgz` for new ones; the 12-15 pair is the earlier state).
- **Production CSS:** copy `~/AGX-4.1-release/backup/prod-app.css.before-clockfix-2026-12-16` over `~/agent-team/web/app.css`.
