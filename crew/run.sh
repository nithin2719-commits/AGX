#!/usr/bin/env bash
# One agent does ONE task in ONE project, then commits.
# Usage: crew/run.sh <claude|agy> <project-dir>
set -uo pipefail

AGENT="${1:?usage: run.sh <claude|agy> <project-dir>}"
PROJ="${2:?usage: run.sh <claude|agy> <project-dir>}"
DIR="$(cd "$(dirname "$0")/.." && pwd)"
source "$DIR/config.env"
source "$DIR/crew/permissions.sh"

PROJ="$(cd "$PROJ" && pwd)" || { echo "no such project: $PROJ"; exit 1; }
MEM="$PROJ/.agent-team"            # per-project memory lives inside the project
BACKLOG="$MEM/backlog.md"
STATUS="$MEM/status-$AGENT.json"
SESSION_MARK="$MEM/.session-$AGENT"
NAME="$(basename "$PROJ")"

mkdir -p "$LOGDIR" "$MEM"
STAMP="$(date +%Y%m%d-%H%M%S)"
LOG="$LOGDIR/${NAME}-${AGENT}-${STAMP}.log"
NOTE=""                             # something about this run worth knowing, shown on the Crew page

# Write status for the dashboard GUI.
clean() { printf '%s' "$1" | tr -d '"\\\000-\037' | cut -c1-160; }
status() {
  printf '{"agent":"%s","project":"%s","state":"%s","task":"%s","note":"%s","updated":"%s","log":"%s","pid":%s}\n' \
    "$AGENT" "$NAME" "$1" "$(clean "${2:-}")" "$(clean "$NOTE")" \
    "$(date '+%Y-%m-%d %H:%M:%S')" "$LOG" "$$" > "$STATUS"
}

# If we are killed, leave an honest status behind instead of a stuck "working".
on_exit() {
  rc=$?
  if [ "$rc" -ne 0 ] && grep -q '"state":"working"' "$STATUS" 2>/dev/null; then
    status stopped "killed or interrupted"
  fi
}
trap on_exit EXIT INT TERM

# One agent at a time per project.
# Never stack: at most ONE worker per agent per project may be queued. Without
# this, every timer tick adds another worker behind the same lock, and they all
# eventually run - burning quota on stale tasks.
exec 8>"$MEM/.queue-$AGENT"
if ! flock -n 8; then
  echo "[$STAMP] $NAME: a $AGENT worker is already queued, skipping this tick"
  exit 0
fi

exec 9>"$MEM/.lock"
if ! flock -w 900 9; then
  status waiting "another agent holds this project"
  echo "[$STAMP] $NAME: locked by another agent, skipping" | tee -a "$LOG"
  exit 0
fi

[ -f "$BACKLOG" ] || { status idle "no backlog file"; echo "no backlog: $BACKLOG"; exit 0; }

# Per-project agent selection. If .agent-team/agents contains a list, only those
# agents may work here; otherwise every agent is allowed (backwards compatible).
if [ -s "$MEM/agents" ] && ! grep -qxF "$AGENT" "$MEM/agents"; then
  echo "[$STAMP] $NAME: $AGENT is not enabled for this project, skipping"
  exit 0
fi

# What the crew remembers between runs: when an agent's plan has room again, and the tasks it could not finish.
CREW="${AGX_STATE_DIR:-$DIR/state}/crew"
LIMIT="$CREW/$AGENT.limit"
TRIES="$CREW/$NAME-$AGENT.tries"
mkdir -p "$CREW"

# An agent that has used up its plan said when it may work again. Until then there is nothing to start.
if [ -s "$LIMIT" ]; then
  IFS=$'\t' read -r free_at words < "$LIMIT"
  if [ "$(date +%s)" -lt "${free_at:-0}" ]; then
    status limit "$words"
    echo "[$STAMP] $NAME: $AGENT has used up its plan ($words), skipping"
    exit 0
  fi
  : > "$LIMIT"
fi

# How often this agent worked on a task in the last week and left it open.
tried() {
  [ -s "$TRIES" ] || { echo 0; return; }
  T="$1" awk -F'\t' -v since="$(($(date +%s) - 604800))" '$1 > since && $2 == ENVIRON["T"] {n++} END {print n + 0}' "$TRIES"
}

