# AGX 4.1 — feature matrix

Legend: **Done+tested** = works, browser/unit test passes. **Existed** = already worked before 4.1 and now has a test.
**Not started** = honestly not done.

## Chat (tests: `tests/test_web_chat.py`, 18 browser tests against a stand-in model; `tests/test_chat_limits.py`)
| Feature | State | Evidence |
|---|---|---|
| Streaming | Existed, tested | reply streams in; `test_a_reply_streams_in_and_the_meter_counts_it` |
| Cancel (Esc, stop button) | Existed, tested; the model stops too | the stand-in model sees the disconnect and produces nothing more |
| "Stopped" survives reload / other browser | **New** | server keeps the flag |
| Regenerate (last answer) | Existed; label now says "Regenerate"; tested | same question resent, answer replaced |
| Edit and resend (last question) | Existed, tested | earlier turns kept, new text sent |
| Copy message | Existed for replies; **new** for your own | tested |
| Export Markdown / JSON | **New** | download content checked |
| Rename chat | **New** | saved on the server, seen from a browser that never had it |
| Delete with Undo, Ctrl+Z | **New** | server copy removed only after 8 s |
| Syntax colour | **New**, own lexer (py, js/ts, json, sh, c/c++, java/c#/kotlin, go, rust, sql, css, html, diff) | roundtrip + injection checks; 52 KB in 14 ms |
| Context / token meter | **New** by the server's real limits; estimate at 4 chars/token, labelled as such | trimmed / too-long states |
| History trimming, over-long refusal | **New** | 20×9,000-char history sent without error |
| Edit/regenerate on older messages | **Not started** (only the last turn) | |
| Branching conversations | **Not started** | |

## Screens
| Area | State |
|---|---|
| Design tokens (type, spacing, radius, elevation, motion, layers) | Done; applied across the stylesheet |
| Opening animation | Redesigned (direction A + pixel iris), tested for first-frame start, handover, reduced motion, pixel cap |
| Clock | Fixed (second/minute boundaries; one-line layout) |
| Command Center, Crew, empty states | Polished (copy, skeletons, errors, disabled-with-reason) |
| Accessibility | axe clean on 22 screen/size combinations; contrast from 185 below AA to 0 on a black wallpaper, 3 on a pure-white one |
| Settings/keys, Look panel, voice dock, onboarding, memory and browser surfaces | **Audited (axe, contrast, overflow) but not restyled** |
| Design-system document | Written: `docs/design-system.md` |

## Agents
Failed-run retry, cancelled-run restart and **pause** (stops before the next step): **new**, tested (`tests/test_supervisor_lifecycle.py`, 16 tests).
Resume, approval, crash recovery, adaptive replanning, parallel steps: existed, covered by older and new tests.

## Voice
Mic flow and recovery tested with a synthetic fake microphone (`tests/test_web_voice.py`). See the voice report.
Streaming STT, wake word UI, AudioWorklet capture: **not started**.
