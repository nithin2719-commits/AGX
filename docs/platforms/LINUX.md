# AGX on Linux (Shared Guide)

AGX supports **Arch Linux**, **Debian**, and **Ubuntu** through platform-aware adapters under `src/agx_env/platforms/`:
- **Process Management (`agx_env/platforms/process.py`)**: Uses POSIX process groups (`start_new_session=True`, `os.killpg`) and `agx_env/core/locks.py` (`fcntl.flock` + PID liveness checks).
- **Command Sandboxing (`agx_env/platforms/sandbox.py`)**: Uses `bwrap` (`--unshare-user --unshare-pid --unshare-net`) when present; falls back cleanly to isolated working directories with `sandboxed: False` accurately reported when namespaces are disabled (e.g., restricted unprivileged containers).
- **Audio (`agx_env/platforms/audio.py`)**: Detects `pw-record`, `arecord`, `parecord`, `ffmpeg`, `mpv`, `ffplay`, `paplay`, and `espeak-ng`/`espeak`.
- **Desktop (`agx_env/platforms/desktop.py`)**: Supports Hyprland, Wayland (`wl-copy`/`wl-paste`/`grim`), X11 (`xclip`/`scrot`), `notify-send`, and browser launch via `webbrowser.open()`.
- **Non-Systemd Containers**: `./agx up`, `./agx down`, and `./agx restart` detect `/run/systemd/system` and switch cleanly to `$AGX_STATE_DIR/dashboard.pid` background process supervision inside Docker/Podman/chroot setups.

See distro-specific guides:
- [Arch Linux](ARCH.md)
- [Debian](DEBIAN.md)
- [Ubuntu](UBUNTU.md)