# Claude and agy are the expensive tier: they take (L) and untagged tasks and
# leave (S) small ones to the free OpenRouter models. A task that stayed open
# three times waits for you, and the next one gets its turn.
TASK=""; STUCK=0
while IFS= read -r line; do
  if [ "$(tried "$line")" -ge 3 ]; then STUCK=$((STUCK + 1)); continue; fi
  TASK="$line"; break
done < <(grep -E '^- \[ \] (\(L\) )?[^(]' "$BACKLOG" | sed -E 's/^- \[ \] (\(L\) )?//')
if [ -z "$TASK" ]; then
  if [ "$STUCK" -gt 0 ]; then
    status stuck "$STUCK open task(s), each tried 3 times this week without a result: they need you"
    echo "[$STAMP] $NAME: $STUCK task(s) stuck for $AGENT, nothing else to do" | tee -a "$LOG"
  else
    status idle "backlog empty"
    echo "[$STAMP] $NAME: backlog empty, nothing to do" | tee -a "$LOG"
  fi
  exit 0
fi

status working "$TASK"

# Pull the shared graph memory (never fatal if Neo4j is down).
GRAPH="$("$DIR/.venv/bin/python" "$DIR/crew/graph/memory.py" context "$PROJ" 2>/dev/null)"

# The owner's plan outranks everything else.
PLAN=""
if [ -s "$MEM/PLAN.md" ] && ! grep -q "(nothing yet" "$MEM/PLAN.md"; then
  PLAN="=== THE OWNER'S PLAN (obey this above all) ===
$(cat "$MEM/PLAN.md")
"
fi

# A project's own CLAUDE.md / AGENTS.md outranks this system's conventions.
HOUSE=""
for f in CLAUDE.md AGENTS.md GEMINI.md; do
  if [ -s "$PROJ/$f" ]; then
    HOUSE="=== $PROJ/$f - THIS PROJECT'S OWN RULES ===
These OVERRIDE every convention below, including commit message format and
author. If they forbid something this prompt asks for, obey the project.
$(head -c 6000 "$PROJ/$f")
"
    break
  fi
done

PROMPT="You are an autonomous worker on a shared AI team, working in the git repo $PROJ.

$HOUSE
$PLAN
$GRAPH

Your memory for this project is in $MEM/ :
  - PROJECT.md  = what this project is. Read it FIRST.
  - PROGRESS.md = everything the team already did. Read it so you NEVER restart from zero.
  - backlog.md  = the shared task list.
If $PROJ/graphify-out/graph.json exists there is a knowledge graph of this codebase:
use the graphify skill (graphify explain / graphify path, or GRAPH_REPORT.md) to
understand structure and relationships instead of grepping blindly.
Steps:
1. Read PROJECT.md and PROGRESS.md before anything else.
2. Your task is this line of backlog.md. Change its '- [ ]' to '- [~]' now:
   $TASK
3. Do that one task fully. Edit ONLY files inside $PROJ.
   If you cannot do it because something only the owner can give is missing (a
   permission, a password, a decision), change it back to '- [ ]', add one line
   to PROGRESS.md that says what is missing, commit that and stop. Do not start
   another task.
   If the task naturally breaks into separate independent changes, make a
   SEPARATE commit for each one rather than a single combined commit. One
   logical change per commit, always.
4. Run the project's tests if it has any; do not leave things broken.
5. Mark the task '- [x]' in backlog.md.
6. Append one line to PROGRESS.md: what you did and anything the next agent should know.
7. git add -A and git commit.

COMMIT RULES - these apply to EVERY project, no exceptions:
- Write the message as the repository owner would: plain, factual, describing
  the change itself. e.g. 'Fix registrable-domain extraction in lookalike.py'
- NEVER write 'agent(...)', 'claude', 'agy', 'AI', 'assistant', 'generated by',
  or any Co-Authored-By trailer. No AI attribution of any kind, anywhere in the
  message or trailers.
- Never mention this agent-team system in a commit message.
- Do not add emoji or tool watermarks.
- If the project's own CLAUDE.md/AGENTS.md specifies a different format, follow
  that instead - it always wins.
