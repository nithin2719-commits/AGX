# AGX 4.0 — Cross-Platform Voice & Desktop Experience Design

**Reference Inputs:** `OpenUltron` (`ultron_desktop.py`, `desktop_control.py`, `pc_control.py`, `speech/voice_io.py`, `neuralSphere.ts`, `UltronPage.tsx`), `livekit/agents` (`turn.py`), `javis-os` (`winproc.py`), `Jarvis-Desktop-Voice-Assistant` (`VOICE_MAP`)  
**Core Invariant:** **ONE `VoiceSessionManager` (`voice.py`) + ONE permission system (`security.py`) + ONE HUD state store (`hud.py`)**. No duplicate microphone owners, brain loops, or separate voice databases.

---

## 1. Cross-Platform Audio I/O & CUDA Execution

1. **Unified Audio Adapter (`agx_env/platforms/audio.py`)**:
   - **Linux (Arch / Debian / Ubuntu)**: Prefers `pw-record` (PipeWire) -> `arecord` (ALSA) -> `parecord` (PulseAudio) -> `ffmpeg -f pulse`; playback prefers `mpv` -> `ffplay` -> `paplay` -> `aplay` -> `sounddevice` (when `.venv` provides it).
   - **Windows 10 / 11 (Zero WSL required)**: Uses `sounddevice` + `soundfile` (16kHz mono int16, MME host-API filter skipping virtual loopback mics) or `ffmpeg -f dshow` fallback for capture, and `sounddevice` -> `winsound` (stdlib WAV!) -> `powershell SoundPlayer` -> `ffplay.exe` for playback. Uses `tempfile.NamedTemporaryFile(delete=False)` closed before CTranslate2/Whisper reads it (avoids Windows `EACCES` lock errors observed in OpenUltron).
   - **Offline TTS Windows Fallback**: Keeps AGX INT8 ONNX `kokoro` (`0 MiB` VRAM, primary CPU TTS) + `piper`, adding native Windows `SAPI.SpVoice` (`comtypes` or headless PowerShell `System.Speech.Synthesis.SpeechSynthesizer` fallback) when Kokoro weights aren't downloaded.
2. **Cross-Platform CUDA Preload (`agx_env/platforms/gpu.py`)**:
   - Linux: scans `.venv/lib/python*/site-packages` and `dist-packages` (`nvidia/*/lib/*.so*`, `RTLD_GLOBAL`).
   - Windows: scans `.venv/Lib/site-packages` (`nvidia/*/bin/*.dll` e.g. `cublas64_12.dll`, `nvrtc64_120_0.dll`) and registers directories cleanly via `os.add_dll_directory()` + `PATH`, falling back safely to CPU `int8` if CUDA runtime/VRAM is unavailable (including mid-transcription CUDA OOM fallback).

---

## 2. Conversational Voice Pipeline Reliability Upgrades

- **Endpointing & Smart Barge-In *(from `livekit/agents`)***:
  - Configurable `endpointing_mode` (`"fixed"` / `"dynamic"`) extending silence wait slightly on trailing filler hesitations vs crisp utterances.
  - Minimum interruption guard (`min_interrupt_ms`, `min_interrupt_words`) plus **word-overlap speakerphone echo filter** (`is_echo_overlap`, adapted cleanly from OpenUltron `isEcho`/`stripEcho`) so speaker playback leakage or brief noise does not spuriously cancel `VoiceSessionManager`.
- **Single-Owner Wake-Word & Pre-LLM Fast-Path**:
  - Uses existing `voice.OpenWakeWordDetector` + Silero VAD under `VoiceSessionManager` mutex (never spins up a second Whisper instance or second mic stream).
  - Instant deterministic commands (time, date, volume, media play/pause, mute, screen read, barge-in stop) resolve locally in <100ms via `security.check_tool_policy()` parity without unnecessary LLM roundtrips.
- **Language-Aware Voice Mapping *(from `Jarvis-Desktop-Voice-Assistant`)***: Maps detected/configured STT language (`en`, `fr`, `es`, `de`, `vi`, etc.) to appropriate Kokoro/Edge/local TTS voice presets cleanly.
- **Permission Parity Guarantee**: Voice never elevates privileges or bypasses confirmation gates; sensitive file/shell/browser/computer operations follow identical `ask`/`auto`/`plan` Ask-card approval as text mode.

---

## 3. Native Desktop Companion (Windows Tray/Orb + Linux HUD)

Upgrades `scripts/agx_hud_win.py` / `agx_env/interfaces/desktop_hud.py`:
- **Single-Instance & HiDPI**: On Windows, `CreateMutexW("Local\\AGXDesktop")` prevents duplicate tray/orb instances; `SetProcessDpiAwareness(2)` + virtual screen bounds keep the orb positioned cleanly across multi-monitor setups; `winproc.CREATE_NO_WINDOW` suppresses flashing console windows.
- **Animated Orb + Tray Lifecycle**:
  - Uses transparent frameless `tkinter` window rendering a crisp animated orbital neural sphere (pure Python geometry, driven by live `hud.snapshot()` / SSE `voice.state`: `idle`, `listening`, `thinking`, `speaking`, `interrupted`, `error`), with drag-to-reposition, real-time caption preview, mic mute/barge-in controls, and clean dashboard launcher (`Open Deck` in Edge/Chrome app mode or default browser).
  - Optional `pystray` Windows/Linux system tray icon (`listening`, `private_mode`, `open_dashboard`, `autostart`, `quit`) gracefully degrades to clean tkinter window controls if `pystray` is absent.
- **Web HUD (`web/app.js`)**: Adds optional lightweight 2D Canvas orbital neural sphere visualizer and `isEcho` echo subtraction directly into `#livevoice` while staying 100% vanilla JS/zero-build.

---

## 4. Windows Desktop UI Automation Adapter (`agx_env/platforms/windows/desktop.py`)

Reimplements OpenUltron's verified Windows UIA & desktop helper patterns behind AGX's central `computer` tool & `security.check_tool_policy()`:
- Fast HWND lookup via `user32.EnumWindows` + PID/title matching (15s TTL UIA control cache avoiding multi-second full desktop tree stalls).
- Focus acquisition (`AttachThreadInput` + `SetForegroundWindow`), `SendInput` `KEYEVENTF_UNICODE` text entry, mouse click at resolved element coordinates.
- **Mandatory Safety Rules**: Strict password/credential field refusal (`IsPassword` / field regex matches), risk confirmation tags (`send`, `delete`, `submit`, `poweroff`, `pay`), and sensitive-action gating through `security.is_sensitive_computer_action()` (never bypasses approval, even via voice).
- **PC Controls**: Protected-PID process kill exclusion, Start Menu `.lnk` app launching, `GetLastInputInfo` idle-aware foreground usage sampler (exe names only, zero keystroke/window-title logging), `PIL.ImageGrab` / `.NET` fallback screenshots, Windows `clip.exe` / PowerShell clipboard, and PowerShell toast notifications.
