# AGX 4.0 — External Reference Repository Audit (Javis OS & Classical Assistants)

**Inspected Checkouts:** `/home/nithin/agx-4.0-refs/{javis-os, kalliope, Jarvis-Desktop-Voice-Assistant, J.A.R.V.I.S, JARVIS-on-Messenger}`  
**Baseline:** `/home/nithin/agx-4.0-sandbox` (`AGX 3.1.1`, MIT License)  
**Audit Date:** 2026-12-10

---

## 1. Repository & License Verification

| Repository | URL | License File(s) Verified | Setup / Manifest License | Compatibility Verdict | Toolchain & Activity Risk |
|---|---|---|---|---|---|
| **Javis OS** *(Primary)* | `https://github.com/blogminhquy/javis-os` | `LICENSE`: **MIT License** (`Copyright (c) 2026 Nguyễn Minh Quý`) | FastAPI `0.141`, `claude-agent-sdk`, `uvicorn`, `sse-starlette`, `websockets`, `edge-tts`, `cryptography` | **Compatible (MIT)** — clean-room reimplementation / selective MIT pattern adaptation permitted | Active 2026 repo; `~605` Python server modules + 60 plain JS files (`dashboard/`). Notes: heavy FastAPI runtime & Vietnamese code identifiers/strings |
| **Kalliope** | `https://github.com/kalliope-project/kalliope` | `LICENSE.md`: **GNU GPL v3** (`29 June 2007`) | `setup.py:55,61`: **`license='MIT'`** (**MISMATCH!**) | **TREATED AS GPL-3.0 -> CODE REJECTED** for MIT AGX. Clean-room architectural pattern study only | Legacy Python `3.6–3.9`, `ansible>=4.5`, `pyaudio`, `flask`, archived Snowboy wake engine |
| **Jarvis-Desktop-Voice-Assistant** | `https://github.com/kishanrajput23/Jarvis-Desktop-Voice-Assistant` | `LICENSE`: **MIT License** (`Copyright (c) 2021 Kishan Kumar Rai`) | `pyttsx3`, `PyAutoGUI`, `SpeechRecognition`, `wikipedia`, `pyjokes` | **Compatible (MIT)** | Small 206-LoC prototype (`Jarvis/jarvis.py`); no LLM, blocks on sync `input`/`recognise` |
| **Gaurav J.A.R.V.I.S** | `https://github.com/GauravSingh9356/J.A.R.V.I.S` | `LICENSE`: **MIT License** (`Copyright (c) 2020 GauravSingh9356`) | Pinned `PyAudio-0.2.11-cp38-cp38-win_amd64.whl`, `comtypes==1.1.10`, `beautifulsoup4`, OpenCV/Tesseract | **Compatible (MIT)**; binary cp38 wheel rejected | Hardcodes Windows `C:\Program Files\Tesseract-OCR\tesseract.exe` in `OCR.py:4`; monolithic 298L `jarvis.py` |
| **JARVIS-on-Messenger** | `https://github.com/swapagarwal/JARVIS-on-Messenger` | `LICENSE`: **MIT License** (`Copyright (c) 2018 Swapnil Agarwal`) | `Flask==0.10.1`, `decorator==4.1.2`, `enum34` (Python 2.7 Heroku stack) | **Compatible (MIT)**; runtime rejected | Abandoned Python 2.7 / Wit.ai 2016 API; structural intent->module->test layout only |

---

## 2. Detailed Technical Audit by Repository

### 2.1 `blogminhquy/javis-os` (Primary Architectural Reference)
Inspected `ARCHITECTURE.md`, `SECURITY.md`, `requirements.txt`, `JAVIS OS.bat`, `server/{chat_runtime.py, background_status.py, winproc.py, limit_learner.py, agent_budget.py, agent_ledger.py, agent_judge.py, workflow_runtime.py, workflow_graph.py, mcp_hub.py, coding_checkpoint.py, secret_redact.py, tool_result_shaper.py, tool_result_query.py, incident_desk.py, sentinel.py, web_security.py, secrets_store.py, tasks.py, task_store.py, reminders.py}`.

1. **Decoupled Server Job & Subscriber Stream Lifecycle (`server/chat_runtime.py`)**:
   - WebSocket/SSE clients register as subscribers; closing or refreshing a browser tab does **not** cancel an in-flight `ChatJob`.
   - Slow clients get a per-client backlog queue (`SEND_WAIT_S=2.0`, `STUCK_S=20.0`, `BACKLOG_MAX=500`) with adjacent `stream` chunk folding (`_xep_hang`) so slow clients do not stall other tabs or active agents, and stuck sockets are dropped gracefully to reconnect & resync.
   - **Classification vs AGX:** **REIMPLEMENT** cleanly into `interfaces/http/` & `workspace.py` (replaces tight HTTP socket-close cancellation bugs and protects slow mobile/tailnet views).
