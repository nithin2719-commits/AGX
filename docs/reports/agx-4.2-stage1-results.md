# AGX 4.2 Stage 1 — results and security review (2026-12-18)

Branch `development/agx-4.2-integration` in `~/agx-4.1-sandbox`. **Uncommitted.** Nothing tagged, pushed, merged, released or deployed. Production untouched. No external repository or dependency used.

## Verdict
Implemented and tested. **Ready for your review, not for release.** Windows is unverified.

## What changed
| Request | Result |
|---|---|
| 1. Typing approval | The approval card shows the **whole text**, the **target** (app, window title, pid) and the **effect** (for example "Presses Enter 2 times, which can send a message or run a command"). Control characters, direction marks and odd spaces are written out; every line of typed text sits behind `│ ` so it cannot pass for part of the question. The same description is used by the web card, the terminal, the phone mirror and WhatsApp. The yes covers one request only: the text and the window are looked up again after the yes, and **any change asks again** (up to 3 times, then refuses). Denial, timeout (10 min), cancellation or an approver that never showed the question: nothing is sent. |
| 2. Locked screen | Hyprland says whether the session is locked (`hyprctl locked`), checked with a running locker (hyprlock, swaylock, …), logind (locked or not in front) and screens-off. Checked **before** asking and **again after** the yes. Anything unreadable refuses. |
| 3. Dialog focus | Tab and Shift+Tab wrap inside the open dialog; Escape closes the top one; focus returns to the opener (found again if a refresh rebuilt it); the page behind is `inert` and its shortcuts do nothing. Applies to the nine dialogs, the settings panel and the phone sidebar, and nests (a dialog over the panel returns to the panel). |
| 4. Tests | 65 new (below). |
| 5. Validation | Below. |

### Also fixed (found while doing this; same hole)
- **Terminal `auto` mode approved `launch`, `press_key` (including Return), `clipboard_set`, `cursor_move`** without asking, because it compared the whole string `launch kitty` to a list of bare names. It now asks for every sensitive desktop action.
- **`agx supervise` and `agx workflow run`** approved any desktop action automatically. Now refused.
- **Routines** approver said yes to desktop input. Now refuses it.
- **`wtype` was given the text as an argument**, so text starting with `-` was read as an option (`-M ctrl -k q` pressed keys). Text now goes on stdin.
- **Terminal prompt defaulted to yes on Enter.** Desktop input needs a typed `y`; there is no "always".
- **The audit log kept typed text.** It now keeps length and a short fingerprint.
- **`run_command` could call `wtype`, `ydotool`, `xdotool`, `dotool`, `wlrctl`, `wl-copy` or `hyprctl dispatch exec|sendshortcut|movecursor`** and skip the gate. Those are now refused with a pointer to the `computer` tool. This is a guard against the plain routes, not a sandbox (see risks).
- The agent may no longer type into **AGX's own windows** (its terminal, the dashboard tab): it must name the target with the new `window` argument.

## Evidence
### Before (commit `6390d7f`, same tests and fake desktop)
- Approver was shown `[{'action': 'type_text'}]`; `wtype 'rm -rf ~/x; hello'` ran straight away; no lock check.
- The 14 new dialog tests: **25 failures and errors**.

### After
| Check | Result |
|---|---|
| Full suite | **779 tests OK** (714 before + 65 new), 10 skipped, same as the baseline run on this machine |
| `tests/test_desktop_guard.py` (51) | approval content, denial, no approver, policy that never asked, timeout, cancel before/after the yes, changed text, changed title, closed window, focus stolen, own window, ambiguous/missing window, locked (4 signals), unknown lock state (3 ways), platform without detection, locking while the question is open, every input action while locked, audit log, `run_command` routes, unattended approvers, terminal auto mode and prompt, WhatsApp "always", web card yes/no/always/timeout/cancel |
| `tests/test_web_dialogs.py` (14) | real Chromium: nine dialogs, Tab wrap both ways, no-control dialog, backdrop and close button, dialog replacing dialog, rebuilt opener, inert page and dead shortcuts, settings panel, phone sidebar, resize, card text shown as text (an `<img onerror>` stays inert), no "Always" button |
| Rejected input reaches the backend | in every rejection test the fake desktop's `input` list is empty |
| Mutation check | removing the lock check fails 20 tests; removing change detection 2; the target re-check 5; the own-window rule 2; treating "unknown" as unlocked 20 |
| Real programs (transcript kept outside the repository) | nested Hyprland on silent workspace 9, real `hyprctl`, `wtype`, `hyprlock`, a real terminal: approved text arrived exactly; denial typed nothing; text changed after the yes was asked again and only the new text was typed; real `hyprlock` made the compositor report `locked: true` and input was refused **without asking**; a wrong compositor address refused. Your focus and lock state were unchanged and the nested compositor was closed |
| Accessibility | axe-core on 22 screen/size combinations: 10 `page-has-heading-one` (moderate, best-practice), **identical on the 4.1 code**, so not caused by this change. The 4.1 report's "0 violations" did not count these |

