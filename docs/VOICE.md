# AGX 3.1 Real-Time Conversational Voice & Model Guide

AGX 3.1 provides a continuous, interruptible conversational voice interface backed by local neural speech models stored **outside the Git repository** under `~/.local/share/agx/models/`, coordinated by a central GPU/VRAM governor (`providers.py`) and an explicit 11-state `VoiceSessionManager` (`voice.py`).

## 1. Architecture

```text
Mic (Browser AudioContext / PipeWire)
  ├── 16 kHz mono WAV + DC-corrected adaptive RMS VAD
  ├── Live partial STT (~850 ms chunks, fast beam=1)
  └── Final utterance ─▶ POST /api/voice/stream (NDJSON)
                           ├── VoiceSessionManager (state + recovery + cancellation)
                           ├── Faster-Whisper CUDA int8_float16 (CPU int8 fallback)
                           ├── AGX Agent / Supervisor / Router (with Ask security parity)
                           └── Sentence splitter ─▶ FIFO Kokoro-82M INT8 (or Edge/Groq/espeak)
                                                      └── Ordered tts_chunk playback + Active Barge-In
```

### Continuous Loop & Interruption (Barge-In)
- **Live capture**: Web Audio API captures microphone input, removes DC offset, calibrates the ambient noise floor dynamically, renders an RMS waveform (`#lv-wave`), and sends 16 kHz mono WAV turns without requiring system `ffmpeg`.
- **Echo-safe active barge-in**: During assistant speech playback, sustained voice input above threshold (or tapping the orb / **Interrupt** button) aborts the active `AbortController`, terminates system/browser playback, increments `VOICE.ttsEpoch`, cancels active backend `run_id` work via `ws_voice_barge`, transitions the session through `INTERRUPTED -> LISTENING`, and immediately captures the next utterance.
- **Voice ↔ Text continuity**: Both live voice turns and typed messages share the same `WS.log` history, project context, and tool approval cards (`ws_answer`).

## 2. Explicit 11-State Session Lifecycle

Managed by `voice.SESSIONS` (`VoiceSessionManager`) and persisted atomically to `state/voice_session.json`:

1. `IDLE`
2. `CONNECTING`
3. `LISTENING`
4. `SPEECH_DETECTED`
5. `TRANSCRIBING`
6. `THINKING`
7. `SPEAKING`
8. `INTERRUPTED`
9. `RECOVERING`
10. `ERROR`
11. `CLOSED`

- Enforces a single active voice session at a time (starting a new session closes any prior active session cleanly).
- Persisted non-`IDLE` sessions automatically transition to `RECOVERING` after a dashboard restart and can resume via `ws_voice_session` (`op="recover"`).
- Inactive sessions expire automatically after `session_timeout_s` (default `300s`).

## 3. Deployed Speech Models & Licenses

All speech weights are stored outside Git in `~/.local/share/agx/models/` (overridable via `AGX_MODELS_DIR` or `voice_config()["model_storage_path"]`).

| Component | Default Model | Backend / Device | Disk / Footprint | License |
|---|---|---|---|---|
| Local STT | `Systran/faster-whisper-small.en` | CTranslate2 (`cuda` `int8_float16`, CPU `int8` fallback) | ~463.6 MB (`~650 MiB` est. VRAM) | MIT |
| Optional Local STT | `medium.en` / `large-v3` | CTranslate2 (download via installer) | `~1.65 GB` / `~3.4 GB` est. VRAM | MIT |
| Cloud STT Fallback | `whisper-large-v3` → `whisper-large-v3-turbo` | Groq Whisper API | Cloud (disabled in offline mode) | Provider Terms |
| Local TTS | `Kokoro-82M` (`kokoro-v1.0.int8.onnx` + `voices-v1.0.bin`) | ONNX Runtime CPU EP (`kokoro-onnx` singleton, bounded `AGX_KOKORO_THREADS` default `4`) | ~115.0 MB (`0 MiB` VRAM, ~120 MB RAM) | Apache-2.0 |
| Optional TTS Evaluated | `Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice` | Disabled by default (`AGX_QWEN3_TTS_ENABLED=0`) | ~2.38 GB checkpoint + ~3 GB PyTorch stack | Apache-2.0 |
| Cloud / Emergency TTS | `edge-tts`, Groq Orpheus, `espeak-ng` | Automatic chain respecting offline mode | Cloud / OS package | Mixed |

