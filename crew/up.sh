#!/usr/bin/env bash
# Bring the whole agent team online. Safe to run any time - it only starts
# what is not already running, and prints the links you need.
set -uo pipefail
DIR="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$DIR/logs"

up() { curl -s -m 3 -o /dev/null "$1"; }

# 1. graph memory
if ! docker ps --filter name=agentteam-neo4j --format '{{.Names}}' 2>/dev/null | grep -q .; then
  if [ -f "$DIR/state/neo4j.pass" ]; then
    ( cd "$DIR/crew/graph" && NEO4J_PASS="$(cat "$DIR/state/neo4j.pass")" docker compose up -d >/dev/null 2>&1 ) && echo "started graph memory"
  else
    echo "graph memory not started: no password yet (python3 scripts/neo4j_credential.py init)"
  fi
fi

# 2. dashboard
if ! up http://127.0.0.1:8765/; then
  setsid nohup "$DIR/.venv/bin/python" "$DIR/src/dashboard.py" \
    > "$DIR/logs/dashboard.log" 2>&1 < /dev/null &
  echo "started dashboard"
fi

# give it a moment to bind
for _ in 1 2 3 4 5 6 7 8; do
  up http://127.0.0.1:8765/ && break
  sleep 1
done

echo
echo "  Control panel : http://localhost:8765"
echo "  Graph memory  : http://localhost:7474   (user neo4j; password in state/neo4j.pass)"
echo
bash "$DIR/crew/focus.sh"