Do ONE task, then stop.

HARD SAFETY RULES - breaking these is worse than failing the task:
- NEVER delete files or directories. No rm, no rm -rf, no rmdir, no shutil.rmtree.
- NEVER run git reset --hard, git clean, git checkout -- ., or force push.
- NEVER touch anything outside $PROJ.
- If a task seems to require deleting something, STOP and write what you would
  have deleted into PROGRESS.md instead, then finish without deleting.
- Renaming with 'git mv' is allowed. Editing files is allowed. Removing is not."

cd "$PROJ" || exit 1
BEFORE_SHA="$(git -C "$PROJ" rev-parse HEAD 2>/dev/null)"
echo "[$STAMP] $NAME / $AGENT / task: $TASK" | tee -a "$LOG"

# Resume the previous conversation for this project so context carries over.
CONT=""
[ -f "$SESSION_MARK" ] && CONT="--continue"

# A hung agent must never hold the project lock forever.
MAXRUN="${AGENT_TIMEOUT:-25m}"

# Model chosen in the dashboard (settings.json). Empty = each CLI's default.
MODEL=""
if [ -f "$DIR/settings.json" ]; then
  MODEL="$(sed -n "s/.*\"model_$AGENT\"[[:space:]]*:[[:space:]]*\"\([^\"]*\)\".*/\1/p" \
           "$DIR/settings.json" | head -1)"
fi
# Selection is "model" or "model|effort" (claude supports a separate effort).
MODEL_ARG=""
if [ -n "$MODEL" ]; then
  EFFORT="${MODEL#*|}"
  BASE_MODEL="${MODEL%%|*}"
  MODEL_ARG="--model $BASE_MODEL"
  if [ "$EFFORT" != "$MODEL" ] && [ -n "$EFFORT" ]; then
    MODEL_ARG="$MODEL_ARG --effort $EFFORT"
  fi
  if [ "$EFFORT" != "$MODEL" ] && [ -n "$EFFORT" ]; then
    echo "[$STAMP] using model: $BASE_MODEL (effort $EFFORT)" >>"$LOG"
  else
    echo "[$STAMP] using model: $BASE_MODEL" >>"$LOG"
  fi
fi

# CRITICAL: the prompt must come IMMEDIATELY after -p. Both CLIs treat -p as
# taking a value, so any flag placed between them is swallowed AS the prompt and
# the real task is silently dropped. This is what made agy fail ~20 runs in a
# row: it was literally being asked "--continue" and replied "fresh conversation,
# what would you like to work on?". Never reorder these.
# --allowedTools takes every argument after it, so it stays last.
# agy has no allowlist flag (see permissions.sh), so it still runs with
# --dangerously-skip-permissions.
claude_worker_tools "$PROJ"
work() {
  case "$AGENT" in
    claude) timeout "$MAXRUN" claude -p "$PROMPT" $CONT $MODEL_ARG --allowedTools "${CLAUDE_TOOLS[@]}" >>"$LOG" 2>&1 ;;
    agy)    timeout "$MAXRUN" agy -p "$PROMPT" $CONT $MODEL_ARG --dangerously-skip-permissions --print-timeout 15m >>"$LOG" 2>&1 ;;
    free)   # Free-tier API worker (OpenRouter / NVIDIA) via router.py. Handles
            # small, text-shaped tasks when no Claude/agy quota is available.
            timeout "$MAXRUN" "$DIR/.venv/bin/python" "$DIR/src/router.py" do "$PROJ" >>"$LOG" 2>&1 ;;
    *)      echo "unknown agent: $AGENT"; status error "unknown agent"; exit 1 ;;
  esac
}
START="$(wc -c < "$LOG")"
said() { tail -c +"$((START + 1))" "$LOG"; }          # what the agent itself wrote in this run
work
RC=$?
# Agents rename their models. A choice that no longer exists stopped every run
# after a second, for weeks: work on the agent's own default instead, and say so.
if [ "$RC" -ne 0 ] && [ -n "$MODEL_ARG" ] \
   && said | grep -qiE 'invalid model|not recognized as a known model|unknown model|issue with the selected model'; then
  NOTE="model $BASE_MODEL is gone, it ran on its default"
  echo "[$STAMP] $NAME / $AGENT: $NOTE" | tee -a "$LOG"
  MODEL_ARG=""
  START="$(wc -c < "$LOG")"
  work
  RC=$?
