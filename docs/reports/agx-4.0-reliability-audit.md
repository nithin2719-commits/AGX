# AGX 4.0 Reliability Audit Baseline

**Target Repository / Sandbox:** `/home/nithin/agx-4.0-sandbox` (`development/agx-4.0` branched from `main` `1f3121c`)  
**Audit Date:** 2026-12-10  
**Scope:** Lifecycle & shutdown ownership, subprocess cleanup, retry/circuit-breaker resilience, GPU/VRAM accounting, SQLite/JSON crash recovery, degraded-state truthfulness, and test coverage gaps.

---

## 1. Startup & Shutdown Lifecycle Defects

- **Uncoordinated daemon shutdown (`dashboard.py:22,1277-1341`)**:
  - `ThreadingTCPServer` uses `daemon_threads = True` and `_SHUTDOWN = threading.Event()`, yet `dashboard.py` launches `discover_models()`, `routines.start_scheduler()`, `tgbot.start_gateway()`, `wabot.start_gateway()`, and `watchers.start_watchers()` without registering stop handles or joining worker threads on exit.
  - Only `voice.stop_speaking()` and `voice.unload_models(shutting_down=True)` execute in `finally:`; `tgbot`, `wabot`, `routines`, `watchers`, `rc._deliver`, `mcpclient.close()`, and SSE/NDJSON connections terminate abruptly on interpreter exit.
- **Unbounded background threads without stop propagation**:
  - `routines.py:393-414` and `watchers.py:316-333` loop indefinitely (`while True:`) after acquiring `fcntl.flock` and spawn untracked worker daemon threads.
  - `rc.py:64` starts daemon thread `_deliver` unconditionally on module import; `Client.close()` (`rc.py:229-242`) does not join `rc-poll` (up to `40s` long-poll block) or `rc-send`.
  - `tgbot.py:881` and `wabot.py:1479-1480` start gateways with `stop=None`, preventing clean shutdown of gateway polling, `_alert_monitor`, and `Chat._loop` workers.
- **Mtime-only stale locks (`routines.py:250-266`, `watchers.py:194-208`)**:
  - Per-slug `running` locks store PIDs via `O_EXCL`, but stale lock cleanup waits `STALE_LOCK = 7200s` (mtime-only) without checking PID liveness (`os.kill(pid, 0)` / Win32 process handle). A crashed job blocks re-runs for two hours.
- **Unsynchronized `discover_models()` (`dashboard.py:83-88`)**: `_MODEL_CACHE["busy"]` is checked and set without a lock, allowing duplicate concurrent `agy models` spawns on cold start.
- **Launcher TCP-only probe (`agx:44-66`)**: Waits only for TCP port `8765` connectivity rather than HTTP `/api/health` readiness; no dashboard PID file is written.

---

## 2. Subprocess Ownership & Orphan Prevention Gaps

1. **Unreaped fire-and-forget `Popen` calls**: `dashboard.py:469-472` (`spawn`), `routines.py:276`, `watchers.py:218`, `wabot.py:1329` (`notify-send`), and `agx.py:2483,3043,3211` (`xdg-open`, `agx_hud_win.py`) drop `Popen` handles without waiting/reaping, creating zombies while running and orphans on shutdown.
2. **Interrupting `run_command()` outside `TimeoutExpired` (`agent.py:980-989`, `security.py:246-262`)**:
   - `security.run_with_timeout()` calls `pool.shutdown(wait=False)` and abandons running commands whose process groups are only killed inside `except subprocess.TimeoutExpired`.
   - Sandboxed `run_command(..., sandbox=True)` uses `bwrap --unshare-net` without `--unshare-all`/`--unshare-pid` (unlike `_bwrap` at `1178`). `search_files`/`find_files` (`rg` `timeout=60`) do not catch `TimeoutExpired`.
3. **Browser (`browser.py:212,265-319,644`)**: `_PROCS` grows without pruning dead handles; `_start` timeout uses `proc.kill()` instead of process-group kill; `PR_SET_PDEATHSIG` does not cascade reliably across all Chromium renderer/helper children.
4. **MCP (`mcpclient.py:201-203,311-362,372-396`)**: Starts children with `start_new_session=True`, yet `Server.stop()` only calls `proc.kill()` instead of process-group termination (stranding `npx`/`uvx` grandchildren). No `atexit.register(close)` or dashboard teardown call exists; `schemas()` eagerly starts every configured server.
5. **Voice (`voice.py:998-1057,2128-2208`)**: `record_push_to_talk` / `record_vad` omit `proc.wait()` after `proc.kill()`; `stop_speaking()` skips `wait()` and `SIGKILL` escalation; `play_audio` calls `ffmpeg` with no timeout.
6. **WhatsApp Bridge (`wabot.py:420-477,1550-1584`, `wa/bridge.js:181-355`)**: `Bridge.start()` leaks the open log FD; `Bridge.stop()` omits `wait()`/`kill()`/pipe closure; `wa/bridge.js` lacks an `stdin` EOF/close exit listener so an orphaned Node process reconnects every `3s` forever if Python crashes.
7. **Other unbounded `subprocess` calls**: `providers.py:743` (`ollama create`, no timeout), `providers.py:1471-1514` (`_opencode_stream_iter` missing `proc.wait()` on early generator close), `planner.py:46,143` & `router.py:86,200` (unbounded `git` / `crew.kickoff()`).

---

## 3. Provider Retries, Backoff & Circuit Breaker Defects

