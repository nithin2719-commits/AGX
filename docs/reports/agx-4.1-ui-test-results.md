# AGX 4.1 — UI test results (first pass)

Date: 2026-12-14 · Branch `development/agx-4.1` · Working tree (uncommitted) on top of `b7fe871`.

## Environment
- Python 3.12.13 (scratch venv with the repo's requirements and Playwright 1.65.3).
- Browser: `/usr/bin/google-chrome-stable`, headless. Headless rendering here is SwiftShader (software
  GL) whatever the GPU flags; real-GPU timing is therefore **not** covered.
- Isolated dashboard: free port, temporary `HOME` and `AGX_STATE_DIR`, `AGX_OFFLINE=1`. Never :8765.

## New tests — `tests/test_web_ui.py`
| Test | Guards | Working tree | `b7fe871` |
|------|--------|--------------|-----------|
| ChatSearch.test_words_inside_a_chat_find_it | D11 | pass | error (no `chat_search`) |
| ChatSearch.test_every_word_must_be_there | D11 | pass | error |
| ChatSearch.test_empty_and_one_letter_queries_find_nothing_without_error | D11 | pass | error |
| WebApp.test_clock_ticks_on_the_second_and_reads_00_after_midnight | D1–D3 | pass | fail |
| WebApp.test_command_center_title_is_whole_on_desktop_and_phone | D10 | pass | fail |
| WebApp.test_effect_canvases_stay_under_the_pixel_cap | D7 | pass | error (no `fxDpr`) |
| WebApp.test_fold_button_says_what_it_will_do | D9 | pass | error (no visible way back) |
| WebApp.test_opening_holds_its_css_until_the_first_frame | D4 | pass | fail |
| WebApp.test_opening_starts_on_its_first_frame_and_hands_over | D4, D6 | pass | fail |
| WebApp.test_reduced_motion_opening_leaves_without_a_running_loop | D8 (guard) | pass | pass |
| WebApp.test_reload_plays_the_short_opening | D4 | pass | error |
| WebApp.test_sidebar_search_finds_words_inside_chats | D11 | pass | error |

12/12 pass on the working tree (34–39 s). 11/12 fail on `b7fe871` (4 failures, 7 errors).
The browser class skips itself without Playwright/Chromium or with `AGX_SKIP_BROWSER=1`;
the `ChatSearch` class needs no browser.

## Full suite
`python -m unittest discover -s tests -t .` with a temporary `AGX_STATE_DIR`:
**649 tests, OK (3 skipped)** — the 637 from 4.0.1 plus the 12 above. The 3 skips need
`AGX_LIVE_TESTS=1` (live services), as in 4.0.1. No existing test was changed.

## Measurements
| Probe | Before (`b7fe871`) | After |
|-------|--------------------|-------|
| Deck seconds flip after the real second (6 s × 3 locales) | 104–111 / 572–582 / 986–995 ms (per load) | 16–26 ms |
| Bar clock minute flip | up to 10 s late | < 50 ms (fake clock) |
| Midnight format | `00:05` (h23 now pinned) | `00:05` |
| Opening, warm, 1440×900 (3 runs): first-frame → leave | 2.66–2.77 s from script start | 2.85–2.90 s from page start, ≥ 2.5 s from first frame |
| Opening, warm: median / p95 / worst frame | 50 / 117–133 / 317–367 ms | 17–33 / 108–133 / 183–367 ms |
| Opening, cold first load: worst frame | 5094 ms | 488 ms |
| App painted under the opening | yes | no (`visibility: hidden` until leave) |
| Opening canvas size, 1536×864 CSS @ 1.667 | 3 × 3.69 MP | 3 × 2.1 MP |
| Opening canvas draws/s on a 240 Hz panel | 240 | 120 (60–165 Hz panels unchanged) |

CPU throttling 4× and 8× (3 runs each, both versions): no material difference between old and new
(lock 1.41–1.64 s / 2.02–2.25 s after the first frame; on screen 2.69–3.01 s / 3.28–3.54 s).

## Not covered
- Real-GPU frame timing at 2560×1440, 240 Hz (needs the user's own Chrome).
- axe-core accessibility scan (next pass).
- Chat feature gaps (regenerate, edit, export, highlighting, context meter) — not built yet.

## Addendum, 2026-12-16
Browser tests are now 35: `test_web_ui.py` (13), `test_web_chat.py` (18), `test_web_voice.py` (4). Full suite on Arch: 698 OK, 4 skipped.
Accessibility and contrast evidence: `~/AGX-4.1-release/evidence/axe-*` and `contrast-*`; chat screenshots in `evidence/chat`.
