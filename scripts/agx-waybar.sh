#!/usr/bin/env bash
# Waybar custom module + toggle launcher for AGX Jarvis Voice HUD.
# Click (with argument "toggle") starts/stops `agx voice --auto`; otherwise prints Waybar JSON.
STATE_FILE="${AGX_HUD_STATE_FILE:-/tmp/agx_voice_state}"
AGX_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PATTERN='^([^ ]*/)?python[0-9.]*[[:space:]]+([^ ]*/)?(agx\.py|voice\.py)[[:space:]]+.*voice([[:space:]]|$)'

voice_pids() { pgrep -f "$PATTERN" 2>/dev/null; }

if [ "${1:-}" = "toggle" ]; then
    pids=$(voice_pids)
    if [ -n "$pids" ]; then
        kill $pids 2>/dev/null || true
        sleep 0.5
        echo "offline" > "$STATE_FILE"
    else
        echo "starting" > "$STATE_FILE"
        nohup "$AGX_DIR/.venv/bin/python" "$AGX_DIR/agx.py" voice --auto --wake >/tmp/agx_voice.log 2>&1 &
    fi
    exit 0
fi

if [ -z "$(voice_pids)" ] && [ ! -f "$STATE_FILE" ]; then
    state="offline"
else
    state=$(cat "$STATE_FILE" 2>/dev/null || echo "idle")
fi

case "$state" in
    idle)      icon="◉" ; cls="idle" ;;
    listening) icon="🎤" ; cls="listening" ;;
    thinking)  icon="⚡" ; cls="thinking" ;;
    speaking)  icon="🔊" ; cls="speaking" ;;
    starting)  icon="⏳" ; cls="starting" ;;
    error)     icon="⚠" ; cls="error" ;;
    *)         icon="○" ; cls="offline" ;;
esac

printf '{"text": "%s AGX", "class": "%s", "tooltip": "AGX Voice HUD: %s"}\n' "$icon" "$cls" "$state"
