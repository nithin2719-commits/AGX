#!/usr/bin/env bash
# Set AGX up on this machine: the agx command, the dashboard as a user
# service, and a check of what is ready. Safe to run again; it never
# overwrites a service you already have.
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"

# Run straight from the web (curl -fsSL …/install.sh | bash): fetch AGX first,
# then carry on from the copy. AGX_HOME picks the folder (default ~/agx),
# AGX_REPO another source (a fork, or a local copy).
if [ ! -f "$DIR/src/agx.py" ]; then
  DEST="${AGX_HOME:-$HOME/agx}"
  command -v git >/dev/null 2>&1 || { echo "  git is required to fetch AGX"; exit 1; }
  if [ -d "$DEST/.git" ]; then
    echo "  updating AGX in $DEST"
    git -C "$DEST" pull --ff-only -q
  else
    echo "  fetching AGX into $DEST"
    git clone -q --depth 1 "${AGX_REPO:-https://github.com/nithin2719-commits/AGX.git}" "$DEST"
  fi
  exec bash "$DEST/install.sh"
fi

blue() { printf '\033[1;38;2;79;140;255m%s\033[0m' "$1"; }
ok()   { printf '  \033[38;2;74;222;128m✓\033[0m %s\n' "$1"; }
warn() { printf '  \033[38;2;251;191;36m!\033[0m %s\n' "$1"; }
hint() { printf '      \033[2m%s\033[0m\n' "$1"; }

echo
printf '  \033[1mAG\033[0m%s  setup\n\n' "$(blue X)"

# ---------------------------------------------------------------- python
PY=$(command -v python3 || true)
[ -n "$PY" ] || { warn "python3 is required"; exit 1; }
"$PY" -c 'import sys; sys.exit(sys.version_info < (3, 10))' || { warn "python 3.10 or newer is required"; exit 1; }
ok "python $("$PY" -c 'import platform; print(platform.python_version())')"
# The terminal needs rich, prompt_toolkit and pillow. Where this Python lacks one, AGX gets a
# Python of its own in .venv (the launcher prefers it), so nothing is installed system-wide.
VPY="$DIR/.venv/bin/python"
lacks() { "$1" -c 'import importlib.util as u, sys; sys.exit(all(u.find_spec(m) for m in ("rich", "prompt_toolkit", "PIL")))'; }
RUN="$PY"; [ ! -x "$VPY" ] || RUN="$VPY"
if lacks "$RUN"; then
  if [ ! -x "$VPY" ]; then
    echo "  getting the terminal's packages (rich, prompt_toolkit, pillow)"
    "$PY" -m venv "$DIR/.venv" >/dev/null 2>&1 || rm -rf "$DIR/.venv"        # half a venv would be picked up by the launcher
  fi
  if [ -x "$VPY" ] && "$VPY" -m pip install -q --disable-pip-version-check -r "$DIR/requirements.txt" pillow >/dev/null 2>&1 && ! lacks "$VPY"; then
    ok "rich, prompt_toolkit and pillow (in .venv)"
  else
    warn "could not get rich, prompt_toolkit and pillow; the terminal works, but plainly"
    hint "Debian and Ubuntu: sudo apt install python3-venv, then run install.sh again"
    hint "Arch: sudo pacman -S python-rich python-prompt_toolkit python-pillow"
  fi
else
  ok "rich, prompt_toolkit and pillow"
fi

# ---------------------------------------------------------------- sandbox
if WHY=$(cd "$DIR/src" && "$RUN" -c 'from agx_env.platforms import sandbox; print(sandbox.problem())' 2>/dev/null); then
  if [ -z "$WHY" ]; then ok "sandbox for code and CTF challenges (bubblewrap)"
  else warn "no sandbox yet for code and CTF challenges:"; hint "$WHY"; fi
fi

# ---------------------------------------------------------------- agx on PATH
mkdir -p "$HOME/.local/bin"
chmod +x "$DIR/agx" "$DIR/src/agx.py" 2>/dev/null || true
ln -sf "$DIR/agx" "$HOME/.local/bin/agx"
ok "agx  →  ~/.local/bin/agx"
case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *) warn "~/.local/bin is not on your PATH"; hint 'export PATH="$HOME/.local/bin:$PATH"' ;;
esac

# ---------------------------------------------------------------- dashboard
UNIT="$HOME/.config/systemd/user/agent-dashboard.service"
if [ -n "${AGX_NO_SERVICE:-}" ]; then
  ok "no service (AGX_NO_SERVICE): start the dashboard with  python3 $DIR/src/dashboard.py"
elif [ -f "$UNIT" ]; then
  ok "dashboard service already installed"
elif systemctl --user show-environment >/dev/null 2>&1; then      # systemd is there and running for this user
  PYD="$DIR/.venv/bin/python"; [ -x "$PYD" ] || PYD="$PY"
  mkdir -p "$(dirname "$UNIT")"
  cat > "$UNIT" <<UNIT
[Unit]
Description=AGX dashboard - chat, images, API and the agent crew
After=network-online.target

[Service]
Type=simple
WorkingDirectory=$DIR
ExecStart=$PYD $DIR/src/dashboard.py
Restart=on-failure
RestartSec=10

[Install]
WantedBy=default.target
UNIT
  systemctl --user daemon-reload
  if systemctl --user enable --now agent-dashboard.service >/dev/null 2>&1; then
    ok "dashboard running at http://localhost:8765"
  else
    warn "could not start the dashboard service"; hint "python3 $DIR/src/dashboard.py"
  fi
else
  warn "no systemd: start the dashboard with  agx up"
fi

# ---------------------------------------------------------------- models
if command -v opencode >/dev/null 2>&1 || [ -x "$HOME/.opencode/bin/opencode" ]; then
  ok "opencode: nine free models with no key"
  FREE=1
fi
if [ -f "$DIR/config.env" ] && grep -q '_API_KEY=\|_TOKEN=' "$DIR/config.env"; then
  ok "API keys in config.env"
elif [ -n "${FREE:-}" ] || command -v ollama >/dev/null 2>&1; then
  ok "no API key needed to start; a free one adds faster models:  agx key nvidia"
else
  ok "no API key needed to start: AGX uses free models that everybody shares, which may keep what you send"
  hint "agx key nvidia      your own free key from build.nvidia.com (more and faster models)"
  hint "agx key groq        from console.groq.com (the fastest answers)"
fi

echo
printf '  Try  %s              chat in the terminal\n' "$(blue agx)"
printf '       %s  draw\n' "$(blue 'agx img "a neon city at night"')"
printf '       %s          what AGX should call you\n' "$(blue 'agx name <yours>')"
printf '       %s           the dashboard\n\n' "$(blue 'http://localhost:8765')"
