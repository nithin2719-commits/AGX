# OpenDive comparison (2026-12-16)

Three separate projects with the same name and the same inspiration. All three repositories were created on 2026-12-15. Read, not run.

| | BOT-HARI-01 | zicojiao | sourabhsinha396 |
|---|---|---|---|
| Stack | TypeScript, Electron | Swift | Rust, Tauri |
| License | MIT | MIT | GPL-3.0-only |
| Platforms | GNOME Wayland validated; macOS/Windows experimental | macOS 14+ only | Windows, macOS |
| Screen understanding | changed frames to the model; OCR and AT-SPI helpers | screenshot after each batch, once the screen settles | screenshot plus the control under the target |
| Voice | Gemini Live, OpenAI Realtime, local Whisper | Gemini Live | local Whisper or provider |
| Local models | yes (Ollama address supported) | no | yes (Ollama, local Whisper) |
| Companion and captions | beacon cursor, control bar | companion, status pill, captions | pointer overlay, panel |
| Stop | button, shortcut, signal, tray | Esc twice, shortcut, button; moving the mouse interrupts | Esc; waits while the mouse moves |
| Confirmation | word patterns on labels and typed commands; optional model check | app labels and shortcuts, plus model-requested review; **expiry denies** | weighs the control each step would act on; a spoken yes is not accepted |
| Permissions | GNOME portal dialog | macOS Accessibility, Screen Recording, Microphone | OS permissions |

## Stated or observed limits
- BOT-HARI-01: its own `SECURITY.md` says the rules are heuristics, there is no sandbox and no screen redaction. The gate has a config and CLI switch to turn confirmations off (`--no-confirm`, "tests only"). Renderers set `sandbox: false`, and `npm start` passes `--no-sandbox`.
- zicojiao: relies on an undocumented macOS event field; its risk list says it is "not a universal classifier".
- sourabhsinha396: its README says the check reads English names and misses unnamed buttons.

## Fit with AGX
- **Voice:** each owns the microphone itself. Using any would create a second owner and a second speech pipeline. Rejected. `VoiceSessionManager` stays the only owner.
- **This machine:** the Hyprland portal here lists ScreenCast, Screenshot, GlobalShortcuts and InputCapture, **no RemoteDesktop**, which BOT-HARI-01 needs for input. So none of the three runs here as-is.
- **Conclusion:** REIMPLEMENT a small desktop step loop behind AGX's `computer` tool and policy.

## Ideas to take (own code)
| Idea | Seen in |
|---|---|
| Judge risk by what the action would touch, not by what the model says it is | sourabhsinha396 |
| A yes covers exactly one step; expiry means no | sourabhsinha396, zicojiao |
| Bind a confirmation to the window it was shown for; re-check before acting | zicojiao |
| Refuse to click if the target area changed since the frame the model saw | BOT-HARI-01 |
| Stop repeating an action that changes nothing | BOT-HARI-01 |
| The agent cannot click its own Approve or Stop controls | BOT-HARI-01 |
| Release held keys and buttons on stop; user's mouse movement pauses the agent | zicojiao, sourabhsinha396 |
| Dry-run mode that only shows where it would act | sourabhsinha396 |
| Status line and caption for what it is doing now | zicojiao |
