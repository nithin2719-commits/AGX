# AGX 4.0 — OpenUltron Technical Integration Audit

**Reference Repository:** `https://github.com/codeWithNitish01/OpenUltron` (inspected commit `9a59068` at `/home/nithin/agx-4.0-refs/OpenUltron`)  
**Target Environment:** `/home/nithin/agx-4.0-sandbox` (`development/agx-4.0`)  
**Audit Date:** 2026-12-10

---

## 1. License, Provenance & Compliance Analysis

- **License:** Root `LICENSE` is **Apache License 2.0** (`Copyright 2025 The OpenJarvis Authors`). Note internal discrepancy: `frontend/src-tauri/Cargo.toml:6` states `license = "MIT"` for `openjarvis-desktop` v1.0.1.
- **Upstream Attribution (`NOTICE` lines 1–19):**
  - OpenUltron (`Copyright 2026 Nitish`, `https://github.com/codeWithNitish01`) is explicitly a derivative work of **OpenJarvis** (`https://github.com/open-jarvis/OpenJarvis`, Hazy Research & Scaling Intelligence Lab, Stanford University, `arXiv:2605.17172`).
  - `CHANGELOG.md` confirms OpenJarvis upstream infrastructure (`engine`, `agents`, `tools/storage`, `workflow`, `security`, `rust`, `frontend`, `cli`) extended with OpenUltron's Windows desktop companion, voice orb HUD, OmniRoute adapter, desktop/PC automation, and privacy/telemetry removal (`PostHog` disabled via `is_analytics_enabled()`, Supabase disabled).
- **MIT Compatibility Strategy for AGX:**
  - Directly copying Apache-2.0 source requires preserving Apache-2.0 license text, `NOTICE` attributions, and modification notices per Apache-2.0 §4.
  - Because OpenUltron's reusable engineering ideas (Win32 `ctypes` / UIA patterns, `sounddevice` / `SAPI` adapters, Canvas 2D filament math, AXTree extraction, IPv4 disguised-literal SSRF checks) are small and cleanly decoupled from Apache-2.0 multi-file subsystems, AGX 4.0 will **clean-room REIMPLEMENT** selected patterns natively under AGX's MIT core while explicitly documenting OpenUltron and OpenJarvis attribution in engineering reports.

---

## 2. Dependency & Architecture Reality Check

- `OpenUltron` declares **`requires-python = ">=3.11,<3.14"`** (`numpy` wheel limits) and pulls **22 mandatory core packages** (`aiohttp`, `datasets`, `lxml`, `openai`, `nvidia-ml-py`, `posthog` despite disabled analytics, `python-telegram-bot`, `fastapi`/`uvicorn` desktop extra, plus `pystray`, `pillow`, `edge-tts`, `uiautomation` on Windows).
- Its optional `rust/` workspace builds `openjarvis_rust` via Rust 1.89 + `maturin` + MSVC on Windows, while Python fallbacks already handle security scanning in pure Python.
- Notably, `pyproject.toml:182` lists `openwakeword>=0.6` and `ultron_desktop.py:8` mentions it, yet `openwakeword` is **never imported anywhere** in OpenUltron (wake detection relies on a second Whisper `tiny.en` model + regex). By contrast, AGX `voice.py` already integrates a real `OpenWakeWordDetector` and Silero VAD alongside INT8 ONNX Kokoro (`0 MiB` VRAM).

---

## 3. Component-by-Component Classification Against AGX 4.0

Zero competing managers: every accepted pattern wires strictly through AGX's singletons — `VoiceSessionManager` (`voice.py`), `security.py` / centralized policy, `providers.py`, `supervisor.py`, and `memory_os.py` / `knowledge.py`.

