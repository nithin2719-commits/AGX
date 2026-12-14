#!/usr/bin/env bash
# AGX 4.0 Installer for Debian GNU/Linux (PEP 668 venv-isolated, preserves existing user data)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
WITH_VOICE=0
WITH_BROWSER=0
WITH_DESKTOP=0
INSTALL_SYSTEM=0
YES=0

usage() {
  cat <<'EOF'
Usage: installers/debian/install.sh [options]
  --with-voice       Install optional voice deps (faster-whisper, kokoro-onnx, soundfile, sounddevice)
  --with-browser     Install optional Playwright Python package
  --with-desktop     Install optional desktop tray/pillow helpers
  --install-system   Install missing Debian apt packages cleanly
  --yes              Pass -y to apt-get
  --help             Show this help
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --with-voice) WITH_VOICE=1 ;;
    --with-browser) WITH_BROWSER=1 ;;
    --with-desktop) WITH_DESKTOP=1 ;;
    --install-system) INSTALL_SYSTEM=1 ;;
    --yes) YES=1 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage; exit 2 ;;
  esac
  shift
done

if [ -r /etc/os-release ]; then
  . /etc/os-release
  echo "[agx-debian] Detected: ${PRETTY_NAME:-Debian} (VERSION_ID=${VERSION_ID:-?})"
fi

command -v python3 >/dev/null 2>&1 || { echo "[agx-debian] python3 missing (apt-get install python3 python3-venv)" >&2; exit 1; }
python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' || {
  echo "[agx-debian] Python >= 3.10 required (Debian 11 Bullseye ships 3.9; Debian 12+ Bookworm ships >= 3.11)." >&2
  exit 1
}

DEBIAN_PKGS=(python3-venv python3-dev build-essential sqlite3 bubblewrap ffmpeg alsa-utils libsndfile1 libportaudio2)
if command -v dpkg >/dev/null 2>&1 && command -v apt-get >/dev/null 2>&1; then
  MISSING=()
  for p in "${DEBIAN_PKGS[@]}"; do
    dpkg -s "$p" >/dev/null 2>&1 || MISSING+=("$p")
  done
  if [ ${#MISSING[@]} -gt 0 ]; then
    echo "[agx-debian] Missing apt packages: ${MISSING[*]}"
    if [ "$INSTALL_SYSTEM" -eq 1 ]; then
      apt_prefix=""
      [ "$(id -u)" -ne 0 ] && command -v sudo >/dev/null 2>&1 && apt_prefix="sudo"
      $apt_prefix apt-get update
      if [ "$YES" -eq 1 ]; then
        $apt_prefix apt-get install -y --no-install-recommends "${MISSING[@]}"
      else
        $apt_prefix apt-get install --no-install-recommends "${MISSING[@]}"
      fi
    else
      echo "[agx-debian] Run: sudo apt-get install -y --no-install-recommends ${MISSING[*]}"
    fi
  fi
fi

# Always use isolated .venv so Debian PEP 668 externally-managed-environment is respected cleanly.
VENV="$ROOT/.venv"
if [ ! -d "$VENV" ]; then
  echo "[agx-debian] Creating PEP-668-safe .venv at $VENV"
  python3 -m venv "$VENV"
fi

"$VENV/bin/python" -m pip install --upgrade pip >/dev/null 2>&1 || true
"$VENV/bin/pip" install -r "$ROOT/requirements.txt"

if [ "$WITH_VOICE" -eq 1 ]; then "$VENV/bin/pip" install faster-whisper kokoro-onnx soundfile sounddevice; fi
if [ "$WITH_BROWSER" -eq 1 ]; then "$VENV/bin/pip" install playwright pillow; fi
if [ "$WITH_DESKTOP" -eq 1 ]; then "$VENV/bin/pip" install pillow pystray; fi

STATE_DIR="${AGX_STATE_DIR:-$ROOT/state}"
mkdir -p "$STATE_DIR"
if [ ! -f "$ROOT/config.env" ]; then
  umask 077
  : > "$ROOT/config.env"
  chmod 600 "$ROOT/config.env"
fi

if command -v nvidia-smi >/dev/null 2>&1; then
  echo "[agx-debian] NVIDIA GPU detected:"
  nvidia-smi --query-gpu=name,driver_version --format=csv,noheader || true
else
  echo "[agx-debian] Running with CPU fallback (no nvidia-smi)."
fi

AGX_STATE_DIR="$STATE_DIR" "$VENV/bin/python" "$ROOT/agx.py" diagnose >/dev/null
echo "[agx-debian] AGX 4.0 Debian setup verified. Launch with: $ROOT/agx up"
