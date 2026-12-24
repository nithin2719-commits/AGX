#!/usr/bin/env bash
# Emergency stop. Kills agent work without touching your own claude/agy sessions.
#   crew/stop.sh            stop every running agent-team worker
#   crew/stop.sh <project>  stop only workers on that project
#   crew/stop.sh --timers   also disable the systemd timers so nothing restarts
set -uo pipefail
DIR="$(cd "$(dirname "$0")/.." && pwd)"

TIMERS=0
TARGET=""
for a in "$@"; do
  case "$a" in
    --timers) TIMERS=1 ;;
    *) TARGET="$a" ;;
  esac
done

tree() {                  # a process and everything under it
  local c
  echo "$1"
  for c in $(pgrep -P "$1" 2>/dev/null); do tree "$c"; done
}

killed=0
# Workers record their PID in each project's status file.
while IFS= read -r p; do
  [ -z "$p" ] && continue
  case "$p" in \#*) continue ;; esac
  [ -n "$TARGET" ] && [ "$(basename "$p")" != "$(basename "$TARGET")" ] && continue
  for f in "$p"/.agent-team/status-*.json; do
    [ -f "$f" ] || continue
    grep -q '"state":"working"' "$f" 2>/dev/null || continue
    pid=$(sed -n 's/.*"pid":\([0-9]*\).*/\1/p' "$f")
    [ -z "$pid" ] && continue
    kill -0 "$pid" 2>/dev/null || continue
    # Kill the whole process group so claude/agy children die with the worker. In a cycle the group is the cycle's own:
    # to stop one project there, only the worker and what it started, and the cycle goes on with the next project.
    pgid=$(ps -o pgid= -p "$pid" 2>/dev/null | tr -d ' ')
    if [ -n "$TARGET" ] && [ "$pgid" != "$pid" ]; then kill -TERM $(tree "$pid") 2>/dev/null
    elif [ -n "$pgid" ]; then kill -TERM -"$pgid" 2>/dev/null; else kill -TERM "$pid" 2>/dev/null; fi
    echo "stopped $(basename "$p") / $(basename "$f" .json | sed 's/^status-//')  (pid $pid)"
    killed=$((killed+1))
  done
done < "$DIR/projects.conf"

# Anything launched by this system but not recorded (e.g. a round in progress). For one project: only what runs on it, the
# others go on. For all: the cycle as well, or it would start on the next project.
helpers() {
  local s pid
  for s in cycle.sh run.sh round.sh team.sh meet.sh; do
    [ -n "$TARGET" ] && [ "$s" = cycle.sh ] && continue
    for pid in $(pgrep -f "^([^ ]*/)?bash $DIR/crew/$s( |\$)" 2>/dev/null); do
      [ "$pid" = "$$" ] && continue
      if [ -n "$TARGET" ]; then
        tr '\0' '\n' < "/proc/$pid/cmdline" 2>/dev/null | sed 's|/*$||;s|.*/||' | grep -qxF -- "$(basename "$TARGET")" || continue
      fi
      echo "$pid $s"
    done
  done
}
while read -r pid s; do
  kill -TERM "$pid" 2>/dev/null && { echo "stopped $s (pid $pid)"; killed=$((killed+1)); }
done < <(helpers)

# A worker blocked in flock ignores SIGTERM, so escalate to SIGKILL on anything
# still alive after a grace period.
sleep 3
while read -r pid s; do
  kill -9 "$pid" 2>/dev/null && echo "force-killed $s (pid $pid)"
done < <(helpers)

[ "$killed" -eq 0 ] && echo "nothing was running."

if [ "$TIMERS" -eq 1 ]; then
  on=()
  for t in agent-cycle.timer agent-claude.timer agent-agy.timer agent-planner.timer agent-gemini.timer; do
    if systemctl --user is-enabled -q "$t" 2>/dev/null || systemctl --user is-active -q "$t" 2>/dev/null; then on+=("$t"); fi
  done
  if [ "${#on[@]}" -eq 0 ]; then
    echo "no timer was on."
  elif systemctl --user disable --now "${on[@]}" >/dev/null 2>&1; then
    echo "timers off: ${on[*]} - on again with: systemctl --user enable --now ${on[*]}"
  else
    echo "could not turn off: ${on[*]}"
  fi
fi