| Capability | OpenUltron Source | Decision | Target in AGX 4.0 & Technical Rationale |
|---|---|---|---|
| **Windows Native Lifecycle, DPI, Single-Instance, Tray & Floating Neural Orb** (`CreateMutexW`, `SetProcessDpiAwareness(2)`, virtual-desktop bounds, hidden subprocesses `CREATE_NO_WINDOW`, `pystray`, `tkinter -transparentcolor` 48-frame orb mesh) | `src/ultron/ultron_desktop.py`, `Start Ultron.cmd` | **REIMPLEMENT** | Upgrade `scripts/agx_hud_win.py` / `interfaces/hud_desktop.py` (with Windows tray + orb + DPI clamp + fallback without external dependencies) reading solely from AGX `VoiceSessionManager` / `hud.snapshot()` / SSE. |
| **Windows Process / Lock / Memory / Screen Primitives** (`OpenProcess`/`WaitForSingleObject`, `taskkill /T`, `GlobalMemoryStatusEx`, `msvcrt.locking` retry loop, `.NET`/PIL `ImageGrab` capture) | `core/utils.py`, `core/config.py`, `memory/store.py`, `cli/_screen.py` | **REIMPLEMENT** | Build into `platforms/windows/` (`process.py`, `system.py`, `locks.py`), directly closing AGX's Windows blockers (`fcntl`, `pwd`, `os.uname`, `os.killpg`, `os.statvfs`). |
| **Windows UI Automation & Raw Input** (`EnumWindows`+`psutil` fast HWND lookup, `uiautomation.WalkControl` 15s cache, `AttachThreadInput`, `SendInput` Unicode, password-field refusal) | `src/ultron/server/desktop_control.py` | **REIMPLEMENT** | Implement in `platforms/windows/desktop.py` behind AGX `agent.computer()` & `security.check_tool_policy`. Reject OpenUltron's separate `_DRAFTS` state. |
| **Windows PC/App/Media/Power/Startup Controls** (`.lnk` Start Menu launcher, protected-PID guard, `WmiMonitorBrightnessMethods`, PowerShell clipboard, `LockWorkStation`, idle `GetLastInputInfo` app tracker) | `server/pc_control.py`, `assistant_tools.py`, `app_tracker.py` | **REIMPLEMENT** | Implement behind `platforms/windows/` (`desktop.py`, `system.py`) routed through AGX `workspace` & `security` approval gates. |
| **Windows Audio I/O & TTS/STT Fixes** (`sounddevice` 16kHz stream, MME virtual-mic exclusion, `SAPI.SpVoice` offline fallback, Whisper `NamedTemporaryFile(delete=False)` Windows EACCES fix) | `speech/voice_io.py`, `speech/faster_whisper.py`, `ultron_desktop.py` | **REIMPLEMENT** | Wire into `platforms/audio/` & `voice.py` so AGX works out of the box on Windows 10/11 without Linux `pw-record`/`mpv` binaries. Preserve AGX `VoiceSessionManager` & `StreamingSpeaker`. |
| **Web Neural Sphere Canvas + Speakerphone Echo Subtraction (`isEcho`/`stripEcho`)** | `frontend/src/lib/neuralSphere.ts`, `UltronPage.tsx` | **ADAPT / REIMPLEMENT** | Add Canvas 2D filament orb option + word-overlap echo subtraction cleanly to vanilla JS `web/app.js` / `#livevoice` without React/Vite. |
| **Pre-LLM Instant Command Fast-Path & Utterance Intent Check (`_asked`)** | `src/ultron/server/ultron_brain.py` | **REIMPLEMENT** | Integrate lightweight instant desktop/time/media shortcut dispatch + intent confirmation inside AGX `voice.stream_fast()`. |
| **Security Hardening** (`_disguised_ipv4`, NAT64/6to4 `_embedded_ipv4`, Luhn + OTP + active env-var redaction, `safe_eval_expr` AST evaluator, bug-bounty domain leash) | `security/ssrf.py`, `ultron_safety.py`, `templates/loader.py`, `bugbounty.py` | **REIMPLEMENT** | Fold directly into AGX `core/net.py`, `security.py`, `workflows.py`, and `workspaces_os.py`. Reject OpenUltron's duplicate `ultron_safety.db` & `GuardrailsEngine`. |
| **Browser AXTree Snapshot & Iframe Click Ladder + Edge Support** | `tools/browser_axtree.py`, `tools/browser.py`, `server/browser_control.py` | **REIMPLEMENT** | Add `page.accessibility.snapshot()` (`axtree` mode), iframe click resolution, and Windows Edge sandboxed launch to AGX `browser.py`. |
| **RAG Chunking, Dedupe, RRF & Untrusted Memory Quarantine** (`chunk_markdown`, 5-gram dedupe, `reciprocal_rank_fusion`, `TRUST_UNTRUSTED`) | `tools/storage/{dense,hybrid,context}.py`, `memory/service.py` | **REIMPLEMENT** | Enhance AGX `knowledge.py` & `memory_os.py` cleanly. Reject Rust `openjarvis_rust` storage, `FAISS`, `ColBERT`, and `LocalFactStore`. |
| **Optional Voice FX DSP (`butter`/`lfilter`) & Complexity Token Budget (`score_complexity`)** | `ultron_voice.py`, `learning/routing/complexity.py` | **ADAPT / REIMPLEMENT** | Optional pure-Python complexity budget in `providers.py`; optional voice DSP filter if `scipy` is installed. |
| **Wake-Word (`openwakeword`), Silero VAD, INT8 Kokoro, Faster-Whisper CUDA** | `voice.py` vs OpenUltron | **ALREADY IMPLEMENTED** | AGX's single-Whisper + `OpenWakeWordDetector` + Silero VAD + ONNX Kokoro architecture is already leaner and better structured. |
| **Multi-Provider Router (`OmniRoute`, `litellm`, `EngineRegistry`)** | `ultron_brain.py`, `engine/*` | **ALREADY IMPLEMENTED / REJECT** | Reject Node `omniroute` & `litellm`; retain AGX's native 14-provider router, EMA latency tracker, VRAM governor, and `CircuitBreaker`. |
| **Tauri v2 (`frontend/src-tauri/`), React/Vite SPA (`frontend/`), Rust Crates (`rust/`), WorkflowEngine, PostHog/Datasets** | `frontend/`, `desktop/`, `rust/`, `workflow/` | **REJECT** | Conflicts with AGX's stdlib-first HTTP + zero-build `web/` SPA, introduces Rust 1.89/MSVC/Node toolchain overhead, and duplicates existing AGX DAG/supervisor layers. |

