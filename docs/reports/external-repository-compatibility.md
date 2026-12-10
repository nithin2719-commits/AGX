# AGX 4.0 — External Repository Cross-Platform & Dependency Compatibility Matrix

**Target Platforms:** Arch Linux, Debian Linux, Ubuntu Linux, Windows 10, Windows 11  
**Target Core Constraint:** AGX 4.0 core must stay lightweight, stdlib-first Python (`>=3.10`), offline-capable, zero-WSL-required on Windows, and MIT-compatible.

---

## 1. Platform & Stack Compatibility Matrix Across All 15 Repositories

| Repository | Arch Linux | Debian 12/13 | Ubuntu 22.04/24.04 | Windows 10 | Windows 11 | Dependency Conflicts / Blockers for Direct Core Import |
|---|---|---|---|---|---|---|
| `OpenUltron` | Partial (desktop mod is Win-only; core runs) | Partial (PEP 668 `.venv`, Python `3.11–3.13`) | Partial (Python `3.11–3.13`) | Yes (`ultron_desktop.py`, `.ps1`, `Start Ultron.cmd`) | Yes (Primary target; Edge app mode, UIA, tray, SAPI) | Conflicts with AGX: `requires >=3.11,<3.14` (AGX supports `3.10+`), Apache-2.0 §4 notices, drags `fastapi`, `uvicorn`, `datasets`, `openai`, `posthog`, `numpy`, React/Tauri/Rust |
| `OpenJarvis` | Yes (source + uv) | Yes | Yes | Partial (Python core; Rust PyO3 needs MSVC) | Partial | Heavy ML/eval dependencies (`datasets`, `transformers`, optional `openjarvis_rust`); Apache-2.0 |
| `PersonalJarvis` | Yes (Polkit) | Yes (Polkit) | Yes (Polkit) | Yes (UAC helper, Named Pipes, `build.bat`) | Yes (UAC helper, SDDL) | Requires custom cryptography wheel host + heavy locked stack; Apache-2.0 + `TRADEMARK.md` |
| `langgraph` | Yes | Yes | Yes | Yes | Yes | Requires `langchain-core`, `ormsgpack`, checkpoint adapters; unneeded when AGX `supervisor.py` has native DAG |
| `pydantic-ai` | Yes | Yes | Yes | Yes | Yes | Pulls `pydantic>=2`, `httpx`, `opentelemetry`, `griffe`; AGX keeps core HTTP/agent stdlib-only |
| `openai-agents-python` | Yes | Yes | Yes | Yes | Yes | Requires `openai>=3`, `pydantic>=2.12`, `griffe`; OpenAI-centric assumptions vs AGX 14-provider router |
| `litellm` | Yes | Yes | Yes | Yes | Yes | Massive tree (3,883 files), `openai`, `httpx`, `tiktoken`, `litellm/enterprise/` commercial license boundary |
| `mem0` | Yes (needs Qdrant/vector backend) | Yes | Yes | Yes | Yes | Requires `qdrant-client`, `pydantic`, `openai` and extra LLM calls per write; AGX SQLite FTS5 works zero-dep & offline |
| `OpenViking` | Container / Rust build | Container / Rust build | Container / Rust build | WSL2 / Docker mainly | WSL2 / Docker mainly | **AGPL-3.0 copyleft blocker** + C++/Rust CMake build chain |
| `livekit/agents` | Yes | Yes | Yes | Supported (`win32` AMD64) | Supported (`win32` AMD64) | Heavy WebRTC (`livekit-rtc`), proprietary `MODEL_LICENSE` weights; overkill for local mic/speaker assistant |
| `browser-use` | Yes (`>=3.11`) | Yes | Yes | Yes | Yes | Requires Python `>=3.11` (breaks AGX `3.10` CI leg) + PydanticAI/LLM couplings |
| `OpenHands` (`agent-canvas`) | Node 24 + `uvx` + Docker | Node 24 + `uvx` + `.deb`/AppImage | Node 24 + `uvx` + Docker | Single-container only; multi-container needs **WSL 2** | Single-container only; multi-container needs **WSL 2** | Dual Node `>=24` + Electron `45` stack; multi-container runtime explicitly unsupported natively on Windows (`README.windows.md`) |
| `goose` | Yes (documented) | Yes (`.deb`) | Yes | Yes (`goose.exe`, `wincred`, NSIS/Squirrel) | Yes | Rust `1.95` + Electron desktop stack; cannot embed directly inside pure-Python AGX |
| `langfuse` | Docker (PG + CH + Redis + S3) | Docker | Docker | Docker Desktop / WSL 2 (`native` Cargo uses Unix `libc`) | Docker Desktop / WSL 2 | **EE proprietary license (`ee/LICENSE`)** + 4 external stateful servers (Postgres, ClickHouse, Redis, MinIO) |
| `promptfoo` | Yes (Node 22/24+) | Yes | Yes | Yes (`win32` branches, `libsql-win32`) | Yes | Node/TypeScript runtime (`express`, `hono`, `@libsql/client`); zero direct Python import compatibility, optional CLI dev/CI check only |

---

## 2. Dependency Conflict & Footprint Conclusion

1. **Zero Wholesale Package Adoption Needed:** None of the 15 external packages should become a mandatory core Python dependency of AGX 4.0. Doing so would break AGX's Python `3.10+` stdlib-first core, offline zero-bloat guarantee, single-host Windows/Linux portability without Docker/Rust/Node, or MIT licensing purity.
2. **Optional Platform Dependencies Scoped Strictly to Extras & Adapters:**
   - **Windows 10/11 desktop & voice optional adapters:** `sounddevice`, `soundfile` (already in `scripts/setup-voice.sh`), `pillow` (already used in CLI/UI), optional `uiautomation` (Windows UIA), optional `pystray` (system tray, gracefully falls back to stdlib `tkinter` controls when absent), optional `comtypes` / `PowerShell` `SAPI.SpVoice` fallback.
   - **Linux & Cross-platform core:** Pure Python 3.10+ stdlib (`sqlite3`, `http.server`, `urllib`, `threading`, `subprocess`, `ctypes` Win32/POSIX).
3. **Security & Maintenance Risk Summary:**
   - **Rejected Licenses:** `OpenViking` (`AGPL-3.0`), `langfuse/ee/*` (`Langfuse Enterprise`), `livekit` weights (`MODEL_LICENSE`), `litellm/enterprise/*`.
   - **Supply-Chain Hardening Verified:** `OpenUltron`'s `pyproject.toml` retains unused dependencies (`datasets`, `posthog`); `PersonalJarvis` references a custom wheel server; `goose` flagged the necessity of OSV `MAL-*` package checking before spawning `npx`/`uvx` MCP commands (`mcpclient.py`).
