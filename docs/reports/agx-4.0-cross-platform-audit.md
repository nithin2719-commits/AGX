# AGX 4.0 Cross-Platform Compatibility Audit Baseline

**Target Repository / Sandbox:** `/home/nithin/agx-4.0-sandbox` (`development/agx-4.0` branched from `main` `1f3121c`)  
**Required Target Operating Systems:** Arch Linux, Debian Linux, Ubuntu Linux, Windows 10, Windows 11  
**Audit Date:** 2026-12-10

---

## 1. Executive Summary

Across all Python, shell, JavaScript, YAML, JSON, and systemd files in the AGX 3.1.1 baseline, there are **zero** `sys.platform`, `platform.system()`, or `os.name` runtime guards. AGX currently targets **Arch Linux + systemd --user + Hyprland + PipeWire + NVIDIA CUDA** with a split two-interpreter setup (system `/usr/bin/python3` for TUI vs `.venv/bin/python` for voice/Playwright).

- **Arch Linux:** Ready on Hyprland + systemd; fails or degrades on non-Hyprland DEs, Artix/non-systemd, and single-venv installs due to `agx` launcher ordering.
- **Debian Linux (12/13):** Core works inside a virtualenv, but `install.sh` suggests `pip install --user` (fails under PEP 668), `agx` bypasses `.venv`, and PulseAudio/apt package mappings are absent.
- **Ubuntu Linux (22.04/24.04 LTS):** CI-verified on `ubuntu-latest`, but desktop installs encounter PEP 668, Snap Chromium issues, GNOME Wayland (`hyprctl`/`grim` absent), and PulseAudio (22.04) vs PipeWire (24.04) differences.
- **Windows 10 & Windows 11:** **Not functional at baseline** — crashes immediately on imports/core flows (`fcntl`, `pwd`, `os.getuid`, `os.uname`, `os.getloadavg`, `os.statvfs`, `os.killpg`, `preexec_fn`, `["bash", "-c", ...]`, hardcoded `/tmp`, `.so` CUDA preload, `pw-record`).

---

## 2. Verified OS-Specific APIs & Blockers