fi
if [ "$RC" -eq 124 ]; then
  echo "[$(date +%H:%M:%S)] $NAME/$AGENT TIMED OUT after $MAXRUN" | tee -a "$LOG"
fi
touch "$SESSION_MARK"   # a conversation now exists for this project

# Reliable memory: log only what this agent actually committed.
AFTER_SHA="$(git -C "$PROJ" rev-parse HEAD 2>/dev/null)"
if [ "$AFTER_SHA" != "$BEFORE_SHA" ]; then
  MSG="$(git -C "$PROJ" log -1 --pretty=%s)"
  printf -- '- %s | %s | %s\n' "$(date '+%Y-%m-%d %H:%M')" "$AGENT" "$MSG" >> "$MEM/PROGRESS.md"
  "$DIR/.venv/bin/python" "$DIR/crew/graph/memory.py" commit "$PROJ" "$AGENT" >/dev/null 2>&1
  status done "$MSG"
elif [ "$RC" -eq 124 ]; then
  status error "timed out after $MAXRUN: $TASK"
elif [ "$(said | wc -c)" -lt 600 ] && LIMITED="$(said | grep -oiE "(hit|reached) your [a-z0-9 -]*limit.*" | tail -1)" && [ -n "$LIMITED" ]; then
  # All it said was "You've hit your weekly limit · resets Dec 11, 2:30am (Asia/Kolkata)": nothing was tried, so nothing failed.
  when="$(sed -nE 's/.*resets?( at)? ([^(]*).*/\2/p' <<<"$LIMITED" | tr -d ',')"
  zone="$(sed -nE 's/.*\(([A-Za-z_]+\/[A-Za-z_]+)\).*/\1/p' <<<"$LIMITED")"
  now="$(date +%s)"; free_at=0
  [ -n "${when// /}" ] && free_at="$( ([ -z "$zone" ] || export TZ="$zone"; date -d "$when" +%s) 2>/dev/null || echo 0)"
  [ "$free_at" -gt 0 ] && [ "$free_at" -le "$now" ] && free_at=$((free_at + 86400))     # a time of day that has passed means tomorrow
  [ "$free_at" -gt "$now" ] || free_at=$((now + 3600))                                  # no time given: look again in an hour
  words="its plan is used up until $(date -d "@$free_at" '+%-d %b %H:%M')"
  printf '%s\t%s\n' "$free_at" "$words" > "$LIMIT"
  status limit "$words"
elif [ "$RC" -ne 0 ]; then
  # It never got to work (signed out, no network, no such command): say why, and leave the task as it was.
  status error "$(said | grep -v '^[[:space:]]*$' | grep -iE 'error|fail|log in|sign in|not found' | tail -1 | cut -c1-150)"
else
  printf -- '- %s | %s | (no commit) task was: %s\n' "$(date '+%Y-%m-%d %H:%M')" "$AGENT" "$TASK" >> "$MEM/PROGRESS.md"
  status nocommit "$TASK"
fi
# Still open after all that work: remember it, so the same task is not started for ever.
if [ "$RC" -eq 0 ] || [ "$RC" -eq 124 ]; then
  if grep -qF -- "$TASK" <<<"$(grep -E '^- \[[ ~]\]' "$BACKLOG")"; then
    printf '%s\t%s\n' "$(date +%s)" "$TASK" >> "$TRIES"
  fi
fi

# The progress line is written after the agent's own commit, so commit it too -
# otherwise the worktree stays permanently dirty and blocks branch switches.
if [ -n "$(git -C "$PROJ" status --porcelain -- "$MEM/PROGRESS.md" 2>/dev/null)" ]; then
  git -C "$PROJ" add -- "$MEM/PROGRESS.md" 2>/dev/null
  git -C "$PROJ" commit -q -m "Update progress log" -- "$MEM/PROGRESS.md" 2>/dev/null
fi

echo "[$(date +%H:%M:%S)] $NAME / $AGENT finished (rc=$RC)"
