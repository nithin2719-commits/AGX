# AGX 4.0 on Windows 10 & Windows 11

AGX 4.0 runs **natively on Windows 10 and Windows 11** without requiring WSL. (WSL may optionally be used by developers inside Linux workflows, but core AGX AI reasoning, coding tools, memory, dashboard, TUI, voice, browser automation, and the floating desktop orb run natively on Win32.)

## Installer Suite (`installers/windows/`)
| Script | Purpose |
|---|---|
| `requirements-check.ps1` | Probes Windows 10/11 build, arch, Python >= 3.10, RAM, disk, NVIDIA GPU, CUDA runtime (`nvcuda.dll`), microphones, Chrome/Edge, and Ollama |
| `setup.ps1` | Guided setup wizard running `install.ps1` + showing quick launch commands |
| `install.ps1` | Creates `.venv`, installs `requirements.txt` (+ optional `-WithVoice`, `-WithBrowser`, `-WithDesktop`, `-CreateShortcut`), initializes state DB, preserves `config.env` |
| `update.ps1` | Creates timestamped backup of `config.env`, `settings.json`, and `memory_os.db` inside `state/backups/` before updating |
| `uninstall.ps1` | Stops AGX processes cleanly; preserves user data by default (`-PurgeUserData` requires explicit confirmation) |
| `diagnose.ps1` | Emits host readiness JSON + `agx.py diagnose` telemetry |
| `agx.cmd` / `agx.ps1` | User-friendly CMD & PowerShell CLI launchers prioritizing `.venv\Scripts\python.exe` |

## Windows Runtime Architecture
- **Process & Lifecycle**: Uses `CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP`, `taskkill /F /T`, `Win32JobObject` (`CreateJobObjectW`), `msvcrt.locking` file locks, and `OpenProcess` PID checks. Never calls `fork`, `os.killpg`, `import pwd`, or `fcntl`.
- **Terminal**: Configures UTF-8 stdout/stderr and Windows Terminal `ENABLE_VIRTUAL_TERMINAL_PROCESSING` cleanly in `agxui.py`.
- **Desktop Companion & Orb**: `scripts/agx_hud_win.py` + `agx_env/platforms/windows_uia.py` provide single-instance mutex (`CreateMutexW`), virtual-screen DPI coordinate clamping (`GetSystemMetrics(76..79)`), protected self-PID checks, password-field keystroke refusal (`IsPassword`), `SendInput` Unicode typing, Start Menu `.lnk` discovery, and optional `pystray` tray integration.
- **Audio & Voice**: `sounddevice` (excluding MME virtual mic noise), `winsound` playback, Windows SAPI fallback (`System.Speech`), and `os.add_dll_directory()` CUDA DLL discovery under `.venv/Lib/site-packages/nvidia/*/bin`.
- **Sandboxing Honesty**: Bubblewrap (`bwrap`) is Linux-only; on Windows `run_command` executes in an isolated workspace directory via `Win32JobObject` and reports `"sandboxed": false` honestly.

## Known Windows Runner Status
Bare-metal Windows 10/11 desktop hardware tests (interactive GUI orb, physical microphone WASAPI, UIA window focus) cannot be executed on a Linux host without a Windows VM/runner; CI validates Windows scripts and Python runtime checks on `windows-latest` via `.github/workflows/ci.yml`.
