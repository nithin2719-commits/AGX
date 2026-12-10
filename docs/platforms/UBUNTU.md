# AGX 4.0 on Ubuntu Linux

## Supported Releases
- **Ubuntu 22.04 LTS (Jammy)** and **Ubuntu 24.04 LTS (Noble)**+.

## System Dependencies
`installers/ubuntu/requirements-ubuntu.txt`:
```bash
sudo apt-get update
sudo apt-get install -y --no-install-recommends \
  python3 python3-venv python3-dev build-essential sqlite3 \
  bubblewrap ffmpeg pulseaudio-utils alsa-utils libsndfile1 libportaudio2
```
For browser automation, install Chromium/Chrome (`sudo apt-get install -y chromium-browser` or `.venv/bin/playwright install chromium`).

## Setup
```bash
bash installers/ubuntu/install.sh
# With voice / browser / desktop HUD extras:
bash installers/ubuntu/install.sh --with-voice --with-browser --with-desktop
```

## Service & Audio Notes
- Prioritizes `.venv/bin/python3` in `./agx` to avoid Ubuntu 24.04 PEP 668 errors.
- Supports both systemd user sessions (`systemctl --user`) and container/headless non-systemd mode transparently.
- PipeWire/PulseAudio (`pw-record` / `arecord` / `ffmpeg`) are detected automatically by `agx_env/platforms/audio.py`.
