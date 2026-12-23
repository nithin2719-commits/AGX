# AGX on Ubuntu Linux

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

## Sandboxes on Ubuntu 24.04 and newer
Ubuntu does not let ordinary programs start sandboxes any more, and that includes bubblewrap, which AGX runs code and CTF challenges
in. Allow it once, with the profile that Ubuntu ships for it:
```bash
sudo apt install apparmor-profiles
sudo install -m 644 /usr/share/apparmor/extra-profiles/bwrap-userns-restrict /etc/apparmor.d/
sudo apparmor_parser -r /etc/apparmor.d/bwrap-userns-restrict
agx demo             # makes a small challenge and solves it, when everything works
```
`install.sh` and `agx ctf setup --check` say whether this is needed. Tried on Ubuntu 24.04.5; Ubuntu 22.04 does not need it.

## Service & Audio Notes
- Prioritizes `.venv/bin/python3` in `./agx` to avoid Ubuntu 24.04 PEP 668 errors.
- Supports both systemd user sessions (`systemctl --user`) and container/headless non-systemd mode transparently.
- PipeWire/PulseAudio (`pw-record` / `arecord` / `ffmpeg`) are detected automatically by `agx_env/platforms/audio.py`.