Two existing tests needed the lock state faked (`test_agent` window test, `test_security_agx4` self-window test): they now run on a machine that may be locked or have no desktop. Neither assertion was weakened.

## Platform limits
- **Linux:** typing, keys and window changes work on **Hyprland only**: the target window cannot be identified elsewhere, so other compositors refuse (before, any `wtype` compositor worked). Needs a Hyprland that answers `hyprctl locked` (0.56.2 does).
- **Windows: UNVERIFIED.** Lock detection (input desktop name) and foreground-window targeting are written but were never run on Windows. `window` naming is not supported there (the foreground window only).
- **macOS:** no detection, so input is refused.
- Text above about 2,400 characters (as shown) is refused, not cut, so every surface can show it whole.

## Remaining risks
1. **Focus can move between the last check and the keystrokes.** AGX re-checks right before typing and reports a warning if the keyboard moved during typing, but cannot make it atomic.
2. **A window whose title changes constantly** (a terminal showing a clock or spinner) invalidates the yes each time and is refused after 3 asks. Safe, but annoying; name a steadier window.
3. **`run_command` is still a shell.** A script or `python -c` can reach the input tools. In terminal `auto` mode ordinary commands still run without asking. The new block only stops the direct routes.
4. **MCP tools** a user connects can send input outside this gate.
5. **The phone mirror (Telegram, remote control) and WhatsApp receive the full text**, including anything secret in it. "Always" from a phone counts as no. The first answer, terminal or phone, wins, as before.
6. **Chat history keeps the card text** (saved chats, browser storage).
7. `clipboard_get` is not blocked while locked (reading, not input).
8. The TUI's "Enter is not a yes" path and the phone/WhatsApp cards were tested through their logic, not in a live terminal UI or live bots.
9. A locker AGX does not know by name is caught only by the compositor's own answer; on a Hyprland without `locked` everything refuses.

## Security review
| Property | Status |
|---|---|
| Approved text is the typed text | holds: the text is copied before asking and compared after; typed from the copy |
| Approved window is the typed-into window | holds up to the keystroke (risk 1) |
| Reject, time out or cancel sends nothing | holds, tested at the backend boundary |
| Locked or unreadable refuses | holds on Hyprland; Windows unverified |
| No approval without being shown | holds: an approver that was never consulted is a refusal |
| No bypass through other agent surfaces | closed for terminal auto, supervise, workflow, routines, bots; partly for `run_command` (risk 3) |
| Secrets stay out of the audit log | holds for typed text and clipboard; the `launch` command line is still logged (redacted) as before |

## Database password (reported, not changed)
Neo4j's default password (not repeated here) is written in `dashboard.py:284`, `graph/memory.py:25` (as the default), `graph/docker-compose.yml:10`, `HOWTO.md:32` and `up.sh:45`, and in **7 commits** of history. The GitHub repository is **public**. The database listens on `127.0.0.1` only (compose maps loopback ports) and nothing was listening on 7687/7474 when checked, so the exposure is any local process or user, not the network. Treat the password as public.

**Plan (nothing done yet):**
1. **Rotate first.** Choose a new random password (`openssl rand -base64 24`), store it in `state/neo4j.pass` (mode 0600) or the existing `config.env`, never in the repository. Change it in the running container (`ALTER USER neo4j SET PASSWORD …`) and recreate the volume only if you do not need the stored facts.
2. **Stop reading it from source.** `dashboard.py` and `graph/memory.py` read `NEO4J_PASS` (no default; if missing, the graph feature reports "not configured" instead of guessing). `docker-compose.yml` uses `${NEO4J_PASS}` from an untracked `.env`. `up.sh` and `HOWTO.md` stop printing it.
3. **Add a test** that fails if a known credential string appears in tracked files.
4. **History.** Rotation makes the old value harmless. Rewriting public history (`git filter-repo` plus a force-push) is optional and breaks every clone; recommend rotation only, unless you want the string gone.
5. **Check the machine** for anything that still authenticates with the old value.
Needs your approval before any of it, including the rotation.

## Changed files
`agent.py`, `agx.py`, `agx_env/core/security.py`, `agx_env/platforms/desktop_guard.py` (new), `agxtui.py`, `routines.py`, `security.py`, `supervisor.py`, `wabot.py`, `web/app.css`, `web/app.js`, `workspace.py`; tests: `tests/test_desktop_guard.py` (new), `tests/test_web_dialogs.py` (new), `tests/test_agent.py`, `tests/agx4/security/test_security_agx4.py`. 16 files, about +1,470 / −55. The live-test transcript, the axe scan and copies of the new tests are kept outside the repository.

Rollback: discard the working tree changes (`git checkout -- . && git clean -fd` on this branch); nothing else was touched.
