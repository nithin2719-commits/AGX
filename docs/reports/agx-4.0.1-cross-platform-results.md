# AGX 4.0.1 — Cross-Platform Results

**Date:** 2026-12-11; numbers updated to the final tree on 2026-12-14 (see `agx-4.0.1-final-verification.md` §2). On 12-14 the Docker daemon was stopped, so the distro and Python 3.13 containers ran on **rootless podman** with the same Docker Hub images.
**Rule applied:** native Windows support is **not** claimed on the strength of mocked platform tests. Every row below says what actually executed.

---

## 1. Execution matrix (what actually ran)

| Platform / environment | Python | How | Scope | Result |
|---|---|---|---|---|
| **Arch Linux host** (kernel 7.3.6-arch1-2, x86_64) | **3.10.14** (pyenv) | native | full suite, 3 discovery modes | **pass**: full 637 OK (4 skipped) · agx4 90 OK · legacy 637 OK (4 skipped) |
| **Arch Linux host** | **3.14.10** (system; fresh venv: rich, prompt-toolkit, pillow; **no Playwright**) | native | full suite, 3 discovery modes | **pass**: full 635 OK (7 skipped) · agx4 88 OK (1 skipped) · legacy 635 OK (7 skipped) |
| **Debian 12** (`debian:12` container) | 3.11.2 | disposable Docker, sandbox mounted **read-only**; `installers/debian/install.sh`; installer re-run; `tests/agx4` | install + CLI + diagnose + `/api/health` + offline + upgrade preservation + `tests/agx4` | **pass**: `CONTAINER_PASS:debian`; `tests/agx4` 88 run, OK (2 skipped), including the 10 LIVE lifecycle tests (no systemd in the container) |
| **Ubuntu 24.04** (`ubuntu:24.04` container) | 3.12.3 | same, `installers/ubuntu/install.sh` | same | **pass**: `CONTAINER_PASS:ubuntu`; `tests/agx4` 88 run, OK (2 skipped), including the 10 LIVE lifecycle tests (no systemd in the container) |
| **Arch Linux** (`archlinux:latest` container) | 3.14.10 | same, `installers/arch/install.sh` (`pacman -Syu`) | same | **pass**: `CONTAINER_PASS:arch`; `tests/agx4` 88 run, OK (2 skipped), including the 10 LIVE lifecycle tests (no systemd in the container) |
| **Python 3.13** (`python:3.13-slim` container) | 3.13.18 | disposable Docker, sandbox mounted **read-only**, copied to `/work`; `pip install rich prompt-toolkit pillow`; no installer | full suite, 3 discovery modes, verbose | **pass**: full 635 OK (17 skipped) · agx4 88 OK (2 skipped) · legacy 635 OK (17 skipped). The first run had 3 errors in `test_agx.UpDown` (A16; a systemd-host assumption in the test, not a 3.13 problem) |
| **Packaging, clean venv** | 3.10.14 (wheel), 3.14.10 (sdist) | `python -m build` + `pip install` into a fresh venv, run from a neutral directory, no `PYTHONPATH` | `agx --version`, `--help`, `diagnose`; `python -I` import origins | **pass** (rebuilt after the last change): all rc 0, imports from site-packages; the installed dashboard shows the missing-UI explanation; importing it writes nothing into `site-packages` |
| **PowerShell scripts** (7 `.ps1`) | n/a | `mcr.microsoft.com/powershell:lts-alpine-3.20`, PowerShell **7.4.7**, `--network none` | syntax parse via `Parser::ParseFile`; scan for PS7-only syntax | **pass** (0 parse errors; no PS7-only constructs). **Syntax only, not execution, not 5.1** |
| **Windows 10 / 11 native** | — | — | — | **NOT EXECUTED.** No Windows host or VM available here |
| **Windows PowerShell 5.1** | — | — | — | **NOT EXECUTED** |
| **GitHub Actions `windows-cross-platform` (windows-latest)** | 3.10 | defined in `.github/workflows/ci.yml` | `tests/agx4`, PowerShell syntax checks, package build | **NOT EXECUTED.** Running it requires a push, which is not permitted |
| **macOS** | — | — | — | **NOT EXECUTED** (no host; not a stated target) |

