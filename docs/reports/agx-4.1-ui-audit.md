# AGX 4.1 — UI audit (milestone M0/M1, first pass)

Date: 2026-12-14 · Branch: `development/agx-4.1` (worktree `~/agx-4.1-sandbox`, from `b7fe871`) · Uncommitted.

Scope of this pass: the web app (`web/index.html`, `web/app.js`, `web/app.css`), driven in headless
Chrome (google-chrome-stable via Playwright 1.65.3) against an isolated dashboard (own port, temp
HOME and state, `AGX_OFFLINE=1`). Production (`~/agent-team`, AGX 3.1.1 on :8765) was not touched.
Production's web code is the same as this branch's base for everything below (`git diff main..b7fe871
-- web/` is one line), so every defect listed here is also present in the running 3.1.1.

Method: 11 views × 3 viewports (1440×900, 1280×720, 390×844) with screenshots, console and network
capture; targeted probes for the clock (`clock_probe.py`), the opening (`boot_probe.py`: screencast +
rAF timing; `trace_probe.py`: Chrome trace; `net_probe.py`: request timing); then interaction
checks. Harness false positives were excluded (see §3).

## 1. Defects fixed in this pass

Each has a regression test in `tests/test_web_ui.py` that fails on `b7fe871` and passes now (§2).

### D1 — Home deck clock runs up to a second behind the system clock
- **Page:** Home (`#/`), big clock `#hclock` / seconds `#hsec`.
- **Steps:** open the home page; compare the seconds with the desktop bar's clock.
- **Expected:** the seconds change when the system clock's do.
- **Actual:** they changed 104–111 ms, 572–582 ms or 986–995 ms after the real second, depending on
  when the page loaded (measured over 6 s per run, three locales). The displayed value was never
  wrong, only late. Up to a whole second behind the bar's clock.
- **Root cause:** `setInterval(deckClock, 1000)` ticks every 1000 ms *from when the script ran*, not
  on the second; intervals also drift under load.
- **Fix:** a self-re-arming `setTimeout` aimed at the next second boundary (+8 ms):
  `msToNext(1000)`; re-synced at once when the tab becomes visible again.
- **After:** changes land 16–26 ms after the real second (real-time probe, 3 locales).
- **Test:** `test_clock_ticks_on_the_second_and_reads_00_after_midnight` (Playwright fake clock,
  time frozen at x.500 s and stepped 50 ms at a time: every flip must land < 60 ms after the second).

### D2 — Bar clock flips up to 10 s after the minute
- **Page:** every page, rail clock `#clock`.
- **Root cause:** `setInterval(clockTick, 10000)`.
- **Fix:** re-armed `setTimeout` to the next minute boundary; catch-up on `visibilitychange`.
- **Test:** same test: across a simulated midnight the bar reads `00:00` within 50 ms.

### D3 — 24-hour format not pinned to h23
- **Root cause:** `hour12: false` can render `24:05` after midnight in some locale/ICU combinations.
  (Not reproduced in this Chrome: en-US, en-IN and en-GB all gave `00:05`.)
- **Fix:** one shared `HM = {hour, minute, hourCycle: 'h23'}`; opening HUD clock also uses `h23`.
- **Test:** asserts `00:05` and that no `24:` ever shows across midnight.

### D4 — The opening is eaten by a slow first paint
- **Page:** the opening (first load in a session, or `?intro`).
- **Steps:** load `/?intro` on a machine where the first frame is slow (cold GPU process, big screen,
  software GL).
- **Expected:** the whole sequence plays: dust → pixels fly in → letters lock with a flash →
  greeting and readout → shatter and warp into the app.
- **Actual (headless, SwiftShader):** first screencast frame after 0 s came at 5.66 s; `fx` class at
  5410 ms, lock 6490 ms, leave 7708 ms; one 5094 ms frame gap; the CSS parts (ring, letters, readout)
  had already run their delays on their own clock while nothing was on screen, so they were out of
  step with the canvas particles.
- **Root cause:** `BOOT.t0 = Date.now()` at script evaluation, and CSS animations start at style
  resolution; the canvases start on their first rAF. Three clocks. The 4.8 s hard cap was also counted
  from script evaluation.
