# AGX 4.0 on Debian GNU/Linux

## Supported Releases
- **Debian 12 (Bookworm)** and **Debian 13 (Trixie)** (Python >= 3.10). Debian 11 (Bullseye) ships Python 3.9 and requires an upgraded Python runtime.

## System Dependencies (Debian Apt Package Names)
`installers/debian/requirements-debian.txt`:
```bash
sudo apt-get update
sudo apt-get install -y --no-install-recommends \
  python3 python3-venv python3-dev build-essential sqlite3 \
  bubblewrap ffmpeg alsa-utils libsndfile1 libportaudio2 chromium
```

## Setup (PEP 668 Safe)
Debian 12+ enforces PEP 668 (`externally-managed-environment`) on `/usr/bin/python3`. The AGX 4.0 installer and the unified `./agx` launcher both prioritize `.venv/bin/python3` cleanly:
```bash
bash installers/debian/install.sh
# Optional components:
bash installers/debian/install.sh --with-voice --with-browser --with-desktop
```

## Usrmerge & Bubblewrap Notes
`agx_env/platforms/sandbox.py` inspects host `/lib`, `/lib64`, `/bin`, `/sbin` symlink status before constructing `bwrap` arguments so both merged-`/usr` (Debian 12+) and unmerged layouts run without mount errors.