In the containers, `/api/health` reports `unavailable`. That is the correct result: the smoke test runs with `AGX_OFFLINE=1` and no local model server exists there.

---

## 2. Linux compatibility details

- **Discovery modes (fix M3):** `discover -s tests -t .`, `discover -s tests/agx4 -t .` and the legacy `discover -s tests` all pass on 3.10.14 and 3.14.10 (see §1 for counts). Before 4.0.1, the `-t .` form failed on 3.10 with `No module named 'tests.agx4'`.
- **Usr-merge layouts (M4):** real bwrap sandboxes run on Arch (`/lib64 → usr/lib`, `/sbin → usr/bin`). The symlink targets are read with `os.readlink`, so none dangle.
- **Installers:** Debian, Ubuntu and Arch installers complete. A re-run preserves `config.env` (marker `AGX_TEST_KEEP`) and `state/memory_os.db`. Optional extras now fail loudly instead of being hidden by `|| true`.
- **Distro detection:** `agx diagnose` reports `os=debian`, `os=ubuntu` and `os=arch` in the respective containers.
- **Python versions verified:** 3.10.14, 3.11.2, 3.12.3, 3.13.18, 3.14.10. Python 3.13 ran in a `python:3.13-slim` container.
- **Hosts without systemd:** the launcher's process mode and the native Python lifecycle start, restart and stop a **real** dashboard (`test_agx401_lifecycle.py`). The tests run on this host and inside all three distro containers. The first Python 3.13 run found that `test_agx.UpDown` assumed a systemd host (3 errors); it now skips with the reason there (A16).
- **systemd:** a transient user unit confirmed the fixed dashboard stops cleanly in 0.9 s. 4.0 timed out on `stop-sigterm` and was SIGKILLed (A12).

### Skips (with reasons)

| Where | Skipped test | Reason |
|---|---|---|
| host 3.10 | 3 × `TestAGX3IntegrationLive` | `AGX_LIVE_TESTS` not set in the suite run. Run separately: Ollama live **pass**, cloud **skipped** (no key in sandbox), dashboard live **not run** (it targets the production dashboard on `:8765`) |
| host 3.10 | `test_voice_realtime ... test_10_live_kokoro_speed_and_faster_whisper_cuda_roundtrip` | speech models not installed for this checkout |
| host 3.14 | the same 4, plus `test_browser.RealBrowser` ×2 and `TestLiveBrowserOffline` (class-level skip) | that venv has no Playwright. Pillow was installed so the Pillow tests run. On 3.10, `test_checks.test_toml_ok_and_bad` now **runs** via tomli instead of skipping |
| containers | `TestLiveSandboxIsolation`, `TestLiveBrowserOffline` | unprivileged Docker has no bwrap/user namespaces; no Playwright in the container |
| Python 3.13 container | 17, all environmental (the slim image lacks these tools): `TestRunCode` ×3 + `TestLiveSandboxIsolation` (no bwrap); `TestAGX3IntegrationLive` ×3 (`AGX_LIVE_TESTS` unset); `test_agx.UpDown` ×3 (no systemd; process mode is tested live instead); `RealBrowser` ×2 + `TestLiveBrowserOffline` (no Playwright); `TestCodingTools` (no ripgrep); `TestChecks` (no node); `TestRepomap` (no git); `test_voice_realtime` live models | |

Tests not executed at all: `test_live_desktop_browser_and_dashboard_auth` (it would hit the production dashboard), and every native Windows and PowerShell 5.1 execution.

---

## 3. Windows: what was done, and what was not

### Done (code)

- **Lifecycle:** `agx.py` handles `up/down/restart/status` natively with a PID file, a readiness wait and `kill_tree`. There is no recursive delegation. This code is now exercised **LIVE on Linux** against a real dashboard (`TestNativePythonLifecycle`). Its Windows-only parts (process-creation flags, `taskkill /T`) are not.
- **POSIX-only code removed or guarded:**
  - `fcntl` in `tgbot`/`wabot` → `FileLock`.
  - `os.killpg` → `kill_tree`.
  - `bash -c` → `shell_argv`.
  - `start_new_session` → `popen_kwargs(new_group=True)`.