| Area | Exact Baseline Symbols / Paths | Linux (Arch / Debian / Ubuntu) Impact | Windows 10 / 11 Failure Mode | Required AGX 4.0 Platform Adapter |
|---|---|---|---|---|
| **File Locking** | `routines.py:24,400`, `watchers.py:16,320`, `tgbot.py:30,843`, `wabot.py:28,1386` (`import fcntl`, `fcntl.flock`) | Works across Linux | Hard `ModuleNotFoundError` at import time (disables routines, watchers, Telegram, WhatsApp, and `agent.computer` screenshot import chain) | `platforms/locks`: `fcntl.flock` on POSIX, `msvcrt.locking` / Win32 `LockFileEx` on Windows |
| **User / Host / Metrics** | `dashboard.py:135` (`import pwd`, `os.getuid`), `wabot.py:1163` (`os.getuid`), `workspace.py:1044` (`os.uname`), `hud.py:310-315` (`os.getloadavg`), `wabot.py:210-222` (`os.statvfs`) | Linux `/proc` & `/sys` assumed (`workspace.py`, `hud.py`, `wabot.py`); misses non-Linux metrics cleanly only if `psutil` installed | Hard `ModuleNotFoundError` (`pwd`) and `AttributeError` (`getuid`, `uname`, `getloadavg`, `statvfs`) | `platforms/system`: `getpass.getuser()`, `platform.node()`, `shutil.disk_usage()`, `psutil`/Win32 `GetSystemTimes` + WMI telemetry |
| **Sockets & Bind** | `dashboard.py:1277,1290` (`errno == 98`, `allow_reuse_address = True`) | `EADDRINUSE` is `98` on Linux | `WSAEADDRINUSE` is `10048`; `SO_REUSEADDR` on Windows allows port hijacking without `SO_EXCLUSIVEADDRUSE` | Use `errno.EADDRINUSE`; set `SO_EXCLUSIVEADDRUSE` on Windows sockets |
| **Subprocess & Process Trees** | `agent.py:978-989` (`["bash", "-c", ...]`, `os.killpg`, `SIGKILL`), `providers.py:1477`, `browser.py:206-215,266,299-310` (`preexec_fn`, `libc.so.6 prctl`), `agx.py:3038,1734` (`os.execv("/bin/bash")`, `os.execvpe`) | Requires `bash` | Crashes with `ValueError` (`preexec_fn`), `AttributeError` (`killpg`, `SIGKILL`), `FileNotFoundError` (`bash`) | `platforms/process`: Win32 Job Objects (`KILL_ON_JOB_CLOSE`), `CREATE_NEW_PROCESS_GROUP`, PowerShell/`cmd.exe` command runner, pure-Python launcher |
| **Sandboxing & Compilation** | `agent.py:969-976,1152-1225,2285` (`bwrap`, `--symlink usr/lib /lib`, `./main`) | Works on Arch/Ubuntu (`usrmerge`); separate `/lib` layouts risk mount issues; requires `bubblewrap` package | No `bwrap`; `./main` fails vs `main.exe`; `run_code` strips itself | `platforms/sandbox`: hardened Linux `bwrap` (detect real dirs vs symlinks); Windows isolated temp/Job Object/clean-env runner (explicitly marked `sandboxed: False`) + optional Docker/WSL2 backend + `.exe` targets |
| **Paths, ACLs & Drives** | `hud.py:20` (`/tmp/agx_voice_state`), `agent.py:645-648` (`os.path.commonpath`), `0o600` chmods, `mcp-catalog.json` & `systemd/*` (`/home/nithin/...`), `browser.py:469` | Hardcoded dev paths in `mcp-catalog.json`, `systemd/`, `scripts/agx_hud_win.py`, `graph/memory.py` | Cross-drive `commonpath` throws `ValueError`; `/tmp` fails; `0o600` doesn't restrict NTFS ACLs; browser Chrome/Edge paths missed | `core/paths`: `platformdirs`-equivalent stdlib resolution (`XDG_*` vs `%LOCALAPPDATA%`/`%APPDATA%`, `tempfile.gettempdir()`); drive-safe `safe_path`; `icacls` Win32 ACLs; Win32 Chrome/Edge/Brave binary discovery |
| **Audio & Voice Hardware** | `voice.py:805,806,984-1017,2174-2187` (`pw-record`, `arecord`, `ffmpeg -f pulse`, `mpv`, `ffplay`, `paplay`, `aplay`) | Ubuntu 22.04 / minimal Debian may lack `pw-record`/`mpv`; `arecord`/`paplay` needed | Fails on stock Windows (`ffmpeg -f pulse` invalid; `winsound` / `sounddevice` / `dshow` not wired) | `platforms/audio`: Linux PipeWire/Pulse/ALSA backend; Windows `sounddevice`/`winsound`/`ffmpeg -f dshow`/`ffplay.exe` backend |
| **GPU / CUDA Discovery** | `providers.py:1609` (`nvidia-smi`), `voice.py:1079-1104` (`.venv/lib/python*/site-packages`, `nvidia/cublas/lib/libcublas*.so.12`, `RTLD_GLOBAL`) | Works in `.venv` on Linux; misses system `dist-packages` on Debian/Ubuntu | `.venv/Lib/site-packages`, DLLs under `nvidia/*/bin/*.dll` (`cublas64_12.dll`), needs `os.add_dll_directory()` + `PATH` | `platforms/gpu`: OS-aware CUDA lib/DLL discovery (`lib/*.so*` + `os.add_dll_directory` on `win32` `bin/*.dll`) + clean CPU `int8` fallback |
| **Desktop / WM / Clipboard / Alerts** | `hyprctl`, `wtype`, `wl-copy`/`wl-paste`, `grim`, `loginctl`, `systemctl suspend`, `wpctl`, `brightnessctl`, `playerctl`, `nmcli`, `xdg-open`, `notify-send` | Fails on GNOME/KDE/X11/non-systemd unless fallback added (`xclip`, `scrot`, `pactl`, `xdotool`) | All fail on Windows 10/11 | `platforms/desktop`: Hyprland/Wayland/X11 adapters on Linux; Win32 UI Automation / `PIL.ImageGrab` / `clip.exe` / PowerShell Toast / `webbrowser.open()` on Windows |
| **Installer & Services** | `install.sh`, `agx` bash script, `systemd/*.service` | Arch/Debian/Ubuntu PEP 668 fails `pip install --user`; `agx` prefers `/usr/bin/python3` over `.venv`; `systemd` fails in containers/WSL/non-systemd | Cannot run `install.sh` or `agx` bash script; no Windows service/Task Scheduler | `pyproject.toml`, `installers/{arch,debian,ubuntu,windows}/` (`install.ps1`, `setup.ps1`, `update.ps1`, `uninstall.ps1`, `diagnose.ps1`, `requirements-check.ps1`), pure-Python `agx` entrypoint |

---

## 3. Target OS Specific Findings

1. **Arch Linux**: Native target (`pacman` packages `python-rich`, `python-prompt_toolkit`, `python-pillow`, `bubblewrap`, `ripgrep`, `mpv`, `pipewire`, `chromium`). Gaps: non-systemd startup fallback, non-Hyprland X11/Wayland desktop adapter, single-interpreter `.venv` precedence in `agx`, and configurable paths removing `/home/nithin/...`.
2. **Debian Linux (12/13)**: PEP 668 blocks `--user` pip installs; minimal images lack `python3-venv`, `bubblewrap`, `ripgrep`, `ffmpeg`/`mpv`; Debian uses PulseAudio (`parecord`/`pactl`) or PipeWire depending on release/DE; `apt` dependency list and reproducible container install script required.
3. **Ubuntu Linux (22.04/24.04 LTS)**: PEP 668 on 24.04; Snap-packaged `chromium` sandboxing conflicts noted in `browser.py:238` (needs Playwright Chromium or `.deb` Chrome discovery); PulseAudio (22.04) vs PipeWire (24.04); GNOME Wayland lacks `zwlr_screencopy` (`grim`).
4. **Windows 10 & Windows 11**: Zero WSL requirement allowed for core AGX. Requires full native Python package install via `installers/windows/*.ps1`, Windows Terminal UTF-8 / VT ANSI support in `agxui.py`, Win32 Job Objects, `msvcrt`/Win32 locking, NTFS user-only ACLs, `sounddevice`/`winsound` voice I/O, CUDA DLL directory registration (`bin/*.dll`), Win32 UI Automation + tray/floating orb desktop companion, and clean OS guards in POSIX-only tests.
5. **CI Matrix Gap (`.github/workflows/ci.yml`)**: Currently tests only `ubuntu-latest` without optional dependencies or container/Windows jobs. AGX 4.0 CI must run Linux (`ubuntu-latest` + Arch/Debian container checks where supported) and `windows-latest` explicitly distinguishing tested OSes from runner limits.
