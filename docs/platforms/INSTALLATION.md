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

## Installing from a wheel (pip)

The installers above set up the full environment: systemd units or the process launcher, the crew shell scripts, and the optional voice, browser and desktop extras. If you only need the `agx` CLI and the web dashboard, a wheel is enough:

```bash
python -m venv ~/.venvs/agx && . ~/.venvs/agx/bin/activate     # Windows: ~\.venvs\agx\Scripts\Activate.ps1
pip install agx-4.0.0-py3-none-any.whl                          # or the .tar.gz source distribution
agx --version
agx up            # starts the dashboard on http://127.0.0.1:8765 (AGX_PORT changes the port)
agx status
agx down
```

What a pip install contains, and where it keeps its files:

| | Location |
|---|---|
| Code, and the dashboard UI (`agx_env/web/`: `index.html`, `login.html`, `app.css`, `app.js`) | the venv's `site-packages` |
| Runtime state (token, PID file, databases) | `~/.local/share/agx/state` (`%LOCALAPPDATA%\AGX\state` on Windows); `AGX_STATE_DIR` overrides |
| Settings, logs, project list | `~/.local/share/agx` (`%LOCALAPPDATA%\AGX`); `AGX_DATA_DIR` overrides |

Nothing is written into `site-packages`. If the dashboard cannot find its UI files, `agx up` fails and the page answers 503, both naming the folders it searched and the fix: reinstall with `pip install --force-reinstall`, or set `AGX_WEB_DIR` to a folder holding the four files. The API keeps working in the meantime.

A pip install does **not** include the crew shell scripts (`stop.sh`, `add-project.sh`, ...), systemd units or the optional extras. The dashboard says so when you use those controls. Use a checkout and its installer for them.

Verified on Linux: a wheel on Python 3.10 and the sdist on Python 3.14, each in a clean virtual environment. The pip install has not yet been run on Windows.

See [docs/PACKAGING.md](../PACKAGING.md) for how the packages are built and verified.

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