### Why Qwen3-TTS Is Disabled By Default
On an 8 GB VRAM RTX 3070 Ti Laptop GPU running Hyprland, Ollama LLMs, and Faster-Whisper CUDA simultaneously, `Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice` adds ~2.38 GB weights plus a ~3 GB `torch` + `torchaudio` + `transformers==4.57.3` dependency tree. Kokoro-82M INT8 keeps TTS completely off VRAM (CPU ONNX Runtime, ~88 MB model + ~27 MB voice pack) while preserving ~7.3+ GB VRAM for Whisper and local LLMs. Set `AGX_QWEN3_TTS_ENABLED=1` only if deliberately provisioning a dedicated CUDA Qwen3-TTS environment.

## 4. GPU / VRAM Resource Governance & Measured Performance

- `providers.gpu_reserve_mb()` reserves headroom (default `768 MiB`, configurable via `gpu_reserve_mb` or `AGX_GPU_RESERVE_MB`).
- Before loading Whisper onto CUDA, `_load_whisper_model()` preloads `.venv` PyPI `nvidia/cublas/lib/libcublas*.so.12` via `ctypes.CDLL(..., RTLD_GLOBAL)` (preventing `libcublas.so.12` failures on CUDA 13 hosts) and calls `providers.ensure_vram_headroom(est_vram_mb)`.
- Under tight VRAM pressure, the governor attempts to unload idle Ollama models (`unload_ollama_model()`); if headroom remains insufficient in `device="auto"`, Whisper seamlessly falls back to CPU `int8`. Explicit `device="cuda"` fails loudly when headroom is insufficient.

Measured on RTX 3070 Ti Laptop GPU (8192 MiB VRAM, 32 GB RAM, i9-12900H `performance` governor) / `AGX 3.1.1`:
- **Faster-Whisper `small.en` (`cuda`, `int8_float16`)**: model load `608–1210 ms` (`~953 ms` inner load), incremental partial STT `419.6 ms`, warm final STT `160.5–170.9 ms`, tracked VRAM `650 MiB` (`+530 MiB` actual `nvidia-smi` delta).
- **Kokoro-82M INT8 (CPU ONNX Runtime, `AGX_KOKORO_THREADS=4`)**: model load `555–819 ms`, warm short sentence `2.16–4.48 s` (warmup check `2.22 s`), medium sentence (`5.78 s` audio) `7.85–8.11 s` cold / `7.53–8.44 s` warm (vs `11.03 s` cold / `10.78 s` warm with unpinned default threads), `0 MiB` VRAM. Opening Live Voice from the web UI pre-warms both models in the background (`warmup: true`), and `seq 0` tightens clause splitting to `min(chunk_size, 75)`.
- **Local-First End-to-End Turn (`ollama/agx-coder-fast` + Whisper CUDA + Kokoro)**: cold audio turn TTFA `9950.3 ms` (`stt_ms=170.9 ms`, `llm_first_ms=2559.7 ms`, `total_ms=13356.7 ms`); warm audio turn TTFA `7909.4 ms` (`stt_ms=170.8 ms`, `llm_first_ms=253.8 ms`, `total_ms=11845.9 ms`); warm browser text turns observed `LLM 116–180 ms`, `TTFA 2.33–2.57 s` (`6.91–9.19 s` cold); barge-in API cancellation `< 1 ms` (`0.81 ms`). Explicit cloud comparison (`groq/openai/gpt-oss-120b` + Whisper CUDA + Kokoro): `stt_ms=170.8 ms`, `llm_first_ms=1656.7 ms`, `TTFA 11388.9 ms`.
- **Coexistence (`agx-coder-fast` 5219 MiB + Whisper CUDA 650 MiB)**: `5867 MiB` used / `1996 MiB` free; `ensure_vram_headroom(6500)` unloads both cleanly (`tracked_voice_mb=0`, `7405 MiB` free; the CUDA driver retains ~`458 MiB` host CUDA context until Python process exit).

## 5. Installation, Warmup, Uninstall & Rollback

```bash
# Automated install & warmup verification
./scripts/setup-voice.sh

# Or run the model utility directly with the AGX venv
.venv/bin/python scripts/install_voice_models.py --check
.venv/bin/python scripts/install_voice_models.py --download --whisper small.en --kokoro kokoro-v1.0.int8 --warmup

# Fail closed if models are missing in offline environments
.venv/bin/python scripts/install_voice_models.py --offline --download

# Uninstall all external speech weights cleanly (leaves repo intact)
.venv/bin/python scripts/install_voice_models.py --uninstall --yes
```

## 6. Configuration Schema (`state/voice_config.json`)

Configurable via Command Center → System/Providers (`#os-vc-*`), Web Live Voice controls, or CLI (`agx voice config key=value`):

