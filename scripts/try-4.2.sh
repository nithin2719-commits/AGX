#!/usr/bin/env bash
# Try AGX 4.2 next to your installed AGX without touching it.
#   web:  this script, then open http://127.0.0.1:8811 and press the voice button (the dotted sphere next to the mic)
#   TUI:  ~/agx-4.1-sandbox/agx, then type /voice
# The web preview runs on port 8811 with a throwaway home and state and local models only (Ollama), so it
# cannot start a second Telegram bot or run your routines twice. Your installed AGX on port 8765 keeps running.
set -e
cd "$(dirname "$(readlink -f "$0")")/.."
port=${AGX_PORT:-8811}
[ "$port" = 8765 ] && { echo "8765 is your installed AGX; pick another port"; exit 1; }
py="$HOME/agent-team/.venv/bin/python"          # it has the speech libraries (faster-whisper, kokoro)
[ -x "$py" ] || py=python3
run=$(mktemp -d "${TMPDIR:-/tmp}/agx42-try.XXXX")
mkdir -p "$run/home" "$run/state"
echo "AGX 4.2 preview: http://127.0.0.1:$port   (ctrl+c stops it; your installed AGX is untouched)"
exec env HOME="$run/home" AGX_STATE_DIR="$run/state" AGX_PORT="$port" AGX_OFFLINE=1 \
  AGX_MODELS_DIR="$HOME/.local/share/agx/models" PYTHONDONTWRITEBYTECODE=1 "$py" src/dashboard.py