2. **Background Honesty Guard & Incident Triage (`server/background_status.py`, `incident_desk.py`, `sentinel.py`)**:
   - `background_status.py:detect_promise()` scans model replies (outside fenced/inline code blocks) for future-tense promises like `"I will check and report back"`, checks whether the turn actually scheduled a background job/loop/reminder, and appends a transparent non-blocking notice (`promise_note`) telling the user honestly whether background execution exists.
   - `sentinel.py` runs read-only health aggregation across stores (kanban, reminders, loops, webhooks) and `incident_desk.py` turns broken background runs into tracked incidents (auto-retry once or structured escalation).
   - **Classification vs AGX:** **REIMPLEMENT** directly into AGX `proactive.py` (fixing `proactive.scan()`'s silent bug) and `supervisor.py`/`workspace.py` response post-check!
3. **Agent Workforce Governance (`server/agent_budget.py`, `agent_ledger.py`, `agent_ judge.py`)**:
   - `agent_budget.py`: Enforces per-agent daily autonomous call caps (`agent_daily_calls`).
   - `agent_ledger.py`: Tracks shared call ledger (`CallLedger`), team-wide concurrency/turn ceilings (`TeamCeiling`), and structured wake reasons (`WakeReasons`).
   - **Classification vs AGX:** **ADAPT / REIMPLEMENT** lightweight call ledger, per-agent/team turn ceilings, and bounded wake/handoff quotas inside `agentsys.py` & `supervisor.py`.
4. **Windows Silent Subprocess & Breakaway Job Objects (`server/winproc.py`)**:
   - Centralizes `CREATE_NO_WINDOW` (`no_window()` / `kwargs_no_window()`) with test canary preventing console window flashes under console-less Windows GUI launches (`pythonw.exe` / `.vbs`).
   - `kill_tree(pid)` invokes `taskkill /F /T /PID` on `nt` vs `os.killpg(..., SIGKILL)` on POSIX.
   - `job_kill_on_close(proc)` attaches Win32 `CreateJobObjectW` with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK` so child servers die even on Task Manager kill, while nested Chromium browser helpers can break away cleanly without job nesting errors.
   - **Classification vs AGX:** **REIMPLEMENT** in AGX `platforms/windows/process.py` & add a static/unit canary test!
5. **Runtime Rate-Limit & Context Learner (`server/limit_learner.py`)**:
   - `LimitFact` parses exact provider error messages (`tpm`, `tpd`, `rpm`, `rpd`, `context`, `rate`) separating `remedy="shrink"` (context too large) from `remedy="wait"` (per-minute window full) from `remedy="wait_long"` (daily quota exhausted) with a 24h TTL (`LEARNED_TTL_SECONDS`).
   - **Classification vs AGX:** **REIMPLEMENT** inside AGX `providers.py` (prevents pointless prompt compaction on RPM/TPD limits and triggers instant context trim or fallback on context overflow).
6. **MCP Permission Intersection, Output Shaping & Query (`server/mcp_hub.py`, `tool_result_shaper.py`, `tool_result_query.py`)**:
   - Enforces `min(connection_perm, run_mode)` strictly in Python (`readonly` < `safe` < `full`) across all transports (`stdio`, `HTTP/SSE`, `OAuth 2.1`).
   - Shapes huge tool outputs before they flood context: stores full payload encrypted/scoped on disk cleanly and lets agents page or run read-only SQL/field slices instead of lossy hard truncation.
   - **Classification vs AGX:** **REIMPLEMENT** (`security.py` + `mcpclient.py` + `agent.py` large-output spill/slice helper).
7. **Shadow Git Coding Checkpoints (`server/coding_checkpoint.py`) & Secrets Store (`secrets_store.py`)**:
   - Clean isolated shadow restore checkpoints vs AGX's current single-file `state/undo/` backups, plus optional encrypted-at-rest secret wrapper (`enc:` prefix).
   - **Classification vs AGX:** **ADAPT** multi-file checkpoint snapshot support into AGX `agent.py` / `coding_checkpoint` helper (avoiding mandatory `cryptography` dep by keeping `0o600`/Win32 ACL baseline + optional encrypted store).
8. **Durable SQLite Task Queue (`task_store.py`, `tasks.py`, `reminders.py`) & Workflow Capability Graph (`workflow_graph.py`, `workflow_runtime.py`)**:
   - Atomic SQLite claim + natural-language reminder/5-field cron parser (`cron_util.py`) + workflow admission/capability graph.
   - **Classification vs AGX:** **ALREADY IMPLEMENTED / ADAPT** (AGX already has `routines.py`, `supervisor.py`, `workflows.py`; adapt atomic SQLite claim/history & cron parser hardening cleanly into `automation/job_runner.py` & `workflows.py`).
9. **Rejected Javis OS Elements**: FastAPI/uvicorn replacement (keep stdlib HTTPServer), Second-Brain Obsidian markdown tree as primary store (`memory_os.py` SQLite FTS5 is superior and queryable), Vietnamese-first prompt kernel, Node/Zalo/Botcake commercial connectors -> **REJECT**.

### 2.2 `kalliope-project/kalliope`
- **Inspected Modules:** `LICENSE.md` (`GPL-3.0`), `setup.py` (declares `MIT` -> conflict resolved: **treat as GPL-3.0, zero code copied**), `kalliope/core/{TriggerLauncher.py, SignalLauncher.py, OrderAnalyser.py, SynapseLauncher.py, NeuronLauncher.py, Cortex.py}`.
- **Pattern Studied (Clean-Room Concept Only):**
  - Clean decoupled pipeline: *Signal (trigger/voice/hotkey/cron/REST) -> OrderAnalyser (intent + typed arg extraction) -> Synapse (declarative YAML rule + shared `Cortex` memory lookup) -> Neuron (modular single-purpose action plugin)*.
- **Classification vs AGX:** **REIMPLEMENT CONCEPTS ONLY** inside AGX's unified event-driven pipeline (`Input -> Intent Detection -> Permission Check -> Skill/Tool Selection -> Execution -> Evidence Validation -> Response`) without touching GPL-3.0 code or adopting `ansible`/`snowboy`/`apscheduler`.

### 2.3 `kishanrajput23/Jarvis-Desktop-Voice-Assistant`
- **Inspected Module:** `Jarvis/jarvis.py` (206 lines, MIT).
- **Capabilities:** Simple desktop voice loop (`SpeechRecognition` + `pyttsx3`), OS-branched media opener (`os.startfile` on `win32` vs `xdg-open`), and clean localized dictionary table (`STRINGS = {'fr': ..., 'en': ...}`) dynamically selecting localized TTS voice ID (`VOICE_MAP`).
- **Classifications:**
  - Localized `STRINGS` & language-aware TTS voice selection pattern (`VOICE_MAP`) -> **ADAPT** (strengthen AGX `voice.py` multi-language TTS voice mapping when user switches STT/response language).
  - Synchronous `pyttsx3`/`SpeechRecognition` loop & `PyAutoGUI` scripts -> **ALREADY IMPLEMENTED / REJECT** (AGX `voice.py` Faster-Whisper/Kokoro + Silero VAD + `StreamingSpeaker` is vastly superior).

### 2.4 `GauravSingh9356/J.A.R.V.I.S`
- **Inspected Modules:** `jarvis.py` (298L), `OCR.py` (28L), `helpers.py` (94L), `diction.py`, `news.py`, `requirements.txt` (`MIT`).
- **Findings:** Legacy 2020 Python 3.8 Windows script hardcoding `C:\Program Files\Tesseract-OCR\tesseract.exe`, webcam `cv2.VideoCapture(0)` OCR loop, and bundled `PyAudio-0.2.11-cp38-cp38-win_amd64.whl`.
- **Classifications:**
  - `OCR.py` -> **REJECT** concrete code (AGX already has superior multimodal vision (`agx see` / `_data_url` + PDF/document `fileanalyze.py`); optional local OCR fallback via `tesseract` if installed on `PATH` fits trivially inside `fileanalyze.py` without `cv2`/`PyAudio`).
  - Remainder (`helpers.py`, webcam face trainer, `youtube_downloader`) -> **REJECT**.

### 2.5 `swapagarwal/JARVIS-on-Messenger`
- **Inspected Modules:** `jarvis.py` (67L), `modules/__init__.py` (88L), `modules/src/*` (28 small command handlers + matching `modules/tests/test_*.py`), `MIT`.
- **Findings:** Python 2.7 Heroku Flask webhook forwarding text to `api.wit.ai`, loading `modules.src.<intent>.process(input, entities)`, sending Messenger structured `templates/`.
- **Classifications:**
  - Python 2.7 / Flask 0.10 / Wit.ai / Keen.io runtime -> **REJECT**.
  - Clean modular `intent -> plugin handler` + `1:1 module-to-unit-test` convention & deterministic offline intent fast-path (avoiding LLM latency for quick `ping`/`time`/`url`/currency utility commands) -> **REIMPLEMENT CONCEPTS ONLY**.
