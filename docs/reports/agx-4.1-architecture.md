# AGX 4.1 — architecture and repository audit

Branch `development/agx-4.1` from `b7fe871` (4.0.1), worktree `~/agx-4.1-sandbox`, **all changes uncommitted**.
Production `~/agent-team` (3.1.1, `1f3121c`) was only ever read.

## 1. Shape of the system
- ~30.8k lines of Python in the top-level modules; largest: `agx.py` (CLI, 3.6k), `agent.py` (tool-using agent, 2.8k),
  `voice.py` (2.7k), `workspace.py` (web actions, 2.5k), `providers.py` (2.2k), `dashboard.py` (HTTP, 1.6k).
- `agx_env/` holds the newer core (resilience, security, intelligence/DAG/workforce, platforms/gpu).
- Web app: no-build vanilla JS SPA (`web/app.js` ≈ 5.6k lines, `app.css` ≈ 2.4k, `index.html`). One POST `/action`
  endpoint (token header required), `/stream` (NDJSON chat), `/api/voice/stream`.
- 38 test files; the whole suite runs in about 2½ minutes with the browser tests.
- Dependencies declared: `rich`, `prompt-toolkit`, `tomli` (<3.11). Optional libraries are imported lazily
  (faster-whisper, kokoro-onnx, Pillow, Playwright).

## 2. Defects found and fixed in 4.1 (each has a test)
| # | Defect | Where | Fix |
|---|---|---|---|
| 1 | Local OpenAI-compatible and custom endpoints never appeared in the chat model picker (their models were filtered through Ollama's capability list) | `workspace.choices()` | `_ollama_caps()` applies that list only to Ollama |
| 2 | Git repositories that are worktrees/submodules reported "not a repository" (`.git` is a file) | `workspaces_os.py` | `os.path.exists` |
| 3 | A failed run could never be retried: the scheduler skips steps marked `failed` and the checkpoint keeps the mark | `supervisor.execute_plan` | steps that failed or were cut short are reset on resume |
| 4 | A cancelled run stayed cancelled only by accident (a leftover cancel flag cancelled the next resume once, then cleared) | `supervisor.resume_run` | refuses unless `restart=True` |
| 5 | The page sent the last 14 messages regardless of size; the server then refused with "conversation too long" | `app.js` + `workspace.py` | the server's own limits are reported in `ws_state`; the page trims to fit and refuses an over-long message instead of letting it be cut silently |
| 6 | A message over 20,000 characters was cut by the server without telling anyone | same | refused with a message; file attachments cap at 18,000 characters |
| 7 | A stopped reply lost its "Stopped" mark on reload | `agent.save_chat` whitelist | `stopped` is saved |
| 8 | Deleting a chat was immediate and permanent | `app.js` | 8-second Undo (button or Ctrl+Z) |
| 9 | Chat title ran under the header buttons on phones | `app.css` | regression of my own earlier `flex:none`; fixed and tested at five widths |

## 3. Open architecture findings (not changed)
- **Pillow (resolved).** It was used (wallpaper, album art, terminal preview) without being declared.
  Decided 2026-12-16: it stays **optional** (`agx[pictures]`), documented in `docs/PACKAGING.md`; the dashboard routes answer 404 without it (tested in a fresh install).
- `security.run_with_timeout` stops *waiting* after the limit but cannot stop the worker thread: a timed-out agent
  step can keep running in the background.
- `supervisor.execute_plan(step_timeout=...)` is shadowed: every planned step already carries `timeout_s`, so the argument never applies.
- `voice.py` capture in the page uses `createScriptProcessor` (deprecated; an AudioWorklet is the replacement). It works in current Chrome; not changed.
- `app.js` is one 5.6k-line file with a shared global scope; workable, but tests are the only guard against cross-feature breakage.

## 4. Not done
No dependency was added or upgraded, no security policy was changed, no provider list or default was changed.
