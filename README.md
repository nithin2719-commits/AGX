<div align="center">

<img src="docs/assets/v3/hero-banner.png" alt="AGX 4.0 — Cross-Platform Local-First AI Operating Environment" width="100%">

<br><br>

[![ci](https://img.shields.io/github/actions/workflow/status/nithin2719-commits/AGX/ci.yml?style=flat-square&label=ci&labelColor=0c0c0d&color=4f8cff)](.github/workflows/ci.yml)
[![version](https://img.shields.io/badge/release-v4.0.0-0c0c0d?style=flat-square&labelColor=0c0c0d&color=4f8cff)](CHANGELOG.md)
[![platforms](https://img.shields.io/badge/platforms-Arch%20%7C%20Debian%20%7C%20Ubuntu%20%7C%20Win10%2F11-0c0c0d?style=flat-square&labelColor=0c0c0d&color=1c1e26)](docs/platforms/INSTALLATION.md)
[![python](https://img.shields.io/badge/python-3.10%2B-0c0c0d?style=flat-square&logo=python&logoColor=white&labelColor=0c0c0d&color=1c1e26)](.github/workflows/ci.yml)
[![api](https://img.shields.io/badge/api-OpenAI%20%2Fv1-0c0c0d?style=flat-square&labelColor=0c0c0d&color=1c1e26)](docs/API.md)
[![license](https://img.shields.io/badge/license-MIT-0c0c0d?style=flat-square&labelColor=0c0c0d&color=1c1e26)](LICENSE)

<br>

**Cross-Platform Local-First AI Operating Environment (`agx_env` 7-layer core + OS adapters)**<br>
<sub>12 scoped specialist agents · Pre-flight DAG &amp; evidence gates · SQLite WAL+FTS5 memory · Faster-Whisper CUDA + Kokoro-82M + SAPI voice · Win32/Linux Desktop Orb HUD</sub>

<br>

[Quick Start](#quick-start) · [Web Deck &amp; TUI](#web-system-deck--terminal-tui) · [Architecture](#architecture) · [Agent OS](#multi-agent-os--persistence) · [Local Voice](#real-time-local-voice) · [Providers &amp; /v1 API](#providers-v1-api--image-engines) · [Developer Guide](#developer-guide) · [Security](#security-model) · [Docs](docs/)

<br><br>

<img src="docs/assets/v3/agx-tui-intro.gif" alt="AGX 4.0 — Animated bouncing AGX TUI intro with diagonal light sweep and live composer" width="92%">

<sub><b>Live Terminal Intro</b> · Bouncing <code>AGX</code> pixel header (<code>agxui.Logo</code>), diagonal light sweep, <code>Shift+Tab</code> mode bar, and prompt composer</sub>

</div>

---

## Quick Start

Install AGX 4.0 using the dedicated installer for your OS ([full install guide](docs/platforms/INSTALLATION.md)):

```bash
git clone https://github.com/nithin2719-commits/AGX.git ~/agx && cd ~/agx

# Arch Linux:
bash installers/arch/install.sh
# Debian 12 / 13 (PEP 668 isolated .venv):
bash installers/debian/install.sh
# Ubuntu 22.04 / 24.04 LTS:
bash installers/ubuntu/install.sh
```
On **Windows 10 / 11 (PowerShell, no WSL required)**:
```powershell
.\installers\windows\setup.ps1
.\installers\windows\agx.cmd up
```

Core entrypoints:

```bash
./agx                                      # full-screen Terminal TUI (ask / auto / plan)
./agx exec --auto "add unit tests"         # non-interactive coding loop (--yes, --plan, --json)
./agx voice --auto                         # Faster-Whisper CUDA + Kokoro-82M + OS fallback voice loop
./agx hud --gui                            # floating orbital desktop HUD companion
./agx supervise "audit repo and run tests" # multi-agent Supervisor DAG execution
./agx diagnose                             # cross-platform platform/GPU/sandbox/provider diagnostics
./agx up | down | restart | status         # manage systemd units or container/process dashboard
open http://localhost:8765                 # Home System Deck & Command Center (#/os)
```

> [!TIP]
> AGX works out of the box with **zero API keys** via local **Ollama** / **LocalAI**, **OpenCode Zen**, **OVHcloud**, **Pollinations**, and **Hugging Face Spaces**. Adding free keys in **Models &amp; keys** (`config.env`, `mode 600`) unlocks **NVIDIA NIM**, **OpenRouter**, **GitHub Models**, **Groq**, **Cerebras**, **Gemini**, **Hugging Face**, **Mistral**, **Z.ai**, and **ChatAnywhere**.

### Platform Compatibility Matrix

| Operating System | Installer | Core / CLI / Dashboard / AI Runtime | Sandbox &amp; Process Engine | Voice &amp; Desktop HUD |
|---|---|---|---|---|
| **Arch Linux** | `installers/arch/install.sh` | Full support | `bwrap` namespaces + `systemd --user` or PID mode | PipeWire / ALSA + Whisper CUDA / Kokoro + tkinter orb |
| **Debian 12 / 13** | `installers/debian/install.sh` | Full support (PEP 668 `.venv`-isolated) | `bwrap` (`usrmerge`-aware) + `systemd` / PID mode | ALSA / FFmpeg + Whisper / Kokoro / `espeak-ng` |
| **Ubuntu 22.04 / 24.04+** | `installers/ubuntu/install.sh` | Full support (PEP 668 `.venv`-isolated) | `bwrap` + `systemd --user` or PID mode | PipeWire / PulseAudio + Whisper CUDA / Kokoro |
| **Windows 10** | `installers/windows/setup.ps1` | Full support (native, no WSL required) | `Win32JobObject` + isolated workdir (`sandboxed: false`) | `sounddevice` (MME-filtered) / SAPI + Win32 UIA / tkinter orb |
| **Windows 11** | `installers/windows/setup.ps1` | Full support (native, no WSL required) | `Win32JobObject` + `WT_SESSION` UTF-8 VT | `sounddevice` (MME-filtered) / SAPI + Win32 UIA / tkinter orb |

---

## Web System Deck & Terminal TUI

The web interface (`http://localhost:8765`) layers translucent frosted glass directly over your live desktop wallpaper (`/wall.jpg` from HyDE/`awww`/`swww`), extracting wallpaper accents while sharing every chat, tool gate, and state file with the terminal.

<table>
<tr>
<td width="50%"><img src="docs/assets/v3/web-intro.png" alt="AGX Web 3D horizon and pixel-dust intro sequence"></td>
<td width="50%"><img src="docs/assets/v3/home-deck.png" alt="AGX Web Home System Deck with live frosted wallpaper and 6 telemetry rings"></td>
</tr>
<tr>
<td align="center"><b>Boot Telemetry Intro (<code>?intro=1</code>)</b><br>3D perspective grid &amp; ring lock-in checking Power, Crew, Phone, and Disk before dissolving into your wallpaper</td>
<td align="center"><b>Home System Deck (<code>#/</code>)</b><br>Frosted glass over desktop wallpaper · 6 hardware rings · Sound/Crew/Phone row · <code>Ctrl+K</code> palette</td>
</tr>
<tr>
<td width="50%"><img src="docs/assets/v3/web-chat.png" alt="AGX Web Chat with tool chips and syntax-highlighted Python code"></td>
<td width="50%"><img src="docs/assets/v3/tui-home.png" alt="AGX 3.1.1 Terminal TUI in kitty"></td>
</tr>
<tr>
<td align="center"><b>Unified Chat Workspace (<code>#/c/…</code>)</b><br>Tool execution pills (<code>repo_map</code>, <code>read_file</code>), fenced code runners, drag-and-drop PDF/file parsing &amp; <code>agx compare</code></td>
<td align="center"><b>Terminal TUI (<code>agxtui.py</code>)</b><br>Full-screen Rich workspace · <code>Shift+Tab</code> modes · <code>@file</code> attach · kitty inline images · <code>/undo</code></td>
</tr>
<tr>
<td width="50%"><img src="docs/assets/v3/web-images.png" alt="AGX Web Image Studio and Gallery"></td>
<td width="50%"><img src="docs/assets/v3/web-computer.png" alt="AGX Web Computer hardware telemetry and desktop controls"></td>
</tr>
<tr>
<td align="center"><b>Image Studio &amp; Gallery (<code>#/images</code>)</b><br>11 free engines, 7 aspect ratios, FLUX.1 Kontext remix, Vary &amp; local JSON sidecars</td>
<td align="center"><b>Computer &amp; Hyprland HUD (<code>#/computer</code>)</b><br>Segmented hardware meters, PipeWire/brightness sliders, power gates &amp; <code>hud.py</code> IPC telemetry</td>
</tr>
</table>

### Coding Agent Engineering Highlights
- **Modes &amp; Context Control**: Cycle `ask` (confirm edits/commands), `auto` (auto-apply edits with diff display; always gates commands), and `plan` (strictly read-only) via <kbd>Shift</kbd>+<kbd>Tab</kbd> or `/mode`; tunes step budget (`AGX_STEPS=40`) and rolling tool-output compaction (`AGX_CONTEXT_CHARS`).
- **Codebase Intelligence &amp; Verification**: `repo_map` generates an AST symbol outline across 20+ languages (`/map`, respecting `.gitignore`); `checks.py` validates Python, JSON, TOML, YAML, HTML, shell, and JS syntax after every `edit_file`/`write_file` and feeds failures straight back to the loop.
- **Sandboxed Execution &amp; Artifacts**: `run_code` executes Python, JS, Bash, C, C++, Java, Go, and Rust inside `bwrap --unshare-net`; generated fenced code blocks save as numbered artifacts (`/artifacts`, `/run 1`, `/show 1`, `/write 1`), and `/undo` restores automatic pre-edit backups.

<details>
<summary><b>Reference: TUI Command Palette, 24 Tools, 31 Skills &amp; CLI Commands</b></summary>

<p align="center"><img src="docs/assets/v3/tui-commands.png" alt="AGX 3.1.1 Terminal TUI slash-command palette" width="100%"></p>

- **24 Tools (`agent.py`)**: `repo_map`, `list_files`, `read_file` (with `fileanalyze.py` for PDF, ZIP/TAR, DOCX/XLSX/PPTX/ODF, CSV/HTML, SQLite, binaries), `search_files` (ripgrep + Python fallback), `find_files`, `edit_file`, `write_file`, `make_dir`, `run_command`, `run_code`, `web_search`, `read_url`, `browser`, `knowledge_search`, `trend_watch`, `search_chats`, `delegate` (up to 3 parallel read-only helpers), `crew_run`, `remember`, `project_note`, `computer`, `todo`, `use_skill`, `make_skill` (`~/.agx/skills`).
- **31 Skills (`skills/*/SKILL.md`)**: `api-design`, `browser-automation`, `code-review`, `commit`, `data`, `debug`, `deep-research`, `diagram`, `docker`, `docs`, `explain`, `git`, `github-deep-research`, `interview`, `learn`, `math`, `mcq`, `notes`, `perf`, `plan`, `project`, `refactor`, `regex`, `research`, `shell`, `sql`, `study`, `translate`, `webapp`, `write-tests`, `writing`.
- **CLI Utilities**:
  ```bash
  agx -c                                    # resume last conversation in its project
  git diff | agx -m code "review this"      # pipe diffs/logs directly into a task-routed prompt
  agx exec --yes "fix failing tests"        # CI/headless mode (--auto, --yes, --plan, --json)
  agx sandbox main.c "input"                # run local file in bwrap --unshare-net
  agx see screenshot.png "audit layout"     # vision analysis
  agx remix photo.jpg "make it night"       # FLUX.1 Kontext image edit (vision+FLUX fallback)
  agx compare "explain quicksort"           # benchmark up to 4 models side by side
  agx hud [--gui]                           # Hyprland IPC snapshot JSON or floating tactical window
  AGX_URL=https://host.ts.net AGX_TOKEN=... agx   # attach TUI to remote Tailscale AGX
  ```

</details>

---

## Architecture

AGX unifies three primary user surfaces (`agx` TUI, Web System Deck + `#/os`, and OpenAI `/v1` API) plus remote phone/crew gateways behind one TTFT-aware router, GPU VRAM governor, and unified approval gate.

```mermaid
flowchart TB
    subgraph Entry["Interfaces & Gateways"]
        TUI["agx CLI & Full-Screen TUI\nagx.py · agxtui.py · agxui.py"]
        WEB["Web Deck & Command Center\nweb/index.html · web/app.js"]
        API["OpenAI-Compatible /v1 API\napi.py"]
        BOTS["Phone & Remote Control\nrc.py · tgbot.py · wabot.py · wa/bridge.js"]
    end

    subgraph Core["Loopback Gateway & Policy (:8765)"]
        DASH["dashboard.py\n127.0.0.1 · HMAC Token · Host/Origin Guard · SSE"]
        WS["workspace.py\nChat · Projects · NDJSON Streams · Ask Cards"]
        SEC["security.py\nUnified Approval Parity · Secret Redact · Injection Wrap"]
    end

    subgraph Routing["Inference, Voice & Media"]
        PROV["providers.py\n14 Providers · EMA TTFT · Breakers · VRAM Guard · Offline"]
        VOICE["voice.py\n11-State SessionMgr · Faster-Whisper CUDA · Kokoro CPU"]
        IMG["images.py\n11 Engines · FLUX Kontext Remix · Sidecars"]
    end

    subgraph Kernel["Multi-Agent OS, Tools & Persistence"]
        AGENT["agent.py\n24 Tools · 31 Skills · bwrap --unshare-net · repomap · checks"]
        SUP["supervisor.py · agentsys.py · crews.py\nDAG Planner · 12 Scoped Roles · 5 Crew Presets"]
        WF["workflows.py · workspaces_os.py · proactive.py\n4 DAG Templates · Workspaces A-E · Health Monitors"]
        MEM["memory_os.py · knowledge.py\nSQLite WAL + FTS5 · Chunked Local RAG"]
        EXT["browser.py · extension/ · mcpclient.py · routines.py · watchers.py\nPlaywright + Chrome MV3 · SearXNG · stdio MCP"]
        CREW["Autonomous Git Crew\nmeet.sh · run.sh · cycle.sh · systemd · Graphify AST · Neo4j"]
    end

    TUI --> DASH
    WEB --> DASH
    API --> DASH
    BOTS --> DASH
    DASH --> WS --> SEC
    WS --> PROV
    WS --> VOICE
    WS --> IMG
    SEC --> AGENT
    SEC --> SUP
    SEC --> WF
    AGENT --> MEM
    AGENT --> EXT
    SUP --> AGENT
    SUP --> MEM
    CREW --> PROV
    CREW --> EXT
```

<details>
<summary><b>Codebase Module Map (37 root Python modules · ~29.5k LoC · zero web bundler)</b></summary>

| Layer | Modules / Paths | Responsibility |
|---|---|---|
| **CLI &amp; TUI** | `agx` (launcher), `agx.py`, `agxtui.py`, `agxui.py` | Bash service fast-path (`up`/`down`/`restart`), `.venv` voice dispatch, full-screen Rich/prompt_toolkit TUI, kitty/half-block rendering |
| **HTTP &amp; API** | `dashboard.py`, `workspace.py`, `api.py`, `web/` | Stdlib `HTTPServer` on `127.0.0.1:8765`, `/v1` OpenAI endpoints, `/api/os` SSE, `/api/voice/stream`, vanilla SPA (`index.html`, `app.js`, `app.css`) |
| **Routing &amp; Media** | `providers.py`, `images.py`, `voice.py`, `hud.py` | 14-provider router, EMA TTFT tracking, circuit breakers, GPU VRAM governor, strict offline guard, 11 image engines, 11-state voice runtime, Hyprland IPC |
| **Coding Agent** | `agent.py`, `repomap.py`, `checks.py`, `fileanalyze.py`, `skills/` | 24 tools, 31 built-in skills, 20+ language AST repo map, post-edit syntax checks, universal document/archive/SQLite parser, `bwrap` sandbox |
| **Multi-Agent OS** | `supervisor.py`, `agentsys.py`, `crews.py`, `workflows.py`, `workspaces_os.py`, `proactive.py` | Adaptive DAG planning, 12 scoped specialist templates, 5 crew handoff presets, 4 checkpointed workflow templates, Workspaces A–E |
| **Memory &amp; Knowledge** | `memory_os.py`, `knowledge.py`, `trends.py`, `localsearch.py` | SQLite `WAL` + `FTS5` memory (6 scopes, secret-scrubbed, atomic backup/restore), local chunked RAG, SearXNG/HN/GitHub/arXiv radar |
| **Automation &amp; Remote** | `browser.py`, `extension/`, `mcpclient.py`, `mcp.py`, `routines.py`, `watchers.py`, `rc.py`, `tgbot.py`, `tgformat.py`, `wabot.py`, `wa/` | Playwright + Chrome MV3 extension, stdio MCP client, natural-language routines, folder watchers, terminal remote control, Telegram &amp; WhatsApp QR gateways |
| **Security &amp; Git Crew** | `security.py`, `router.py`, `planner.py`, `roles.py`, `*.sh`, `systemd/` | Unified policy gate, secret redaction, prompt-injection wrapping, audit log, 3-round Claude ↔ `agy` meetings, `flock` workers, systemd timers |

</details>

---

## Multi-Agent OS & Persistence

Open **`http://localhost:8765/#/os`** or invoke `agx plan` / `agx supervise` / `agx workflow` / `agx workspace` from the CLI.

<table>
<tr>
<td width="50%"><img src="docs/assets/v3/command-center.png" alt="AGX Command Center Supervisor and 12 Specialist Agents"></td>
<td width="50%"><img src="docs/assets/v3/workspaces.png" alt="AGX Command Center Workspaces A-E"></td>
</tr>
<tr>
<td align="center"><b>Central AI Supervisor &amp; 12 Specialists (<code>#/os</code>)</b><br>Live <code>/api/os/stream</code> SSE telemetry · gap detection · scoped <code>ro</code>/<code>write</code>/<code>exec</code> role cards</td>
<td align="center"><b>Dedicated Workspaces A–E (<code>workspaces_os.py</code>)</b><br>Context-isolated environments for <code>dev</code>, <code>research</code>, <code>cyber</code>, <code>system</code> &amp; <code>personal</code></td>
</tr>
<tr>
<td width="50%"><img src="docs/assets/v3/workflows-dag.png" alt="AGX Workflows DAG builder and templates"></td>
<td width="50%"><img src="docs/assets/v3/memory-wal.png" alt="AGX SQLite WAL FTS5 Memory and Proactive Intelligence"></td>
</tr>
<tr>
<td align="center"><b>Checkpointed Workflows DAG (<code>workflows.py</code>)</b><br>Natural-language DAG planner · 4 built-in templates · approval gates &amp; schedules</td>
<td align="center"><b>SQLite WAL + FTS5 Memory (<code>memory_os.py</code>)</b><br>Proactive Intelligence · 6 secret-scrubbed scopes · online atomic backup/restore</td>
</tr>
</table>

<p align="center"><img src="docs/assets/v3/gpu-providers.png" alt="AGX AI Providers, Hardware VRAM Governance, Circuit Health, and Voice Interface Configuration" width="100%"></p>

- **Central AI Supervisor (`supervisor.py`) &amp; 12 Scoped Specialists (`agentsys.py`, `crews.py`)**: Decomposes goals via `identify_gaps()` + `analyze_request()`, dispatches DAG nodes concurrently across 12 role templates (`research`, `coding`, `debugging`, `code_review`, `linux_admin`, `cyber_learning`, `ctf_analysis`, `forensics`, `osint`, `documentation`, `data_analysis`, `project_management`) enforcing `ro`/`write`/`exec` flags, pauses on `requires_approval`, and supports crash recovery (`agx recover`) plus 5 multi-stage `crew_run` presets (`research_build_review`, `code_audit`, `ctf_triage`, `debate`, `collaborative`).
- **Checkpointed Workflows (`workflows.py`)**: Build DAGs from plain English (`agx workflow plan "<goal>"`) or 4 templates (`dev_feature_test`, `research_digest_report`, `ctf_forensics_triage`, `system_health_audit`), gate risky nodes (`agx workflow approve`), cleanly block downstream dependents on required-node failure, and bind schedules (`agx workflow schedule`).
- **SQLite `WAL` + `FTS5` &amp; Local RAG (`memory_os.py`, `knowledge.py`)**: Configures `journal_mode=WAL`, `synchronous=NORMAL`, `busy_timeout=10000`, `foreign_keys=ON`, automatic conflict superseding, `redact_secrets()` enforcement, integrity verify/repair, online backup/restore, and local chunked FTS5 indexing across code, Markdown, PDF, DOCX, CSV, and HTML.
- **Thread-Safe GPU Governor &amp; Strict Offline Mode (`providers.py`)**: Tracks active LLM/speech VRAM via `register_vram_allocation()`, reserves `gpu_reserve_mb` (`768 MiB` default, optional `AGX_GPU_MAX_MB`), preloads PyPI `libcublas*.so.12` on CUDA 13 hosts, evicts idle Ollama weights on contention, falls back cleanly to CPU `int8`, and enforces `agx offline on` / `AGX_OFFLINE=1` across `providers`, `voice`, `agent`, and model installers.

---

## Real-Time Local Voice

AGX `3.1.1` runs an interruptible local speech pipeline backed by external weights under `~/.local/share/agx/models/` (kept outside Git). Full guide: **[docs/VOICE.md](docs/VOICE.md)**.

```mermaid
stateDiagram-v2
    [*] --> IDLE
    IDLE --> CONNECTING : start_session() / takeover cancel
    CONNECTING --> LISTENING : mic + RMS VAD ready
    LISTENING --> SPEECH_DETECTED : 16 kHz mono WAV (~850 ms partials)
    SPEECH_DETECTED --> TRANSCRIBING : Faster-Whisper CUDA int8_float16
    TRANSCRIBING --> THINKING : AGX Agent / Supervisor (Ask parity)
    THINKING --> SPEAKING : Kokoro-82M CPU ONNX (seq 0 max 75 chars)
    SPEAKING --> INTERRUPTED : barge_in() sub-1ms abort + epoch bump
    THINKING --> INTERRUPTED : barge_in() cancel active run_id
    INTERRUPTED --> LISTENING : next utterance
    SPEAKING --> LISTENING : turn complete
    LISTENING --> RECOVERING : daemon restart recovery
    RECOVERING --> LISTENING : resume persisted session
    LISTENING --> ERROR : device / backend fault
    LISTENING --> CLOSED : end / session_timeout_s (300s)
    CLOSED --> [*]
```

<table>
<tr>
<td width="50%"><img src="docs/assets/v3/live-voice-turn.png" alt="AGX Live Voice dock streaming turn"></td>
<td width="50%"><img src="docs/assets/v3/live-voice-barge.png" alt="AGX Live Voice dock active barge-in"></td>
</tr>
<tr>
<td align="center"><b>Streaming Turn (<code>SPEAKING</code>)</b><br>Live partial transcripts · FIFO Kokoro chunks · per-stage latency telemetry</td>
<td align="center"><b>Instant Barge-In (<code>INTERRUPTED</code>)</b><br>Active voice/tap interruption aborts playback &amp; generation in <code>&lt; 1 ms</code></td>
</tr>
</table>

| Metric (RTX 3070 Ti 8 GB · `AGX 3.1.1`) | Measured Performance | Notes |
|---|---|---|
| **Faster-Whisper `small.en`** (`cuda`, `int8_float16`) | `160.5–170.9 ms` warm final STT · `419.6 ms` partial | `~463.6 MB` disk · `650 MiB` tracked VRAM (`+530 MiB` `nvidia-smi`) |
| **Kokoro-82M INT8** (`CPU ONNX`, `AGX_KOKORO_THREADS=4`) | `2.16–4.48 s` short clause (`seq 0 <= 75 chars`) | `~115 MB` disk · **`0 MiB` VRAM** (`Qwen3-TTS` kept disabled by default) |
| **End-to-End &amp; Barge-In** (`ollama/agx-coder-fast`) | `~7.9 s` warm audio TTFA · `2.33–2.57 s` warm browser TTFA | **`0.81 ms`** API barge-in cancellation · pure-memory WAV resample (no `ffmpeg`) |

```bash
agx voice --auto --wake               # continuous VAD + wake-word loop
agx voice status | health | models    # inspect STT/TTS engines, GPU VRAM & VoiceSessionManager
agx voice warmup | unload             # pre-load or deterministically unload models
agx voice config speech_rate=1.1      # update state/voice_config.json
```

---

## Providers, `/v1` API & Image Engines

Drop-in OpenAI-compatible gateway served by `dashboard.py` at `http://127.0.0.1:8765/v1` ([docs/API.md](docs/API.md), [examples/](examples/)):

```python
from openai import OpenAI

agx = OpenAI(
    base_url="http://127.0.0.1:8765/v1",
    api_key=open("state/token").read().strip(),
)

reply = agx.chat.completions.create(
    model="agx/code",
    messages=[{"role": "user", "content": "Write a concurrent port scanner in Python"}],
)

img = agx.images.generate(
    model="flux-fast",
    prompt="a lone astronaut on a glowing blue salt flat",
    size="1344x768",
)
```

- **Smart Model Aliases**: `agx/auto` (best ready model with failover), `agx/agent` (tool-enabled assistant), task picks (`agx/code`, `agx/reason`, `agx/vision`, `agx/cyber` [local-first], `agx/quick`, `agx/write`), tiers (`agx/small`, `agx/big`, `agx/vision`), or exact `<provider>/<model>`.
- **TTFT Learning &amp; Circuit Breakers (`providers.py`, `hud.py`)**: Tracks EMA time-to-first-token (`state/latency.json`), skips `> 20 s` slow starters for 4 h (`SLOW_TTFT`), rests dead/rate-limited models &amp; providers (`state/model-rest.json`, `state/provider-rest.json`), and locks stream routing once the first token emits.

<details>
<summary><b>All 14 Model Providers, 11 Image Engines &amp; HTTP Route Map</b></summary>

### 14 Text / Vision Providers (`providers.py`)

| ID | Provider | Auth | Routing Highlights |
|---|---|---|---|
| `ollama` | **Ollama** (local) | None | Local models (`agx-coder` 32K ctx, `agx-coder-fast`, `agx-vision` 16K ctx), cyber local-first, VRAM governor |
| `localai` | **LocalAI** (local) | Optional | Local OpenAI-compatible chat, STT/TTS &amp; embeddings |
| `opencode` | **OpenCode Zen** | None | Free models (`Big Pickle`, `Nemotron 3 Ultra`, `Nemotron 3.5 Super VL`, `MiMo`, `Step-5`…) in sandboxed `plan` mode |
| `ovh` | **OVHcloud AI** | None | Anonymous EU free tier (`Qwen3.5-397B`, `Qwen3-Coder-30B`, `Llama 3.3 70B`, `gpt-oss-120b`, `Mistral Small`) |
| `nvidia` | **NVIDIA NIM** | Free key | `Nemotron 3 Ultra`, `Nemotron 3.5 Super VL/Lightning`, `Qwen3 Coder 480B`, `GLM-5`, `FLUX.2 klein` &amp; `FLUX.1 dev` |
| `openrouter` | **OpenRouter** | Free key | Enforces `:free` models (`free_only: True`), 50 req/day without credits |
| `github` | **GitHub Models** | Free PAT | `GPT-4.1`, `GPT-4o`, `DeepSeek-R1/V3`, `Llama 3.3 70B`, `Llama 4 Maverick`, `Phi-4` |
| `huggingface` | **Hugging Face** | Free token | OpenAI-compatible router across 100+ open models |
| `groq` | **Groq** | Free key | Ultra-fast `gpt-oss-120b/20b`, `Llama 3.3 70B`, `Qwen3`, Whisper STT &amp; Orpheus TTS |
| `cerebras` | **Cerebras** | Free key | High-speed `gpt-oss-120b` &amp; `Qwen` daily token tier |
| `gemini` | **Google Gemini** | Free key | `gemini-flash-latest` &amp; `flash-lite` with multimodal vision |
| `mistral` | **Mistral** | Free key | `devstral-latest` coding models, `mistral-medium`, `pixtral-large` |
| `zai` | **Z.ai (GLM)** | Free key | Free `glm-4.7-flash`, `glm-4.5-flash`, `glm-4.6v-flash` |
| `chatanywhere` | **ChatAnywhere** | Free key | Free `gpt-4o-mini`, `gpt-4.1-mini`, `DeepSeek R1/V3` proxy |

### 11 Image Engines + Kontext Remix (`images.py`)

| Engine ID | Model / Backend | Key | Notes |
|---|---|---|---|
| `z-image` | Tongyi-Mai **Z-Image Turbo** | None (HF Space) | Leads Auto; sharp (~10 s) |
| `flux-fast` | **FLUX.2 klein 4B** | NVIDIA NIM | Fast 2–5 s up to `1344×768` |
| `sd-turbo` | **SD 3.5 Large Turbo** | None (HF Space) | Fast (~7 s) |
| `hf-flux` | **FLUX.1 schnell** | None (HF Space) | ~6 s on ZeroGPU |
| `krea` | **FLUX.1 Krea** | None (HF Space) | Photographic (~25 s) |
| `sd35` | **SD 3.5 Large** | None (HF Space) | Text rendering (~25 s) |
| `flux2-dev` | **FLUX.2 dev (32B)** | None (HF Space) | Highest detail (~40 s) |
| `qwen-image` | **Qwen-Image 2512 (20B)** | None (HF Space) | Best for typography (~45 s) |
| `flux-dev` | **FLUX.1 dev** | NVIDIA NIM | High-detail fallback (~45 s) |
| `hidream` | **HiDream I1** | None (HF Space) | Artistic style (~50 s) |
| `pollinations` | **Pollinations** | None | Last no-key fallback (~5 s) |

### HTTP Route Map (`dashboard.py` &amp; `api.py` on `:8765`)
- **OpenAI `/v1`**: `GET /v1/models` · `GET /v1/health` · `GET /v1/images` · `POST /v1/chat/completions` · `POST /v1/images/generations` · `POST /v1/images/edits`
- **Voice &amp; OS**: `POST /api/voice/stream` (NDJSON) · `GET /api/voice/health|models|session` · `GET /api/os` · `GET /api/os/stream` (SSE) · `GET /api/hud`
- **Web &amp; Extensions**: `POST /action` · `POST /stream` · `POST /rc` · `GET /shot.png` · `GET /wall.jpg` · `GET /art.jpg` · `GET /graph` · `GET /office` · `GET|POST /ext/*` · `GET|POST /login`

</details>

---

## Browser, Phone & Autonomous Git Crew

<p align="center"><img src="docs/assets/v3/web-crew.png" alt="AGX Autonomous Git Crew web console showing Claude and agy status, commits, queue, and activity" width="100%"></p>

- **Dual Browser &amp; Keyless Search (`browser.py`, `extension/`, `trends.py`)**: Shared Playwright Chromium profile (`~/.agx/browser`) + **AGX Browser Control** Chrome MV3 extension (`/ext/token`, `/ext/run`) with numbered `[ref]` overlays, per-site write approvals, and password/SSRF guards; `agx search setup` deploys local Docker **SearXNG** on `127.0.0.1:8888`, while `trend_watch` parses Hacker News, GitHub, arXiv, and RSS/Atom feeds.
- **Plain-English Routines &amp; Watchers (`routines.py`, `watchers.py`)**: Schedule autonomous tasks (`agx routine add name "weekdays at 9:30" "..."`) with missed-run catch-up and Markdown reports, or poll home directories read-only when files land (`agx watch add`).
- **Phone Remote Control, Telegram &amp; WhatsApp (`rc.py`, `tgbot.py`, `wabot.py`, `wa/bridge.js`)**: `agx rc` mirrors live terminal sessions to Telegram and the web Remote view with first-answer-wins `Yes / Always / No` buttons; Telegram pairs via 6-digit code (`agx telegram pair`); WhatsApp links via Baileys QR restricted strictly to your "message yourself" chat with disk-persisted dedup (`state/whatsapp/seen.json`), `/shot`, `/get <path>`, sandboxed code runners (`/py`, `/c`, `/cpp`, `/java`, `/js`, `/go`, `/rs`, `/sh`), and gated device controls.
- **External MCP &amp; Git Crew (`mcpclient.py`, `meet.sh`, `run.sh`, `cycle.sh`, `systemd/`)**: Connect any stdio MCP server in `~/.agx/mcp.json` (`agx mcp add`, incl. `mcp-catalog.json` presets like HexStrike), and run 3-round Claude ↔ `agy` planning meetings + `flock`-serialized commits on systemd timers (`systemd/*.timer`) backed by **Graphify AST** code graphs (`build-graph.sh`), **Neo4j**, and **Pixel Agents** (`:8790`).

---

## Developer Guide

AGX is engineered for zero-friction hacking without heavyweight framework lock-in:

1. **Stdlib-first core backend**: `dashboard.py`, `providers.py`, `workspace.py`, `api.py`, `images.py`, `supervisor.py`, `memory_os.py`, and `security.py` rely solely on the Python 3.10+ standard library. Keep core services free of mandatory third-party deps.
2. **Zero-build vanilla SPA**: `web/index.html`, `web/app.css`, `web/app.js`, and `web/login.html` are pure HTML/CSS/JS — edit and reload the browser immediately, verified by `node --check web/app.js`.
3. **Two-interpreter split**:
   - `.venv/bin/python` holds optional heavy runtime packages (`faster-whisper`, `kokoro-onnx`, `av`, `playwright`) and runs `agent-dashboard.service` + `agx voice ...`.
   - System `python3` holds `rich`, `prompt_toolkit`, and `pillow` for the interactive `agx` Terminal TUI.

```text
agx                       # Bash launcher (systemd up/down/restart + .venv voice dispatch)
agx.py · agxtui.py        # Terminal CLI, Rich theme, full-screen prompt_toolkit REPL & inline media
dashboard.py · api.py     # Loopback HTTPServer (:8765), token/Tailscale gate, OpenAI /v1 & SSE
providers.py · images.py  # 14-provider TTFT router, GPU VRAM governor, offline guard & 11 image engines
voice.py · hud.py         # 11-state VoiceSessionManager (Whisper + Kokoro) & Hyprland UNIX socket IPC
agent.py · repomap.py     # Coding loop (24 tools), AST repo_map, syntax checks (checks.py) & fileanalyze.py
supervisor.py · agentsys.py · workflows.py · workspaces_os.py · memory_os.py · knowledge.py
                          # AGX Command Center (#/os): DAG supervisor, 12 roles, workflows, SQLite WAL+FTS5
web/                      # Vanilla frosted-glass SPA (index.html, app.js, app.css, login.html)
extension/                # AGX Browser Control Chrome MV3 extension (/ext/*)
skills/                   # 31 built-in SKILL.md definitions
scripts/                  # setup-voice.sh, install_voice_models.py, agx-waybar.sh, agx_hud_win.py, release.sh
systemd/ · *.sh           # User service/timer units & autonomous Claude/agy Git Crew orchestration
tests/                    # 29 offline unittest suites (API, OS, voice, browser, MCP, TUI, security)
```

### Isolated Dev Server & CI Verification

Run a side-by-side development dashboard on an alternate port/state dir without touching your live systemd instance:

```bash
AGX_PORT=8799 AGX_STATE_DIR=/tmp/agx-dev python3 dashboard.py
```

Run the full local verification suite (matching [`.github/workflows/ci.yml`](.github/workflows/ci.yml)):

```bash
# 1. Syntax & static checks
python3 -m py_compile *.py scripts/*.py
node --check web/app.js
for f in *.sh scripts/*.sh agx; do bash -n "$f"; done
python3 scripts/release_notes.py "$(sed -n 's/^VERSION = "\(.*\)"/\1/p' agx.py)" > /dev/null

# 2. Offline test suites (29 test files across tests/)
.venv/bin/python -m unittest discover -s tests -v    # core, OS, voice, browser, MCP, API
python3 -m unittest tests/test_agxtui.py -v          # interactive prompt_toolkit TUI
```

<details>
<summary><b>Environment Variables (<code>AGX_*</code>) &amp; Extension Points</b></summary>

| Variable | Purpose |
|---|---|
| `AGX_PORT` / `AGX_STATE_DIR` | Override dashboard port (`8765`) and runtime state directory (`state/`) |
| `AGX_OFFLINE` | `1` enforces strict offline-first fail-closed mode across providers, voice, agent, and installers |
| `AGX_MODEL` / `AGX_STEPS` / `AGX_CONTEXT_CHARS` | Default model/alias (`auto`), max coding-agent tool steps (`40`), and context compaction window |
| `AGX_MODELS_DIR` / `AGX_KOKORO_THREADS` / `AGX_QWEN3_TTS_ENABLED` | External voice weight directory (`~/.local/share/agx/models`), Kokoro CPU threads (`4`), opt-in Qwen3-TTS (`0`) |
| `AGX_GPU_RESERVE_MB` / `AGX_GPU_MAX_MB` | Unallocated VRAM headroom reserve (`768 MiB`) and hard VRAM cap |
| `AGX_BROWSER_LOCAL` / `AGX_CHROMIUM` / `AGX_BROWSER_START` | Allow local URLs in Playwright (`1`), pin browser binary, and startup timeout (`30s`) |
| `AGX_URL` / `AGX_TOKEN` | Attach `agx` CLI to a remote AGX instance (e.g. over Tailscale) |
| `AGX_HOME` / `AGX_NO_SERVICE` | Custom install root (`~/agx`) and skip systemd service creation in `install.sh` |

**Extending AGX** (see [CONTRIBUTING.md](CONTRIBUTING.md) for code examples):
- **Add a model provider**: register in `PROVIDERS`, `ORDER`, and optionally `RECOMMEND` in [`providers.py`](providers.py). `test_every_provider_has_every_tier` enforces `big`/`small`/`vision` patterns.
- **Add an image engine**: register in `ENGINES`, `AUTO`, and `_draw()` in [`images.py`](images.py) conforming to `ASPECTS` (`64px` multiples) and `_sniff()`.
- **Add a skill or specialist role**: drop `SKILL.md` into `skills/<name>/` (or `~/.agx/skills/`) or register a scoped template in [`agentsys.py`](agentsys.py).

</details>

---

## Security Model

<img src="docs/assets/v3/security-audit.png" alt="AGX Voice Policy, MCP Servers, and Security Audit Log" width="100%">

- **Loopback Isolation &amp; Auth (`dashboard.py`)**: Binds strictly to `127.0.0.1`, authenticates mutations and `/v1/*` with `state/token` (`mode 600`, constant-time `hmac.compare_digest()`), rejects non-local `Host` / `Origin` headers against DNS rebinding and CSRF, and gates opt-in Tailscale access (`tailnet.sh`) behind `HttpOnly; SameSite=Strict` HMAC cookies.
- **Unified Approval Parity (`security.py`)**: TUI, Web Chat, Live Voice (`_voice_approve`), MCP (`check_tool_policy`), and Command Center (`_os_approve`) share one policy gate — dangerous shell patterns block unconditionally, mutating `run_command` shells never cache in `"Always allow"`, and argument-suffixed desktop actions (`launch`, `press_key`, `type_text`, `clipboard_set`, `sleep`, `reboot`, `poweroff`) always prompt via `is_sensitive_computer_action()`.
- **Sandboxes, SSRF &amp; Prompt-Injection Defense**: `run_code` executes inside `bwrap --unshare-net`; OpenCode Zen executes inside isolated empty temp directories with `OC_DENY`; `/v1` vision image fetches enforce `_public()` + `_NoRedirect` (blocking loopback, LAN, metadata, and Tailscale `100.64.0.0/10`); `agent.read_url()` wraps untrusted sources via `security.wrap_untrusted()`; `config.env` (`mode 600`) secrets are masked by `redact_secrets()`; and sensitive operations write to `agx audit`. Full threat model: **[SECURITY.md](SECURITY.md)**.

---

## Documentation & License

<details>
<summary><b>Documentation Index (<code>docs/</code> &amp; Repository Guides)</b></summary>

| Document | Topic |
|---|---|
| [docs/platforms/INSTALLATION.md](docs/platforms/INSTALLATION.md) | Cross-platform setup overview (**Arch · Debian · Ubuntu · Windows 10/11**) |
| [docs/PACKAGING.md](docs/PACKAGING.md) | Wheel and sdist contents, building, clean-venv verification, release steps |
| [docs/platforms/ARCH.md](docs/platforms/ARCH.md) · [DEBIAN.md](docs/platforms/DEBIAN.md) · [UBUNTU.md](docs/platforms/UBUNTU.md) · [LINUX.md](docs/platforms/LINUX.md) | Distro installers, PEP 668 `.venv`, systemd/container supervision &amp; `bwrap` |
| [docs/platforms/WINDOWS.md](docs/platforms/WINDOWS.md) | Native Windows 10/11 PowerShell setup (`installers/windows/`), UIA companion &amp; SAPI voice |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | System overview, AGX 4.0 7-layer `agx_env/` architecture &amp; module map |
| [docs/WORKFLOWS.md](docs/WORKFLOWS.md) | Pre-flight DAG verification, evidence gates, workforce ledger &amp; idempotent routines |
| [docs/TERMINAL.md](docs/TERMINAL.md) | Full-screen TUI keybindings, slash commands, coding modes &amp; remote attach |
| [docs/ASSISTANT.md](docs/ASSISTANT.md) | 24 tools, artifacts, projects, 31 skills &amp; safety model |
| [docs/VOICE.md](docs/VOICE.md) | Faster-Whisper + Kokoro-82M + SAPI architecture, endpointing, fast-path &amp; orb HUD |
| [docs/MODELS.md](docs/MODELS.md) | All 14+ providers, API keys, tiers, VRAM governance &amp; LimitLearner |
| [docs/API.md](docs/API.md) | OpenAI-compatible `/v1` reference, `/api/health`, SSRF rules &amp; Tailscale |
| [docs/BROWSER.md](docs/BROWSER.md) | Playwright Chromium/Edge + Chrome MV3 extension &amp; AXTree perception |
| [docs/REMOTE.md](docs/REMOTE.md) · [ROUTINES.md](docs/ROUTINES.md) · [MCP.md](docs/MCP.md) | Remote Control (`agx rc`), scheduled routines &amp; stdio MCP tool servers |
| [docs/TELEGRAM.md](docs/TELEGRAM.md) · [docs/WHATSAPP.md](docs/WHATSAPP.md) | Telegram &amp; WhatsApp device gateways |
| [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) · [docs/FAQ.md](docs/FAQ.md) · [HOWTO.md](HOWTO.md) | Diagnostics (`./agx diagnose`), DB recovery &amp; troubleshooting |
| [CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md) · [CHANGELOG.md](CHANGELOG.md) | Contributor workflows, threat model &amp; release history |

</details>

Releases are cut via `scripts/release.sh <version>`. AGX is released under the **[MIT License](LICENSE)** · see [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
