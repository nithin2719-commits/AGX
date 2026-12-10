# AGX 4.0 on Arch Linux

## System Dependencies
Recommended `pacman` packages (`installers/arch/requirements-arch.txt`):
```bash
sudo pacman -S --needed python python-pip sqlite bubblewrap chromium ffmpeg alsa-utils pipewire-alsa
```
*Optional local inference / AUR*: Install `ollama` (or `ollama-cuda`) via official Arch repositories or review AUR `PKGBUILD` files manually before installing — AGX installers never invoke AUR helpers automatically.

## Setup
```bash
bash installers/arch/install.sh
# Optional flags:
bash installers/arch/install.sh --with-voice --with-browser --with-desktop
```

## Runtime & Service Behavior
- **Virtual Environment**: Uses `.venv/` isolating Python dependencies cleanly from Arch system Python.
- **Process / Service Management**: When `/run/systemd/system` is active and `agent-*.service` units are enabled, `./agx up|down|restart` delegates to `systemctl --user`. Inside containers or non-systemd setups, `./agx up|down|restart` manages an isolated background `dashboard.py` PID file safely inside `$AGX_STATE_DIR/dashboard.pid`.
- **Sandboxing**: `agent.py` and `agx_env/platforms/sandbox.py` use `bwrap` (`bubblewrap`) for `--unshare-net` isolated command execution when available.
- **NVIDIA / Hybrid GPU**: Detected automatically via `nvidia-smi`; CUDA libraries under `.venv/lib/python*/site-packages/nvidia/*/lib/` are preloaded with `RTLD_GLOBAL`. Falls back to CPU cleanly when unavailable.
