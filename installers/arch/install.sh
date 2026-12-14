#!/usr/bin/env bash
# AGX 4.0 Installer for Arch Linux (safe, idempotent, preserves existing user data/configs)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
WITH_VOICE=0
WITH_BROWSER=0
WITH_DESKTOP=0
INSTALL_SYSTEM=0
YES=0
ALLOW_AUR=0

usage() {
  cat <<'EOF'
Usage: installers/arch/install.sh [options]
  --with-voice       Install optional voice Python deps (faster-whisper, kokoro-onnx, sounddevice)
  --with-browser     Install optional Playwright Python package
  --with-desktop     Install optional desktop tray/pillow helpers
  --install-system   Run pacman -S --needed for missing core/optional Arch packages (prompts unless --yes)
  --yes              Non-interactive confirmation for system packages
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
    --allow-aur) ALLOW_AUR=1 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage; exit 2 ;;
  esac
  shift
done

echo "[agx-arch] Inspecting Arch Linux environment..."
if [ -r /etc/os-release ]; then
  . /etc/os-release
  echo "[agx-arch] OS: ${PRETTY_NAME:-Arch Linux} (ID=${ID:-unknown})"
fi

command -v python3 >/dev/null 2>&1 || { echo "[agx-arch] python3 is required (sudo pacman -S python)" >&2; exit 1; }
py_ver=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' || {
  echo "[agx-arch] Python >= 3.10 required (found $py_ver)" >&2; exit 1;
}

PKGS=(python python-pip sqlite bubblewrap ffmpeg alsa-utils)
MISSING=()
if command -v pacman >/dev/null 2>&1; then
  for pkg in "${PKGS[@]}"; do
    pacman -Qi "$pkg" >/dev/null 2>&1 || MISSING+=("$pkg")
  done
  if [ ${#MISSING[@]} -gt 0 ]; then
    echo "[agx-arch] Missing recommended Arch packages: ${MISSING[*]}"
    if [ "$INSTALL_SYSTEM" -eq 1 ]; then
      if [ "$YES" -eq 1 ]; then
        sudo pacman -S --needed --noconfirm "${MISSING[@]}"
      else
        sudo pacman -S --needed "${MISSING[@]}"
      fi
    else
      echo "[agx-arch] Install manually if needed: sudo pacman -S --needed ${MISSING[*]}"
    fi
  fi
fi

if [ "$ALLOW_AUR" -eq 1 ]; then
  echo "[agx-arch] Note: AUR packages are never auto-installed without manual review (check PKGBUILD first)."
fi

VENV="$ROOT/.venv"
if [ ! -d "$VENV" ]; then
  echo "[agx-arch] Creating virtual environment at $VENV"
  python3 -m venv "$VENV"
fi

"$VENV/bin/python" -m pip install --upgrade pip >/dev/null 2>&1 || true
echo "[agx-arch] Installing core Python dependencies into $VENV..."
"$VENV/bin/pip" install -r "$ROOT/requirements.txt"

if [ "$WITH_VOICE" -eq 1 ]; then "$VENV/bin/pip" install faster-whisper kokoro-onnx soundfile sounddevice; fi
if [ "$WITH_BROWSER" -eq 1 ]; then "$VENV/bin/pip" install playwright pillow; fi
if [ "$WITH_DESKTOP" -eq 1 ]; then "$VENV/bin/pip" install pillow pystray; fi

# Preserve existing config.env and state/
STATE_DIR="${AGX_STATE_DIR:-$ROOT/state}"
mkdir -p "$STATE_DIR"
if [ ! -f "$ROOT/config.env" ]; then
  umask 077
  : > "$ROOT/config.env"
  chmod 600 "$ROOT/config.env"
  echo "[agx-arch] Initialized private $ROOT/config.env (0600)"
else
  echo "[agx-arch] Preserving existing $ROOT/config.env"
fi

echo "[agx-arch] Probing GPU / CUDA / CPU fallback..."
if command -v nvidia-smi >/dev/null 2>&1; then
  nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader || true
else
  echo "[agx-arch] No nvidia-smi detected; AGX will run on CPU fallback."
fi

if [ -d /run/systemd/system ]; then
  echo "[agx-arch] systemd detected. Start dashboard anytime via: $ROOT/agx up"
else
  echo "[agx-arch] systemd not active in this environment; $ROOT/agx up uses supervised process mode."
fi

AGX_STATE_DIR="$STATE_DIR" "$VENV/bin/python" "$ROOT/agx.py" diagnose >/dev/null
echo "[agx-arch] AGX 4.0 Arch installation verified cleanly."
echo "[agx-arch] Rollback guidance: backup $STATE_DIR before pulling new releases; restore with memory_os.restore_memory()."