- **Capabilities:**
  - `run_code` without bwrap: refused, or opted in with a Job Object.
  - `computer`: Win32 cursor, window, launch, typing and clipboard paths.
  - Dashboard crew actions report "requires Linux/WSL bash".
  - `workspace`/`workspaces_os` skip `systemctl`/`ps`/`ip` off Linux.
  - `voice.play_audio` uses `play_wav_file`.
  - Screenshots use `platforms.desktop`.
- **Paths:** cross-drive `commonpath` handled in `dashboard.allowed`; the state dir falls back to the user data dir for installed packages.
- **Installers:** native exit codes checked (`install.ps1`). `Win32_Process` via CIM, scoped to this install's root (`uninstall.ps1`). A real fast-forward update with backup, rollback hint and 5.1-safe native stderr handling (`update.ps1`).
- **Windows typing:** the `SendInput` `INPUT` struct is now the correct Win32 size (40 bytes on x64); surrogate pairs; return values checked.

### Verified, but only by mocks or static checks

- `tests/agx4/cross_platform/test_platforms.py::test_windows_runtime_no_posix_crashes_and_ps_scripts`: `sys.platform="win32"` patched, with a Windows-like host modelled (`shutil.which → None`).
- `test_agx401_hardening.py::test_l2_sendinput_layout_surrogates_and_return_checks`: `ctypes.windll` mocked. The struct layout is checked with ctypes on x86-64, which uses the same alignment as Win64.
- PowerShell 7.4.7 syntax parse and a PS7-only-syntax scan.

### Not verified (blocking any "Windows supported" claim)

- No run on Windows 10 or 11, and no Windows PowerShell 5.1 execution of `install.ps1`, `update.ps1`, `uninstall.ps1` or `setup.ps1`.
- Win32 UIA focus and typing, Job Objects, `GetCursorPos`/`SetCursorPos`, `ShowWindow`, PowerShell clipboard, `winsound` playback, screenshots, `rundll32` lock and sleep.
- The `windows-latest` CI job.

**Required before claiming Windows support:** push the branch, after approval, and get `windows-cross-platform` green on `windows-latest`. Then run `installers/windows/setup.ps1`, `agx.cmd up`, `agx status`, `agx down`, `uninstall.ps1` and `update.ps1 -SkipPull` on a Windows 10 22H2 VM under Windows PowerShell 5.1.

---

## 4. Commands

```bash
# host suites
/tmp/.../run_suites.sh ~/Tools/venv/bin/python3 rc310          # 3 discovery modes, isolated AGX_STATE_DIR each
/tmp/.../run_suites.sh /tmp/.../pkg/venv314/bin/python rc314

# containers (sandbox mounted read-only at /src; work happens in /tmp/agx-work inside the container)
bash tools/diagnostics/verify_os_containers.sh debian
bash tools/diagnostics/verify_os_containers.sh ubuntu
bash tools/diagnostics/verify_os_containers.sh arch

# PowerShell syntax (PowerShell 7.4.7)
docker run --rm --network none -v "$PWD/installers/windows:/ps:ro" mcr.microsoft.com/powershell:lts-alpine-3.20 pwsh -NoProfile -Command '…ParseFile…'
grep -nE '\?\?|\?\.|\s&&\s|\s\|\|\s|-Parallel|\$IsWindows|\$IsLinux|-AsHashtable|-AsByteStream|Join-String' installers/windows/*.ps1   # no matches

# packaging
python -m build --no-isolation --outdir dist <clean export>
python3.10 -m venv v310 && v310/bin/pip install dist/agx-4.0.0-py3-none-any.whl
python3.14 -m venv v314 && v314/bin/pip install dist/agx-4.0.0.tar.gz
(cd <neutral dir> && AGX_STATE_DIR=<tmp> v3XX/bin/agx --version && v3XX/bin/agx --help && v3XX/bin/agx diagnose)
```
