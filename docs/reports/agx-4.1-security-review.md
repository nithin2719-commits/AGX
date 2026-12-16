# AGX 4.1 — security review (of what 4.1 changed)

Scope is the changes in this branch, not a full audit of AGX. **No security policy, permission list, sandbox rule or
default was changed.** Production was not touched.

| Change | Review |
|---|---|
| `chat_search` action (sidebar full-text search) | goes through the same token-checked `/action` path as the other chat actions; reads only the chats directory; query length capped (200), results capped (60); errors return an empty list |
| Syntax colour (`hl()`) | all text goes through `esc()`; a test round-trips 12 languages × 8 hostile inputs (`<img onerror>`, `"><script>`, lone quotes, NUL/surrogates) and checks no raw markup is ever produced; pathological inputs run in under 2 ms (no catastrophic backtracking) |
| Chat export (client side) | built in the browser from the open chat; nothing is sent anywhere; JSON export lists attached files by name and size only |
| Delete with Undo | the delete is still the token-checked `chat_delete`; it fires after 8 s or when the page closes (`keepalive` fetch with the token header). A closed tab inside the window still deletes |
| `resume_run` now refuses cancelled runs | tightening: cancellation is no longer undone by a stray resume |
| Model picker fix | local endpoints are listed as local; offline mode still blocks anything not on loopback (`_is_local_provider` unchanged) |
| Tests | the stand-in model listens on 127.0.0.1 only; browser tests use a throwaway HOME/state and never port 8765 |
| Voice tests | the production virtualenv was used **read-only** (no bytecode written, throwaway state, models read from the shared models folder) |

## Observations (not changed)
- `run_with_timeout` abandons, not kills, a timed-out step: a step could keep acting after the supervisor reports it failed.
- The page keeps a copy of recent chats in `localStorage`; an exported or deleted chat can still exist there until the next save.
- The scrollable-region fix makes some code blocks focusable (`tabindex=0`); no security effect.
- Not reviewed: provider key storage, the WhatsApp/Telegram bots, MCP servers, the browser automation, the Remote Control channel.