---

## 4. Security & Reliability Notes on OpenUltron

- Do **not** rely solely on `OpenUltron/SECURITY-ASSESSMENT.md` without verification:
  - OpenUltron splits security rules between `src/ultron/security/` and `src/ultron/server/ultron_safety.py`, maintains an unchecked Windows `Start Ultron.cmd` -> `omiroute` process assumption, and relies on an unverified `requirements`/lock graph (`datasets`, `posthog` still listed in `pyproject.toml`).
  - AGX's single centralized `security.check_tool_policy()` + unified `ASKS` / `VoiceSessionManager` must remain the sole authority across desktop UIA, voice, browser, MCP, and shell execution.

---

## 5. Planned Verification Criteria (Milestone 7–9 -> `agx-openultron-integration-results.md`)

Integration will be verified inside `/home/nithin/agx-4.0-sandbox` across:
1. Shared microphone & `VoiceSessionManager` single-owner coordination (zero duplicate Whisper reloads).
2. Voice HUD (`scripts/agx_hud_win.py` / desktop orb & web `#livevoice` neural sphere) synchronized via `hud.snapshot()` & SSE.
3. Windows desktop adapter unit tests (mocked Win32/UIA + Windows CI job verification for launcher, locks, `powershell`, `sounddevice`/MME, `SAPI`, CUDA DLL path handling).
4. Arch/Debian/Ubuntu container verification ensuring zero Win32-only imports leak into Linux paths.
5. Security boundaries (UIA password refusal, SSRF obfuscated IPv4 tests, Luhn/OTP redaction, AXTree untrusted content wrapping).
