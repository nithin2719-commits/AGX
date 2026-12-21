#!/usr/bin/env bash
# Set up voice: the Python packages, the speech models, and a self-test.
#   bash scripts/setup-voice.sh                 speech to text (Whisper) and a voice (Kokoro)
#   bash scripts/setup-voice.sh --gpu-speech    the voice on an NVIDIA card as well (about 250 MB more)
#   bash scripts/setup-voice.sh --check         what is here and what is missing
set -euo pipefail
DIR="$(cd "$(dirname "$0")/.." && pwd)"
PY="$DIR/.venv/bin/python"
PKGS=(faster-whisper kokoro-onnx soundfile av huggingface-hub)

if [ "${AGX_OFFLINE:-0}" != "1" ] && ! printf '%s ' "$@" | grep -qE '(--check|--warmup|--offline|--uninstall)'; then
  command -v nvidia-smi >/dev/null 2>&1 && PKGS+=(nvidia-cublas-cu12 nvidia-cuda-nvrtc-cu12)
  if [ ! -x "$PY" ]; then                       # the launcher prefers .venv, so it needs the terminal's packages too
    python3 -m venv "$DIR/.venv" || { echo "python3 -m venv failed (Debian and Ubuntu: sudo apt install python3-venv)" >&2; exit 1; }
  fi
  if command -v uv >/dev/null 2>&1; then
    uv pip install --python "$PY" -r "$DIR/requirements.txt" pillow "${PKGS[@]}"
  else
    "$PY" -m pip install -q --disable-pip-version-check -r "$DIR/requirements.txt" pillow "${PKGS[@]}"
  fi
fi
[ -x "$PY" ] || PY="$(command -v python3)"

# extra options are added to the usual ones; --check and the like stand alone
if [ $# -eq 0 ]; then
  set -- --download --warmup
elif [ "$*" = "--gpu-speech" ]; then
  set -- --download --warmup --gpu-speech
fi
exec "$PY" "$DIR/scripts/install_voice_models.py" "$@"