- **Critical: Permanent `HALF_OPEN` wedge (`providers.py:1214-1263` + `hud.py:102-125`)**:
  - `providers.call_stream()` calls `cb.allow()` (setting `_probe_in_flight = True`), then yields chunks directly. Early generator exit (`GeneratorExit` on client disconnect, HTTP abort, barge-in, `break`) bypasses both `cb.record_success()` and `cb.record_failure()`, wedging `_probe_in_flight = True` indefinitely and blocking all subsequent calls via `CircuitOpenError`.
  - Wrap streaming in `try / except / finally` tracking explicit completion vs abort/cancellation so `HALF_OPEN` probes always release or fail deterministically.
  - Fallback `_SimpleCB` (`providers.py:427-446`) lacks thread safety and `HALF_OPEN` probing; moving `CircuitBreaker` to `core/resilience.py` eliminates both the fallback class and the circular import.
- **Agent tool loop skips circuit breakers (`agent.py:1584-1593`)**: `agent.tool_models` and `agent._stream_tools` neither query `circuit_open()` nor report failures to `provider_breaker()`, and depend on private `r.fp.raw._sock.settimeout(60)`.
- **Mid-stream fallback concatenation (`providers.py:1269-1312`, `voice.py:2490-2499`)**: `chat_stream()` catches `RateLimited` without verifying `not started`, risking mid-stream model switches that emit duplicate `"model"` headers and concatenated partial prose; passes `FIRST_WORD = 45s` timeout into local Ollama streams (shortening 900s cold loads).
- **HTTP transport & cooldown locking**: `providers._http()` lacks bounded jittered retries on transient `5xx`/network resets; `cool()` writes `provider-rest.json` without a lock; `voice.transcribe_incremental()` only catches `RuntimeError` for Groq fallback rather than network/timeout errors.

---

## 4. GPU VRAM Governance & Voice Reliability

- **Split configuration & blind cross-process tracking (`providers.py:1579-1830`)**: `providers.gpu_reserve_mb()` ignores `voice_config.json`'s `gpu_reserve_mb`; `_VRAM_ALLOCATIONS` is in-process only (invisible between `dashboard.py` and CLI `agx`); `last_used` timestamp is never refreshed on cached Whisper reuse (`voice.py:1182-1184`).
- **Eviction race & stale probe (`providers.py:931-942,1709-1830`)**: `ensure_vram_headroom()` sleeps a fixed `0.15s` after `unload_ollama_model()`, without verifying free VRAM poll convergence or preventing concurrent Ollama reloads before Whisper allocates CUDA memory. `vram_budget_ok()` reads 5s-cached `gpu_stats()`.
- **Inference-time CUDA OOM**: `_load_whisper_model` falls back to CPU only during init (`__init__`), not if `WhisperModel.transcribe()` throws CUDA OOM during transcription; `Kokoro` lacks explicit CPU provider verification inside fallback paths; `unload_models(shutting_down=True)` (`voice.py:1141-1152`) proceeds after a 10s lock wait even if warmup is still loading weights.

---

## 5. Persistence, Recovery & Degraded-State Truthfulness

- **Cross-process supervisor cancel broken (`supervisor.py:345-378,574-588,651`)**: Disk checkpoints written by CLI `agx cancel <run_id>` are never re-read by an active `execute_plan` loop running in `dashboard.py`, causing active steps to overwrite `"cancelled"` back to `"running"`/`"completed"`. Checkpoint read-modify-writes lack locking, and `stale_after_s=15.0` is shorter than `120s` step execution timeouts.
- **Unprotected JSON / state writes**: `dashboard.save_settings`, `dashboard` `PLAN.md`/`backlog.md`, `proactive.py`, `workspaces_os.py`, `agent.py:memory.md`, `workflows.py`, `watchers.py`, `tgbot.py`, `wabot.py`, and `providers.py:save_custom_provider()` perform non-atomic `"w"`/`"a"` writes or fixed `.tmp` collisions without locks.
- **`knowledge.py`**: Lacks in-process per-DB locking and busy retry when indexing/searching under load.
- **False-healthy endpoints**:
  - `GET /api/health` is missing (falls back to `web/index.html` HTTP `200`).
  - `/v1/health` always returns `{"ok": True, ...}` even when all providers & image engines are down (`providers.ready()` checks key existence only, returning `True` unconditionally for `ovh`).
  - `voice.health_check()` ignores missing local models when `espeak-ng` exists, missing audio capture hardware, `ERROR` sessions, and shutdown flags.
  - `proactive.scan()` (`121-141`) throws swallowed `AttributeError` (`str.get`) on `routines.reports()`/`watchers.reports()`, so background job failures never raise proactive alerts.

---

## 6. Reliability Testing & Failure-Injection Backlog for AGX 4.0

Already well-covered baseline: `test_voice_realtime.py` (854L, post-fix 13/13 `.venv`, WAL concurrency verified), `test_agx3_os.py`, `test_agx3_integration.py`, `test_phase3_voice_hud.py`, `test_rc.py`, `test_routines.py`, `test_watchers.py`, `test_wabot.py` (mocked bridge).

**Missing tests required in `tests/reliability/`:**
1. Early-exit `GeneratorExit` / exception test in `HALF_OPEN` `providers.call_stream()`, plus `agent._stream_tools` circuit-breaker tripping/respect.
2. Mid-stream failure injection after initial delta in `providers.chat_stream` and `voice.stream_fast` (verifying error termination rather than cross-provider concatenation).
3. Live `SIGTERM` / clean shutdown test verifying daemon threads, `mcpclient` grandchild groups, `browser` children, `voice` playback, and Node `wa/bridge.js` EOF exit cleanly with zero zombies.
4. Cross-process `supervisor.cancel_run` disk flag polling, stale >15s long step test, atomic corrupt-JSON recovery across settings/workflows/watchers/providers.
5. Runtime `transcribe()` CUDA OOM CPU fallback, warmup vs shutdown lock safety, degraded `/api/health`, `/v1/health`, `/api/voice/health`, and `proactive.scan()` failure alerts.
