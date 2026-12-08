#!/usr/bin/env bash
# Reproducible AGX 3.1 voice stack installer & warmup wrapper.
set -euo pipefail
DIR="$(cd "$(dirname "$0")/.." && pwd)"
PY="$DIR/.venv/bin/python"
[ -x "$PY" ] || PY="$(command -v python3)"

if command -v uv >/dev/null 2>&1 && [ -x "$DIR/.venv/bin/python" ]; then
  uv pip install --python "$DIR/.venv/bin/python" faster-whisper kokoro-onnx soundfile nvidia-cublas-cu12 >/dev/null 2>&1 || true
fi

exec "$PY" "$DIR/scripts/install_voice_models.py" "${@:---download --warmup}"
