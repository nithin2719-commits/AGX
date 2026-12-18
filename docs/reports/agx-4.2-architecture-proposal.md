# Architecture integration proposal (2026-12-16)

Everything plugs into what exists: supervisor, router, GPU governor, `VoiceSessionManager`, `security.py`, dashboard, HUD. No external runtime.

## What AGX already has
Screenshot (`grim`), window list and focus (`hyprctl`), typing and keys (`wtype`), clipboard, app launch, Windows UIA helpers, vision tier in the router, HUD state, audit log, approvals in web, terminal and voice.
**Missing for a desktop agent:** the model does not receive the desktop screenshot (the tool returns only a file path), there is no click action on Linux, and no look-act-check loop.

## F1. Truthful desktop approvals
- **Problem:** you approve actions you cannot see (security A1).
- **Experience:** "Type this into Firefox, *Inbox*?" with the text shown.
- **Changes:** `agent.computer` builds a display payload; `workspace.py`, `agx.py`, `rc.py`/`tgbot.py` render it. No API shape change beyond the `said` field.
- **Permissions:** unchanged rules; more information. **Dependencies/license:** none.
- **Tests:** payload per action and per surface; window changed → refused. **Platforms:** Linux now; Windows code path untested.
- **Rollback:** revert one commit.

## F2. Notifications and modal focus
See the UI proposal. Frontend only; no dependencies. Rollback: revert.

## F3. Paired devices
- **Problem:** no per-device control of remote access.
- **Experience and permissions:** device proposal.
- **Backend:** new `devices.py` (store, pairing, hashes); `_gate` accepts a device credential and checks its permission per route; actions `devices_list`, `device_pair_start`, `device_pair_confirm`, `device_revoke`.
- **Frontend:** one Devices section under Remote.
- **Dependencies/license:** none. **Tests:** pairing expiry and replay, permission matrix for every route, revoke drops open streams, audit entries.
- **Platforms:** follows Tailscale; Windows unverified. **Rollback:** feature flag; existing token sign-in is untouched.

## F4. Supervised desktop loop
- **Problem:** AGX cannot carry out a task in a desktop app.
- **Experience:** give a task, watch a step list, Stop at any time, confirm risky steps.
- **Architecture:** new `desktop.py` adapter, run as supervisor steps so pause, resume and cancel already work.
  `capture (grim) → vision model → one proposed action → policy by target → approval if needed → re-check window and area → act → capture → verify`
- **Model:** router's vision tier, local first; GPU governor arbitrates with Whisper and the LLM. Whether a model that fits in 8 GB can locate controls reliably is **unknown and must be measured first**.
- **Targeting:** AT-SPI names where an app exposes them (the Python binding loads here); otherwise coordinates from the model.
- **Input:** `wtype` for keys; click needs `wlrctl` (not installed) or `ydotool` (installed, needs its daemon and uinput access). Prefer `wlrctl`.
- **API/UI:** `desktop_start`, `desktop_step` events, `desktop_stop`; step panel; HUD caption. Voice uses the existing session: "stop" halts, a spoken yes never approves a risky step.
- **Permissions:** off by default; asked per task; always ask for send, delete, install, pay, sign-in, run and close, and for any unnamed target; never in routines, crews, bots or remote sessions.
- **Tests:** fake model and fake desktop; a nested headless Hyprland for real input; injection fixtures.
- **Platforms:** Hyprland first; GNOME/KDE not claimed; Windows UIA later and unverified.
- **Rollback:** separate module behind a setting; delete the module and the tool entry.

## F5. Companion status and captions
Reuse `hud.py` and `desktop_hud.py` to show state, current step, caption and a Stop button. No second voice path.
