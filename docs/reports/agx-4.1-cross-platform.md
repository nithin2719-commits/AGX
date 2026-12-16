# AGX 4.1 — cross-platform matrix

Only what was actually run is marked as run.

| Platform | How | Result |
|---|---|---|
| **Arch Linux** (this machine, Python 3.12, Chromium via Google Chrome) | native: full suite incl. browser and voice tests | **698 tests OK, 4 skipped** (`evidence/regression-arch.log`) |
| **Debian 12** (Python 3.11.2, podman container, distro packages `python3-rich`, `python3-prompt-toolkit`) | non-browser suite, source mounted read-only | 698 run: **2 failures, 55 skipped**, 0 errors |
| **Ubuntu 24.04** (Python 3.12.3, podman container) | same | 698 run: **2 failures, 55 skipped**, 0 errors |
| **Windows 10/11** | **not tested** — no Windows machine or VM available | **unverified**. Nothing in this report supports a claim that 4.1 works on Windows |

## Debian / Ubuntu detail
- The 2 failures are `test_python_hello_world` and `test_python_reads_stdin`: they need `bwrap`, which cannot create namespaces inside a rootless container
  (`bwrap: Creating new namespace failed: Operation not permitted`). That is the container, not AGX; the same tests pass natively on Arch where bwrap works.
  The sandboxed code runner was **not** verified on Debian or Ubuntu themselves.
- The 55 skips are the browser tests (skipped on purpose in the containers), voice tests (no models there), and the sandbox tests above.
- A real portability defect was found: seven wallpaper/album-art tests errored because **Pillow is imported but not declared** in `requirements.txt`.
  They now skip when Pillow is missing. Decided 2026-12-16: Pillow is optional (`agx[pictures]`, see `docs/PACKAGING.md`).
- Not run on Debian/Ubuntu: the web UI in a browser, voice, the systemd service, packaging/installation (`PACKAGING.md` steps were not exercised).

## Browsers
Only Chromium-family (Google Chrome stable, via Playwright) was driven. Firefox and Safari were **not** tested.

## Re-run, 2026-12-16 (after all later changes)
| Platform | Result |
|---|---|
| Arch (native, full suite incl. browser and voice) | 708 tests OK, 4 skipped |
| Debian 12, Python 3.11.2 (container, non-browser) | 708 run: 2 failures, 61 skipped, 0 errors |
| Ubuntu 24.04, Python 3.12.3 (container, non-browser) | 708 run: 2 failures, 61 skipped, 0 errors |
| Wheel and sdist into fresh Python 3.10 virtualenvs, no Pillow | 49/49 checks |

The 2 failures are `TestRunCode.test_python_hello_world` and `test_python_reads_stdin` (listed by name on Debian; same count on Ubuntu),
both caused by `bwrap` being unable to create namespaces inside a rootless container. Windows: still unverified.

## Final run, 2026-12-16
Arch: 714 OK, 4 skipped. Debian 12 and Ubuntu 24.04: 714 run, 66 skipped, 2 FAIL each, listed by name on both: `TestRunCode.test_python_hello_world`, `TestRunCode.test_python_reads_stdin` (environment: `bwrap` in a rootless container; not counted as passing). Windows: **UNVERIFIED**.