- **Fix:** everything starts in `bootGo()` on the second animation frame (the first one really on
  screen): `BOOT.t0`, the HUD, `fxStart`, `floorStart`, the greeting and the 4.8 s cap. CSS animations
  inside `#boot` are held with `animation-play-state: paused` until `.go`. `bootDone` cannot leave
  before `.go`. A 9 s absolute backstop remains for a page that never gets a frame.
- **How often it happens — measured honestly:** the 5.4 s stall above was the *first* page load after
  the dashboard started (cold renderer, fonts, wallpaper). Warm loads of the old code did not
  reproduce it (3 runs: `fx` 307–347 ms, lock ~1.39 s, leave 2.66–2.77 s), and neither did 4× or 8×
  CPU throttling (old and new within noise of each other: lock 1.4–1.6 s / 2.1–2.3 s after the first
  frame). So in this harness the defect is a cold-start defect — which is the case at login, when
  AGX's window is first opened. The user's real-GPU behaviour at 2560×1440/240 Hz was not measured
  (headless here is always SwiftShader); D6 and D7 target that load.
- **After (same headless setup, 3 warm runs):** `go` 297–341 ms, lock 1.34–1.44 s, leave 2.85–2.90 s
  (always ≥ 2.5 s after the first frame; the old code left 2.66–2.77 s after script start, i.e. its
  minimum was partly spent before anything was on screen). Median frame 17–33 ms (old: 50 ms in all
  3 warm runs), p95 108–133 ms (old 117–133), worst 183–367 ms (old 317–367). The cold run after the
  fix: `go` 721 ms, lock 1785 ms, leave 3327 ms, worst frame 488 ms (old cold run: 5094 ms). Contact
  sheets in §2.
- **Tests:** `test_opening_starts_on_its_first_frame_and_hands_over`,
  `test_opening_holds_its_css_until_the_first_frame`, `test_reload_plays_the_short_opening`.

### D5 — The CSS fail-safe hid the opening 7 s after load even when it was running
- **Root cause:** `.boot:not(.leave){animation: bootsafe 0s 7s forwards}` is meant for "app.js never
  ran", but it also fired mid-opening when the first frame came late (D4).
- **Fix:** `bootGo()` sets `animation: none` on `#boot`; the fail-safe stays for the no-JS case.

### D6 — The glass app was painted under the opaque opening
- **Root cause:** `.app` with `backdrop-filter: blur(26px)` panels and live gauges rendered every
  frame underneath a full-screen opaque overlay. The trace showed rendering "Commit" (1.55–1.83 s)
  dominating; script was ~190 ms.
- **Fix:** `.boot:not(.leave):not(.out) ~ .app {visibility: hidden}` until the opening starts to
  leave (with its own 7 s fail-safe for the no-JS case, switched off once `.go` is set).
- **Test:** the opening test asserts `.app` is `hidden` at `.go` and `visible` after.

### D7 — Opening canvases at full device resolution, every frame
- **Detail:** three full-screen canvases (`#bootpx`, `#bootfx`, the floor). On a 2560×1440 panel at
  166 % (1536×864 CSS px, DPR 1.667) each was 2560×1440 = 3.69 MP, drawn every frame at 240 Hz with
  `'lighter'` compositing.
- **Fix:** `fxDpr()` caps each canvas at ~2.1 MP (never below 1 device px per CSS px): 1932×1087 on
  that panel (−43 % pixels). On displays faster than ~180 Hz the canvases draw every other frame
  (120/s); 60–165 Hz displays draw every frame. Motion is time-based (`dt`), so nothing slows.
  Computed reduction on that panel: ~3.5× less canvas fill per second. **Not measured on the real
  GPU** — only headless SwiftShader was available to the test harness.
- **Test:** `test_effect_canvases_stay_under_the_pixel_cap` (four screen/scale combinations).

### D8 — Fallback exit left the particle loop running
- **Root cause:** `bootLeave()`'s fallback path (no 2D context, or reduced motion) removed `#boot`
  but never set `FX.on = false`, so `fxFrame` kept scheduling itself if it had started.
- **Fix:** `FX.on = false` on that path too.
- **Test:** `test_reduced_motion_opening_leaves_without_a_running_loop` (guard; FX never starts
  under reduced motion, so this one also passes on the old code).