| Key | Default | Description |
|---|---|---|
| `activation_mode` | `"push_to_talk"` | `push_to_talk`, `wake_word`, `continuous`, `text_fallback` |
| `stt_provider` | `"auto"` | `auto`, `faster-whisper`, `whisper.cpp`, `localai`, `wyoming`, `groq` |
| `local_stt_model` | `"small.en"` | Installed Faster-Whisper CT2 model name |
| `stt_model` | `"whisper-large-v3"` | Cloud Groq Whisper primary model |
| `stt_language` | `"en"` | ISO language code or `"auto"` |
| `tts_provider` | `"auto"` | `auto`, `kokoro`, `piper`, `wyoming`, `localai`, `edge`, `groq`, `espeak` |
| `tts_model` | `"kokoro-v1.0.int8"` | Local Kokoro ONNX variant |
| `voice` | `"en-US-AriaNeural"` | Preferred voice pack base (`af_heart` used directly for Kokoro when mapped) |
| `speech_rate` | `1.0` | Playback speed (`0.6`–`1.8`) |
| `verbosity` | `"concise"` | `concise`, `balanced`, `detailed` |
| `chunk_size` | `140` | Streaming clause threshold in characters |
| `offline_mode` | `false` | Strictly disables cloud STT/TTS/LLM endpoints across `providers`, `voice`, and `agent` |
| `cloud_fallback` | `true` | Permit cloud fallback when local providers fail and offline mode is off |
| `gpu_reserve_mb` | `768` | Unallocated VRAM reserve (MiB) |
| `session_timeout_s` | `300` | Inactivity timeout for active voice sessions |

## 7. Security Parity

Voice requests use `_voice_approve()` and `workspace._run_with_asks(..., voice_mode=True)`:
- `plan` mode is strictly read-only.
- Dangerous shell commands (`is_dangerous_command`) are unconditionally blocked and audited.
- Mutating file/code/MCP/shell/sensitive computer actions (`write_file`, `edit_file`, `make_dir`, `run_code`, `run_command` except `is_safe_command` in `auto`, `mcp`, plus `sleep`/`reboot`/`poweroff`/`launch`/`type_text`/`press_key`/`clipboard_set` checked via `security.is_sensitive_computer_action()` including argument suffixes) NEVER bypass approval prompts or get cached via `"Always allow"` (`sites`) — they require interactive `ask` confirmation (`ws_answer`) with secret redaction, or fail closed when no approver is present.
- Command Center `auto=True` (`_os_approve`) blocks gated `step:*` transitions, sensitive `computer` actions, `run_code`, `mcp`, and non-safe shell commands. `agent.read_url` wraps all specialized extractors (GitHub, Reddit, ArXiv, YouTube, Forms, Feeds) in `security.wrap_untrusted`.

## 8. Troubleshooting & Known Limitations

- **`No STT backend ready` or missing model error**: Verify models exist with `agx voice models` (`agx` automatically dispatches `voice` subcommands through `.venv/bin/python`) or run `.venv/bin/python scripts/install_voice_models.py --download --warmup`.
- **Two-interpreter layout (`.venv` vs system `python3`)**: Voice + Playwright E2E packages live in `.venv/bin/python` (used by `agx voice ...` and `agent-dashboard.service`), whereas `prompt_toolkit` / `pytest` for the interactive TUI live in system `python3` (used by `agx`). Running the full `unittest` suite across `.venv` requires running `tests/test_agxtui.py` with system `python3` unless `prompt_toolkit` is installed into `.venv`.
- **Kokoro CPU latency on long sentences**: Because Kokoro runs on CPU ONNX Runtime to keep 0 MiB VRAM overhead, first-chunk synthesis for short responses takes ~2.2–4.5 s while medium ~85-character responses take ~7.5–8.4 s. Keep `verbosity="concise"` (default) and use `/live` background warmup for best responsiveness.
- **Residual CUDA driver context**: Calling `agx voice unload` or hitting VRAM pressure cleanly evicts Whisper and Ollama weights (`tracked_voice_mb` returns to `0`), though the NVIDIA driver keeps ~`458 MiB` primary CUDA context mapped inside a process until that process exits.
- **Broken system `/usr/bin/ffmpeg` or `libcublas.so.12`**: Voice decoding and resampling operate purely in-memory via Python `wave`/`numpy` and `PyAV` (`av` in `.venv`), and `voice._preload_cuda_libs()` preloads `nvidia/cublas/lib/libcublas*.so.12` on CUDA 13 hosts when run under `.venv/bin/python`.
- **No microphone signal in browser**: Check Chromium/Firefox site permissions on `http://127.0.0.1:8765`, select the active input in `#lv-mic`, or switch to `agx voice` CLI / text chat seamlessly without losing session context.

