# Installing AGX 4.0

AGX 4.0 provides dedicated, data-preserving installers across all five supported desktop/server platforms without overwriting existing user `config.env` or `state/` databases.

## Core Requirements
- **Python**: `>= 3.10` (`python-venv` / standard library `venv`)
- **Required runtime packages**: `rich >= 13.7`, `prompt-toolkit >= 3.0` (`requirements.txt`)
- **Optional subsystems** (`requirements-optional.txt`):
  - **Voice (STT/TTS)**: `faster-whisper`, `kokoro-onnx`, `soundfile`, `sounddevice` (`--with-voice` / `-WithVoice`)
  - **Browser Automation**: `playwright`, `pillow` (`--with-browser` / `-WithBrowser`)
  - **Desktop Companion HUD**: `pillow`, `pystray`, plus `uiautomation` on Windows 10/11 (`--with-desktop` / `-WithDesktop`)
  - **Vector Search**: `chromadb`
- **Local LLM Engine (optional)**: [Ollama](https://ollama.com/) — AGX 4.0 never auto-downloads large weights without user action.

## Quick Start by Operating System

| Platform | Command | Guide |
|---|---|---|
| **Arch Linux** | `bash installers/arch/install.sh` | [ARCH.md](ARCH.md) |
| **Debian 12 / 13** | `bash installers/debian/install.sh` | [DEBIAN.md](DEBIAN.md) |
| **Ubuntu 22.04 / 24.04+** | `bash installers/ubuntu/install.sh` | [UBUNTU.md](UBUNTU.md) |
| **Windows 10 / 11** | `.\installers\windows\setup.ps1` | [WINDOWS.md](WINDOWS.md) |

## Verification After Install
```bash
./agx --version
./agx diagnose
```
On Windows PowerShell / CMD:
```powershell
.\installers\windows\agx.cmd --version
.\installers\windows\diagnose.ps1
```

## Safe Upgrades & Rollback
All installers preserve `config.env`, `settings.json`, and `state/memory_os.db`. Before upgrading major versions, back up your memory DB using `python -c "import memory_os; print(memory_os.backup_memory())"` (or run `.\installers\windows\update.ps1` on Windows, which automatically backs up to `state/backups/`).
