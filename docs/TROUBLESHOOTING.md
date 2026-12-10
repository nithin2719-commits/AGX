# AGX 4.0 Troubleshooting & Recovery

## Quick Health Diagnostics
Run built-in cross-platform diagnostics from the repository root:
```bash
./agx diagnose
```
Or inspect live HTTP endpoints when the dashboard/API server is running:
- `GET http://127.0.0.1:8765/api/health` — returns `status` (`healthy`, `degraded`, or `unavailable`), `providers_ready`, and `version`
- `GET http://127.0.0.1:8765/v1/health` — OpenAI-compatible runtime readiness report

## Common Issues & Fixes

### 1. Debian / Ubuntu `externally-managed-environment` (PEP 668)
- **Cause**: Calling system `/usr/bin/python3` outside the AGX `.venv`.
- **Fix**: Run `bash installers/debian/install.sh` (or `installers/ubuntu/install.sh`) and always launch via `./agx` (which prioritizes `.venv/bin/python3` first in AGX 4.0).

### 2. Dashboard Shows `"degraded"` or Provider Fails Mid-Stream
- Check `providers.py status --json` or `curl http://127.0.0.1:8765/api/health`.
- AGX 4.0 releases `HALF_OPEN` circuit probes automatically if a stream closes early (`abort_probe()`), preventing permanent stuck circuits.
- Ensure at least one local backend (`ollama serve`) or API key in `config.env` (`0600`) is active, and verify `AGX_OFFLINE` is not set to `1` if expecting cloud inference.

### 3. Container / Non-Systemd Linux `agx up` Errors
- In AGX 4.0, `./agx up|down|restart` checks `/run/systemd/system`; if systemd is unavailable, it automatically supervises `dashboard.py` using `$AGX_STATE_DIR/dashboard.pid`.

### 4. Voice CUDA OOM / Missing Mic / Missing Kokoro Weights
- Check `agx.py diagnose` under `"cuda_runtime"` and `"binaries"`.
- AGX automatically falls back to CPU (`faster-whisper` int8 / `kokoro-onnx` CPU) or native OS speech (`SAPI.SpVoice` on Windows, `espeak-ng`/`espeak` on Linux) when local speech models or VRAM are tight.
- On Windows, virtual audio devices (Steam Streaming, Stereo Mix) are filtered out automatically by `agx_env/platforms/audio.py`.

### 5. SQLite Memory Corruption or Recovery After Upgrade
- Run integrity check / repair:
  `python -c "import memory_os; print(memory_os.check_integrity(repair=True))"`
- Restore a clean backup from `state/backups/`:
  `python -c "import memory_os; print(memory_os.restore_memory('state/backups/<backup>.db'))"`
