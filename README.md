<div align="center">

<h1>AGX</h1>

![AGX Cinematic Introduction](docs/assets/video/agx-intro.gif)

<br>

[![ci](https://img.shields.io/github/actions/workflow/status/nithin2719-commits/AGX/ci.yml?style=flat-square&label=ci&labelColor=111318&color=e50914)](.github/workflows/ci.yml)
[![version](https://img.shields.io/badge/release-v3.1.1-111318?style=flat-square&labelColor=111318&color=e50914)](CHANGELOG.md)
[![license](https://img.shields.io/badge/license-MIT-111318?style=flat-square&labelColor=111318&color=3f4656)](LICENSE)
[![python](https://img.shields.io/badge/python-3.10%2B-111318?style=flat-square&logo=python&logoColor=white)](#requirements)
[![api](https://img.shields.io/badge/API-OpenAI--compatible-111318?style=flat-square&labelColor=111318&color=3f4656)](docs/API.md)
[![cost](https://img.shields.io/badge/cost-%240%20%C2%B7%20local%20%26%20free%20tiers-111318?style=flat-square&labelColor=111318&color=3f4656)](#openai-compatible-api--models)

**Local-first AI agent platform across your own hardware and free model tiers.**<br>
Full-screen Terminal TUI, Web Dashboard &amp; Command Center, 12 specialist agents, on-device neural voice, workflow DAGs, SQLite WAL memory, real browser automation, and an OpenAI-compatible `/v1` API.

[Quick Start](#quick-start) · [Terminal TUI](#terminal-tui) · [Dashboard](#web-dashboard) · [Command Center](#command-center) · [Local Voice](#real-time-local-voice) · [Workflows & Memory](#workflows--persistent-memory) · [GPU & Offline](#gpu-vram-governance--offline-mode) · [Automation](#browser-remote-control--routines) · [API & Models](#openai-compatible-api--models) · [Security](#security) · [Docs](docs/)

</div>

---

## One Platform, Three Entry Points

AGX unifies **local models (Ollama, Faster-Whisper, Kokoro-82M)** with free cloud model tiers (NVIDIA NIM, OpenCode Zen, OpenRouter, OVHcloud, Hugging Face, GitHub Models, Groq, Cerebras, Gemini, Mistral) behind a single latency-aware router and security boundary:

| Interface | What it gives you |
|---|---|
| **`agx` (Terminal TUI)** | Full-screen Rich terminal workspace with ask/auto/plan modes, diff approvals, live checklists, syntax checks, bubblewrap code sandbox, inline kitty/half-block images, `/voice`, `/pc`, `/phone`, `/rc`, and **31 skills**. |
| **Web Dashboard &amp; Command Center (`localhost:8765`)** | Frosted obsidian Home Deck, live chat &amp; side-by-side model compare, Live Voice dock, **Command Center (`#/os`)** with 12 specialist agents, Supervisor DAGs, Workspaces A–E, Workflows, SQLite Memory, Gallery, and Computer controls. |
| **`/v1` HTTP API** | Drop-in OpenAI-compatible server (`/v1/chat/completions`, `/v1/images/generations`, `/v1/images/edits`, `/v1/models`) secured by your local token with automatic failover routing. |

```text
   agx (Rich TUI + Voice)       dashboard (:8765 & #/os)       /v1 (OpenAI API)
            │                              │                          │
            └───────────────┬──────────────┴──────────────┬───────────┘
                            ▼                             ▼
             providers.py · router · VRAM guard     images.py · voice.py
               Ollama · Faster-Whisper · Kokoro      FLUX · SD 3.5 · Z-Image
             NVIDIA · OpenCode · Groq · OpenRouter   11-state VoiceSessionMgr
                            │                             │
                            ▼                             ▼
      supervisor DAG · 12 agents · workflows · SQLite WAL FTS5 · bwrap sandbox
```

---

## Quick Start

```bash
curl -fsSL https://raw.githubusercontent.com/nithin2719-commits/AGX/main/install.sh | bash
```

Or clone and install manually:

```bash
git clone https://github.com/nithin2719-commits/AGX.git ~/agx
cd ~/agx && bash install.sh
```

Optionally provision local neural voice weights (stored outside Git in `~/.local/share/agx/models/`):

```bash
./scripts/setup-voice.sh
```

Launch and control AGX:

```bash
agx                                  # full-screen Terminal TUI
agx voice --auto                     # hands-free Faster-Whisper + Kokoro voice session
agx supervise "verify tests and docs" # multi-agent Supervisor DAG run
agx up | down | restart | status     # manage systemd dashboard & agent services
agx upgrade --check                  # check/apply updates from origin
open http://localhost:8765           # open Dashboard & Command Center (#/os)
```

---

## Terminal TUI

`agx` runs as a dedicated full-screen terminal application with synchronized redraws, gutter-free mouse copy, input queuing, and inline media rendering.

<img src="docs/assets/screenshots/tui-home.png" alt="AGX 3.1.1 full-screen Terminal TUI showing the AGX pixel header, Start here shortcuts, Ready local and free providers, recent runs, and bottom command prompt" width="100%">

<table>
<tr>
<td width="50%"><img src="assets/terminal-coding.png" alt="AGX TUI coding session showing completed 3/3 checklist, code diffs, and passing unittest summary"></td>
<td width="50%"><img src="assets/terminal-chat.png" alt="AGX TUI sandboxed Python execution showing exit 0 output before answering"></td>
</tr>
<tr>
<td align="center"><sub><b>Coding Agent (`auto` / `ask` / `plan`):</b> live task checklists, unified diffs, automatic syntax validation (`checks.py`), and `/undo`.</sub></td>
<td align="center"><sub><b>Sandboxed Execution:</b> runs Python, JS, Bash, C, C++, Java, Go &amp; Rust inside bubblewrap (`--unshare-net`) upon confirmation.</sub></td>
</tr>
<tr>
<td width="50%"><img src="assets/terminal-commands.png" alt="AGX TUI interactive slash-command palette"></td>
<td width="50%"><img src="assets/terminal-image.jpg" alt="Inline image generation inside the AGX terminal with FLUX.2 klein"></td>
</tr>
<tr>
<td align="center"><sub><b>31 Built-In Skills &amp; Commands:</b> type `/` for `/voice`, `/pc`, `/phone`, `/rc`, `/map`, `/todo`, `/img`, `/see`, `/remix`, `/project`, and more.</sub></td>
<td align="center"><sub><b>Inline Media:</b> draws generated FLUX images natively at full resolution inside kitty (half-blocks elsewhere).</sub></td>
</tr>
</table>

```bash
agx -c                                  # resume last conversation in its project
git diff | agx -m code "review this"    # pipe diffs or files directly into chat
agx exec --yes "fix failing tests"      # non-interactive mode for scripts and CI
agx img "isometric server rack" -a 16:9 # generate image right from terminal
agx see screenshot.png "audit layout"   # inspect screenshots with a vision model
agx --inline                            # classic scrollback prompt mode
```

Full keyboard reference (<kbd>Shift</kbd>+<kbd>Tab</kbd> mode cycle, `@file` attach, <kbd>Esc</kbd> cancel, tailnet remote attach): **[docs/TERMINAL.md](docs/TERMINAL.md)**.

---

## Web Dashboard

The web UI at `http://localhost:8765` mirrors your terminal chats, adds a frosted obsidian **System Deck**, and adapts automatically to mobile screens over Tailscale (`tailnet.sh`).

<table>
<tr>
<td width="50%"><img src="docs/assets/screenshots/home-deck.png" alt="AGX Home System Deck with clock, readiness status, 6 circular telemetry gauges, audio/crew/phone bar, quick actions, and chat/voice composer"></td>
<td width="50%"><img src="docs/assets/screenshots/web-chat.png" alt="AGX Web Chat answering cleanly from local Ollama agx-coder with model timing footer"></td>
</tr>
<tr>
<td align="center"><sub><b>Home System Deck (`#/`):</b> Battery, CPU, Memory, Disk, Wi-Fi, and Thermal rings; media cover art; `Ctrl+K` command palette; and HyDE/awww frosted wallpaper theme.</sub></td>
<td align="center"><sub><b>Unified Chat Workspace:</b> streams local or cloud answers with Mermaid diagrams, HTML preview, drag-and-drop file/PDF parsing (`pdftotext`), and mic input.</sub></td>
</tr>
</table>

---

## Command Center

Open **`http://localhost:8765/#/os`** for multi-agent orchestration, workspace views, workflow DAGs, and live runtime telemetry:

<img src="docs/assets/screenshots/command-center.png" alt="AGX Command Center showing Central AI Supervisor, Live Operations Event Stream, and 12 Specialist Agents with scoped permissions" width="100%">

<table>
<tr>
<td width="50%"><img src="docs/assets/screenshots/workspaces.png" alt="AGX Dedicated Workspaces A-E across Development, Research, Cyber and Forensics, Personal, and System"></td>
<td width="50%"><img src="docs/assets/screenshots/workflows-dag.png" alt="AGX Workflows DAG builder and reusable templates"></td>
</tr>
<tr>
<td align="center"><sub><b>Dedicated Workspaces (A–E):</b> scoped context switching across `dev`, `research`, `cyber`, `personal`, and `system` (`agx workspace`).</sub></td>
<td align="center"><sub><b>Central Supervisor &amp; DAGs:</b> decompose goals into checkpointed steps with SSE live event tracking and recovery.</sub></td>
</tr>
</table>

- **Supervisor Orchestration**: `agx plan "<goal>"`, `agx supervise "<goal>"`, `agx inspect [run_id]`, `agx approve <run_id>`, `agx cancel <run_id>`, and `agx recover` to resume interrupted runs cleanly.
- **12 Specialist Agents (`agentsys.py`)**: `research`, `coding`, `debugging`, `code_review`, `linux_admin`, `cyber_learning`, `ctf_analysis`, `forensics`, `osint`, `documentation`, `data_analysis`, and `project_management` — enforcing explicit `ro` (read-only), `write`, and `exec` permissions (`agx agents`, `agx agents create <id> <template>`).

---

## Real-Time Local Voice

AGX `3.1.1` ships a continuous, interruptible conversational voice interface powered by external weights outside Git (`~/.local/share/agx/models/`). Full architecture and measured benchmarks: **[docs/VOICE.md](docs/VOICE.md)**.

```text
Mic (16 kHz mono WAV + DC-corrected RMS VAD)
  ├── Live partial STT (~850 ms chunks)
  └── POST /api/voice/stream (NDJSON)
        ├── VoiceSessionManager (11-state persisted lifecycle + recovery)
        ├── Faster-Whisper (small.en CUDA int8_float16 · CPU int8 fallback)
        ├── AGX Agent / Supervisor (unified Ask confirmation parity)
        └── Kokoro-82M INT8 (CPU ONNX Runtime · 0 MiB VRAM · Active Barge-In)
```

<table>
<tr>
<td width="50%"><img src="docs/assets/screenshots/live-voice-turn.png" alt="AGX Live Voice dock during active turn displaying Faster-Whisper CUDA STT, LLM, and Kokoro TTFA latency telemetry alongside live captions and waveform"></td>
<td width="50%"><img src="docs/assets/screenshots/live-voice-barge.png" alt="AGX Live Voice dock during active interruption showing INTERRUPTED pink orb state and immediate follow-up turnaround"></td>
</tr>
<tr>
<td align="center"><sub><b>Streaming Turn (`SPEAKING`):</b> live partial user transcripts, ordered Kokoro sentence chunks, waveform meter, and per-stage latency telemetry.</sub></td>
<td align="center"><sub><b>Instant Barge-In (`INTERRUPTED`):</b> speaking or tapping Interrupt aborts playback and backend generation in &lt; 1 ms while keeping full conversation continuity.</sub></td>
</tr>
</table>

- **11-State Session Lifecycle (`state/voice_session.json`)**: `IDLE` → `CONNECTING` → `LISTENING` → `SPEECH_DETECTED` → `TRANSCRIBING` → `THINKING` → `SPEAKING` → `INTERRUPTED` → `RECOVERING` → `ERROR` → `CLOSED`, surviving browser reloads and dashboard restarts.
- **Voice CLI**:

```bash
agx voice --auto --wake               # continuous voice turn with wake/VAD
agx voice status | health | models    # inspect STT/TTS backends, GPU VRAM & session state
agx voice warmup | unload             # pre-load or deterministically free models
agx voice config speech_rate=1.1      # tune voice config from CLI
agx voice say "Build passed"          # direct local TTS synthesis
```

---

## Workflows & Persistent Memory

<img src="docs/assets/screenshots/memory-wal.png" alt="AGX Command Center Memory and Proactive tab showing Proactive Intelligence alert, secret-scrubbed SQLite WAL FTS5 entries, and Cross-Session Task Contexts" width="100%">

- **Checkpointed Workflows (`workflows.py`, `agx workflow`)**: generate multi-step workflows from plain English (`agx workflow plan`), run built-in templates (`dev_feature_test`, `research_digest_report`, `ctf_forensics_triage`, `system_health_audit`), gate risky steps behind `requires_approval` (`agx workflow approve`), fail downstream dependents cleanly on required-node errors, and attach schedules (`agx workflow schedule`).
- **SQLite `WAL` + `FTS5` Memory (`memory_os.py`, `knowledge.py`)**: scoped per-project and cross-session memory with automatic secret scrubbing, `WAL` journal mode, `busy_timeout=10000`, integrity verification/repair, and online atomic backup/restore — paired with chunked PDF/code knowledge search (`knowledge_search`).
- **Proactive Intelligence (`proactive.py`, `agx proactive`)**: transparent, toggleable background checks for disk pressure, stale repo state, and interrupted tasks.

---

## GPU VRAM Governance & Offline Mode

<img src="docs/assets/screenshots/gpu-providers.png" alt="AGX Command Center AI Providers and Voice Interface Configuration with Offline Mode ON, local Ollama circuit health, and Warmup/Unload buttons" width="100%">

- **Thread-Safe GPU Governor (`providers.py`)**: tracks local speech and LLM VRAM allocations across concurrent threads, reserves safety headroom (`gpu_reserve_mb` default `768 MiB`, optional `AGX_GPU_MAX_MB`), preloads PyPI `libcublas.so.12`, evicts idle Ollama models automatically under memory pressure, and falls back to CPU `int8` instead of crashing with CUDA OOM.
- **CPU-Resident TTS**: Kokoro-82M (`kokoro-v1.0.int8.onnx`) runs exclusively on bounded CPU ONNX threads (`AGX_KOKORO_THREADS`, `0 MiB` VRAM), keeping full GPU VRAM free for Ollama and Faster-Whisper (`Qwen3-TTS` stays opt-in disabled via `AGX_QWEN3_TTS_ENABLED=0`).
- **Strict Offline-First Mode**: run `agx offline on` (or `AGX_OFFLINE=1` / toggle **Offline Mode: ON**) to block all cloud LLM, STT, TTS, and Hugging Face downloader calls across `providers.py`, `voice.py`, `agent.py`, and `scripts/install_voice_models.py --offline`.

---

## Browser, Remote Control & Routines

<table>
<tr>
<td width="50%"><img src="assets/web-browser.png" alt="AGX driving Chromium on GitHub Trending after asking per-site click permission"></td>
<td width="50%"><img src="assets/web-routines.png" alt="AGX Routines page showing natural-language schedules and run status"></td>
</tr>
<tr>
<td align="center"><sub><b>Playwright Chromium Browser (<a href="docs/BROWSER.md">docs/BROWSER.md</a>):</b> reads pages freely, asks once per site before clicking/typing, never touches passwords, and blocks localhost/LAN SSRF.</sub></td>
<td align="center"><sub><b>Scheduled Routines (<a href="docs/ROUTINES.md">docs/ROUTINES.md</a>):</b> plain-English schedules (e.g. <code>weekdays at 9:30</code>) plus read-only folder watchers (<code>agx watch add</code>).</sub></td>
</tr>
<tr>
<td width="50%"><img src="assets/web-remote.png" alt="AGX Remote Control desktop session approving diffs and commands live"></td>
<td width="50%" align="center"><img src="assets/remote-phone.png" alt="AGX Remote Control mobile view approving commands from Telegram/phone" width="60%"></td>
</tr>
<tr>
<td align="center"><sub><b>Phone Remote Control (<a href="docs/REMOTE.md">docs/REMOTE.md</a>):</b> hand terminal sessions to your phone via <code>agx rc</code> and tap Yes / Always / No on commands and edits.</sub></td>
<td align="center"><sub><b>Telegram &amp; WhatsApp QR (<a href="docs/TELEGRAM.md">Telegram</a> · <a href="docs/WHATSAPP.md">WhatsApp</a>):</b> self-chat assistant, desktop <code>/shot</code>, file fetch, and sandboxed multi-language code runner.</sub></td>
</tr>
</table>

- **External MCP Servers (`agx mcp add`, [docs/MCP.md](docs/MCP.md))**: connect stdio MCP servers from `~/.agx/mcp.json`; read-only tools work seamlessly while mutating MCP calls prompt for approval in TUI, web, and phone.
- **Autonomous Git Crew (`add-project.sh`, `meet.sh`, `cycle.sh`)**: orchestrates Claude Code and Antigravity (`agy`) planning meetings, AST Graphify code navigation (`assets/code-graph.png`), scoped commits, and systemd timer execution.

---

## OpenAI-Compatible API & Models

Every capability works through standard OpenAI SDKs at `http://127.0.0.1:8765/v1` ([docs/API.md](docs/API.md), [examples/](examples/)):

```python
from openai import OpenAI

agx = OpenAI(
    base_url="http://127.0.0.1:8765/v1",
    api_key=open("state/token").read().strip(),
)

reply = agx.chat.completions.create(
    model="agx/code",
    messages=[{"role": "user", "content": "Write a Python port scanner"}],
)
img = agx.images.generate(model="flux-fast", prompt="a crimson monolith in obsidian rain", size="1344x768")
```

<table>
<tr>
<td width="50%"><img src="assets/web-compare.png" alt="Compare Models side-by-side streaming responses from multiple free models"></td>
<td width="50%"><img src="assets/web-image.jpg" alt="AGX Image mode with FLUX generation and Vary/Remix actions"></td>
</tr>
<tr>
<td align="center"><sub><b>Compare Models (<code>agx compare</code>):</b> benchmark up to four models side by side on one prompt with automatic streaming failover.</sub></td>
<td align="center"><sub><b>11 Free Image Engines + Kontext Remix:</b> FLUX.2 dev/klein, Qwen-Image 2512, Z-Image Turbo, SD 3.5 Turbo/Large, FLUX.1 Krea/schnell/Kontext, HiDream I1 &amp; Pollinations.</sub></td>
</tr>
</table>

<details>
<summary><b>Supported Model Providers &amp; /v1 Endpoints</b></summary>

| Provider | Key Required | Highlights |
|---|---|---|
| **Ollama** | None (local) | Private on-device LLMs, coding/cyber local-first preference, VRAM governor eviction |
| **OpenCode Zen** | None | Nine free chat/vision models (`Big Pickle`, `Nemotron 3`, `MiMo`, …) |
| **OVHcloud AI** | None | EU-hosted free Llama 3.3 70B, Mistral Small, Qwen, `gpt-oss` |
| **NVIDIA NIM** | Free key | High-speed Nemotron, Qwen3 Coder 480B, FLUX.2 klein &amp; FLUX.1 dev |
| **OpenRouter · Groq · Cerebras · Hugging Face · GitHub Models · Gemini · Mistral · Z.ai · ChatAnywhere** | Free keys | Auto-joined to router with circuit-breaker recovery and latency scoring |

- `GET /v1/models` · `POST /v1/chat/completions` · `POST /v1/images/generations` · `POST /v1/images/edits` · `GET /v1/images` · `GET /v1/health` · `POST /api/voice/stream`

</details>

---

## Security

<img src="docs/assets/screenshots/security-audit.png" alt="AGX Command Center Security Audit Log showing structured supervisor and workflow approval events alongside Voice policy" width="100%">

- **Strict Loopback & Token Auth**: dashboard binds exclusively to `127.0.0.1` (`state/token` `mode 600`) with Host header DNS-rebinding rejection; Tailscale exposure (`tailnet.sh`) requires explicit opt-in session auth.
- **Voice & Text Approval Parity**: voice-triggered and Command Center mutations pass through the same security gate — dangerous shell patterns block unconditionally, mutating `run_command` shells never cache in `"Always allow"`, and argument-suffixed desktop actions (`launch`, `press_key`, `type_text`, `clipboard_set`, `sleep`, `reboot`, `poweroff`) always prompt.
- **Sandboxed Code & Prompt-Injection Defense**: executed snippets run isolated via `bwrap --unshare-net`, external URL extractions (`GitHub`, `Reddit`, `ArXiv`, `YouTube`, `Forms`, `Feeds`) are wrapped by `security.wrap_untrusted()`, API secrets are redacted across logs and Ask cards, and sensitive operations write to an append-only audit log (`agx audit`). Full policy: **[SECURITY.md](SECURITY.md)**.

---

## Requirements

- **OS & Runtime**: Linux (developed on Arch Linux / Hyprland) with Python 3.10+ (`rich`, `prompt_toolkit`, `pillow`).
- **Optional Local AI & Voice**: [Ollama](https://ollama.com), `.venv` with `faster-whisper` &amp; `kokoro-onnx` (`./scripts/setup-voice.sh`), CUDA 12/13 GPU or CPU fallback.
- **Optional Tooling**: `bubblewrap` (`bwrap`), Chromium/Playwright (browser), Docker (local SearXNG search &amp; Neo4j graph), Tailscale, Claude Code / Antigravity (`agy`).

## Roadmap

- [x] Full-screen Terminal TUI with checklists, diff approvals, mouse selection &amp; inline images
- [x] Coding agent (`auto`/`ask`/`plan`), repo map, syntax checks, `/undo`, `agx exec`, **31 skills**
- [x] Web Dashboard System Deck, live model comparison, gallery &amp; 11 free image engines
- [x] Command Center (`#/os`), Central AI Supervisor DAG &amp; 12 scoped specialist agents
- [x] Real-time local Faster-Whisper CUDA + Kokoro-82M CPU voice with 11-state recovery &amp; barge-in
- [x] Thread-safe GPU/VRAM governance, strict offline-first mode, SQLite WAL memory &amp; Workflows DAG
- [x] Playwright Chromium automation, phone remote control (`agx rc`), Telegram, WhatsApp QR, SearXNG &amp; MCP
- [ ] Full-resolution images inside Ghostty and WezTerm full-screen sessions

## Contributing &amp; Tests

Run the full test suite cleanly before opening a PR:

```bash
.venv/bin/python -m unittest discover -s tests -v
```

See [CONTRIBUTING.md](CONTRIBUTING.md) and [CHANGELOG.md](CHANGELOG.md). Releases are automated via `scripts/release.sh 3.1.1`. AGX is **[MIT licensed](LICENSE)**.

<p align="center"><sub>Built local-first with zero subscription lock-in — if AGX helps your workflow, a ⭐ helps others discover it.</sub></p>