### D9 — Folded on a wide screen, there was no way back except Ctrl+B
- **Page:** any, window ≥ 961 px, bar look.
- **Steps:** click the panel's fold button.
- **Expected:** a visible control to unfold.
- **Actual:** the panel hides (with its fold button) and `.menu` buttons are `display:none` at that
  width: only the keyboard shortcut remained. The fold button also kept the label "Fold the panel"
  in the accessibility tree.
- **Fix:** a rail button (panel icon, above search) shown only when folded on wide screens;
  `setSide()` keeps `#foldbtn`'s `aria-label`, `aria-expanded` and tooltip in step, including when the
  folded state is restored at startup.
- **Test:** `test_fold_button_says_what_it_will_do` (fold, reload, unfold from the rail).

### D10 — Command Center header: title cut on desktop, hidden on phones
- **Page:** `#/os`.
- **Actual:** 1440 px: "Command Cen…" (the long subtitle took the room). 390 px: the title was drawn
  under the "STREAM LIVE" and VRAM chips; the VRAM chip wrapped to 3 lines; the tab row was cut with
  no sign it scrolls.
- **Fix:** title `flex: none`; chips shrink with an ellipsis (full text in `title`); on phones the
  Refresh button is icon-only (keeps its `aria-label`), the stream chip hides while all is well and
  shows on RECONNECTING/DISCONNECTED (the VRAM chip gives way then), and the tab row fades at its
  right edge.
- **Test:** `test_command_center_title_is_whole_on_desktop_and_phone` (3 widths: not truncated,
  nothing in the bar drawn over it, chip not wrapped).

### D11 — Sidebar search only matched chat titles
- **Actual:** "Search chats" filtered on title text only, and the empty message said so.
- **Fix:** new `chat_search` action (`workspace.chat_search` → existing `agent.search_chats`, all
  words must match, best first). The title filter still answers instantly; full-text hits merge in
  after 220 ms; stale responses are dropped; chats older than the loaded list still appear; Escape
  clears.
- **Tests:** `ChatSearch` (3 unit tests, no browser) and `test_sidebar_search_finds_words_inside_chats`.

## 2. Verification

- `tests/test_web_ui.py`: 12 tests, all pass on the working tree; on `b7fe871` 11 of 12 fail
  (4 failures, 7 errors). The one that passes on both is the D8 guard.
- Full suite: see `agx-4.1-ui-test-results.md`.
- Screenshots after the fix: Command Center at 1440 and 390 px, folded rail at 1440 px; opening
  contact sheets (9 frames from dust to readout, 4 frames of the exit).

## 3. Excluded harness false positives

- Palette and shortcut dialog "invisible": `offsetParent` is null for fixed-position dialogs.
- Mobile "overlaps": elements scrolled out of `#chatscroll`; reachable by scrolling.
- Message counts with `[data-i]`: user messages are `div.youwrap` without it.
- A first "search finds body text" pass matched the empty-state message, not a chat row.

## 4. Open (not fixed in this pass)

| # | Page | Issue | Plan |
|---|------|-------|------|
| O1 | Chat | No regenerate, edit-and-resubmit, export, code highlighting or context-usage meter (Copy and Retry exist) | M3 chat milestone |
| O2 | Home (390 px) | Memory gauge subtitle truncates ("10.1 GB / 33.3 …") | minor; shorten format on narrow screens |
| O3 | All | axe-core run not done yet in this pass | next pass, with the bug inventory |
| O4 | Voice dock | `createScriptProcessor` (deprecated) for barge-in | voice milestone (AudioWorklet) |
| O5 | Opening | Real-GPU timing not measured (harness is software GL only) | needs a run in the user's Chrome |

## Addendum, 2026-12-15/16
Since this pass: the opening was redesigned (direction A + pixel iris); design tokens were applied; the Command Center, Crew and empty states were polished;
the deck clock now stays on one line when the greeting's subtitle is long (it wrapped as "15:2 / 7" in Image mode; regression test added);
a phone regression (chat title under the header buttons, caused by my earlier `flex:none`) was fixed; axe is clean on 22 screen/size combinations and
contrast failures fell from 185 to 8 (grey text tokens lifted, glass scrim darkened to 76%). Details: final report §2, §7.
