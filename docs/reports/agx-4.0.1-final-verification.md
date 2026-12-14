# AGX 4.0.1 — Final Linux Verification & Packaging

**Date:** 2026-12-11, completed 2026-12-14 · **Worktree:** `agx-4.0-sandbox` (git worktree of the AGX repository) · **Branch:** `development/agx-4.0`, base commit `0d16293` · **All changes uncommitted.**
**Companion reports:** `agx-4.0.1-fix-results.md`, `agx-4.0.1-security-regression.md`, `agx-4.0.1-cross-platform-results.md`, `agx-4.0.1-release-readiness.md`

Every result below was produced on the final source tree, frozen **2026-12-14 00:34:44** local time after the last code change. The tree hash (every tracked and new file except `docs/`) is `2f8d3f8045eaab2c` before and after the runs. Results from earlier trees are not counted. "LIVE" means real processes, sockets, HTTP, containers or bubblewrap. "MOCKED" means patched OS or network calls.

## 1. What changed in this final round

The 12-11 round ended mid-run: a usage limit, then a reboot that cleared the logs. On 12-13/14 every check was rebuilt and rerun. That run found and fixed these:

1. **Three security tests that could never fail.** The mutation harness restores old code and checks that the matching test fails.
   - **A22:** the A18 test faked `subprocess.run` with a function that raised `AssertionError` inside code that catches every `Exception`.
   - **A23:** the offline test for image requests asserted `ProviderError`, but `images._open` turns *any* exception into `ProviderError`.
   - **A29:** the 4.0 offline test for a remote MCP URL accepted any `MCPError`. Its spec had no `command`, so "missing executable command" satisfied it with the guard removed. The security report had cited it as proof.
   - The A22/A23 fakes now record what they see, and the tests assert nothing was spawned or fetched; A29 now requires the offline reason.
2. **A mutation sweep over 28 guards** (each guard removed, the whole suite run). It found **four guards or fixes with no test at all:**
   - **A24:** MCP offline mode (remote URL refused, `npx`/`uvx --offline`).
   - **A25:** H4's secret-read rule (`cat ~/.aws/…`, `printenv | curl`).
   - **A26:** redaction of keys in ordinary MCP output. With it removed, a `sk-…`/`ghp_…` key reached the model.
   - **A27:** M4's cross-drive fix in `dashboard.allowed()`. The test cited for it covered `agent._inside`.

   Each now has a test that kills its mutant.
3. **A28, release tooling (already in 4.0).** `scripts/release.sh` set the version only in `agx.py`, while 4.x stores it in three files, so a 4.0.1 release would have built a wheel named 4.0.0. The fix:
   - `scripts/bump_version.py` sets all three, and `release.sh` uses it;
   - a test keeps the three equal;
   - the container check reads `agx_env.VERSION` instead of a hard-coded `4.0.0`.
4. **L1 refined.** The ReDoS guard no longer rejects harmless repeated alternations such as `(foo|bar)+`. It still rejects ambiguous ones such as `(a|aa)+` and anything that is not a plain literal.
5. **Policy comparison, 4.0 against now (2,280 decisions):** nothing loosened on a reachable path (§6).
6. **Unchanged from 12-11:**
   - the wheel runs the dashboard (UI shipped as package data);
   - A19 reverted two policy loosenings;
   - CHANGELOG `[Unreleased]` is planned as 4.0.1;
   - `docs/PACKAGING.md`.

   The version stays **4.0.0**.

## 2. Full regression rerun (final tree)

| Run | Result |
|---|---|
| Host, Python 3.10.14: `discover -s tests -t .` (full) | **637 run, OK** (4 skipped) |
| Host, Python 3.10.14: `-s tests/agx4 -t .` / legacy `-s tests` | 90 OK / 637 OK (4 skipped) |
| Host, Python 3.10.14: security / lifecycle / offline subsets | 47 OK / 10 OK / 19 OK |
| Host, Python 3.14.10: full / agx4 / legacy | **635 OK** (7 skipped) / 88 OK (1 skipped) / 635 OK (7 skipped) |
| Host, Python 3.14.10: security / lifecycle / offline | 45 OK (1 skipped) / 10 OK / 17 OK (1 skipped) |
| Python 3.13.18 container (all 6 runs) | full **635 OK** (17 skipped), agx4 88 OK (2 skipped), legacy 635 OK, security 45 OK, lifecycle 10 OK, offline 17 OK |
| Debian 12 container (Python 3.11.2) | **pass**: `CONTAINER_PASS:debian`; installer, dashboard `/api/health`; `tests/agx4` 88 OK (2 skipped) |
| Ubuntu 24.04 container (Python 3.12.3) | **pass**: `CONTAINER_PASS:ubuntu`; `tests/agx4` 88 OK (2 skipped) |
| Arch container (Python 3.14) | **pass**: `CONTAINER_PASS:arch`; `tests/agx4` 88 OK (2 skipped) |
| Targeted mutation checks | **24 of 24 killed**, 24 of 24 controls pass (§3) |
| Packaging: wheel on 3.10, sdist on 3.14, clean venvs | **43 of 43** checks (§4) |
| Live Ollama inference + streaming (`AGX_LIVE_TESTS=1`) | **ok** |
| Live cloud inference | **skipped**: no cloud key in the temp state (his keys are deliberately not used) |

The suite grew from 624 (12-11) to 637 on Python 3.10. Every new test comes from this round's findings: A22–A29 and the L1 refinement.

Containers ran under **rootless podman** behind a `docker` shim, with the same Docker Hub images. The host's Docker daemon was stopped, and starting it needs sudo. In a container, `/api/health` correctly reports `unavailable`, because no provider is reachable there.

## 3. Regression evidence: old implementation fails, fixed implementation passes

Method: copy the tree (no `.git`/state), restore the old code or delete one guard, and run tests on the copy.

- **Targeted mutant:** the fix's own tests must **fail** on the mutant. A control run of the unmodified copy must **pass**.
- **Sweep mutant:** the **whole suite** runs. The question is whether *any* test notices.

**Targeted mutants on the final tree: 24 of 24 killed, 24 of 24 controls pass.**

| Mutant (old behaviour restored) | Finding | Tests that catch it |
|---|---|---|
| browser route guard off | A3 | `TestLiveBrowserOffline` (LIVE Chromium) |
| provider request guard off | A2 | `test_provider_image_and_search_builders_refuse_public_hosts_offline` |
| images `_open` guard off | A2 / **A23** | same test, after A23 (survived before) |
| Ollama snapshot off | L3 | `test_l3_status_reads_the_ollama_inventory_once_per_report` |
| sequential diagnose probes | L3 | `test_l3_diagnose_runs_the_slow_probes_side_by_side` |
| `srv.shutdown()` on the serving thread | A12 | `TestDashboardStopsOnSignals` (LIVE SIGTERM/SIGINT) |
| 4.0 `kill_tree` | A13 | `TestKillTreeNeverHitsTheCallersGroup` (LIVE, own session) |
| 4.0 bash launcher | A14 | `TestLauncherProcessMode` (LIVE) |
| native lifecycle without busy-port / PID-file cleanup | A15 | `TestNativePythonLifecycle` (LIVE) |
| dashboard spawns `agy` offline | A18 / **A22** | `test_offline_dashboard_never_spawns_the_agy_cloud_cli`, after A22 (survived before) |
| 4.0 `pyproject.toml` (no UI in the wheel) | H5 | `test_h5_packaging_ships_every_agx_env_package_and_ui_file` |
| blank 200 when the UI is missing | H5/A17 | two `test_h5_dashboard_*` tests |
| volume/brightness + plan-mode loosening | A19 | the two A19 tests |
| remote MCP URL allowed offline | **A24** | `test_mcp_remote_url_blocked_and_package_runners_forced_offline` (new) |
| `npx`/`uvx` without `--offline` | **A24** | same (new) |
| 4.0 secret-read regex | **A25** | `TestDangerousCommandRules` (new) |
| MCP text output not redacted | **A26** | `TestMcpOutputRedaction` (new) |
| `dashboard.allowed()` without the cross-drive catch | **A27** | `test_m4_dashboard_allowed_survives_cross_drive_roots` (new) |
| 12-11 L1 rule (rejects `(foo|bar)+`) | L1 | `test_l1_overlapping_alternation_redos_rejected` |
| L1 without the prefix check | L1 | same |
| `bump_version` skips `pyproject.toml` | **A28** | `test_release_version_is_the_same_in_every_file_and_bumps_together` (new) |
| 4.0 `release.sh` | **A28** | same |
| `http_fetch_public` without its offline check | H4 | `test_offline_mode_boundary_enforcement` (the fake DNS fails the test if reached) |
| remote MCP URL allowed offline, checked by the 4.0 test | **A29** | `test_offline_mode_boundary_enforcement`, after A29 (it passed on any `MCPError` before) |

**Mutation sweep: 28 single-guard mutants against the full suite (633 tests each).**

- **Round 1** (offline hook, policy callers, sandbox, MCP, dangerous commands, L1):
  - 9 of 13 were killed at once.
  - `h3_mcp_offline_url` and `h4_secret_cat` were **real gaps**: no test existed. Fixed as A24/A25, and both are now killed.
  - `h4_rm_prefix` (`/bin/rm`) and `h4_curl_shells` (`| zsh`, `| dash`) are **equivalent mutants**. The shell-segment layer still denies every probe: "destructive command 'rm' targeting protected path" and "piped … into interpreter".
- **Round 2** (C1 health states, H2 routing, protected PIDs, window controls, `/ext/token`, M1, M2, M4, M5 planner, LAN opt-in, MCP redaction, `tests/__init__`):
  - 12 of 15 were killed at once.
  - `h3_mcp_redact_text` and `m4_commonpath` were **real gaps**. Fixed as A26/A27, and both are now killed.
  - `a1_tests_prepend` is **equivalent**: no module under `tests/` shares a name with a root module, so appending to `sys.path` rather than prepending is a safeguard for the future.

Each kill names a failing test that belongs to that guard, so no kill was a load-induced timing failure.

**What the sweep changed:** three security tests could never fail (A22, A23, and A29, found while cross-checking the report). Four guards or fixes had no test at all (A24–A27), and the report had cited an `agent._inside` test as covering M4's dashboard fix. All six are fixed. The sweep also turned up a release-tooling defect (A28).

## 4. Packaging

`tools/diagnostics/verify_wheel_dashboard.py` exports the tree cleanly, builds both artifacts, installs each into a fresh venv (dependencies from PyPI), and checks the following from a neutral folder with a temporary HOME, offline, on a free port:

- `agx --version`, `--help`, `diagnose`, `up`;
- the dashboard HTML, CSS and JS fetched over HTTP, byte-identical to `web/`;
- `status` and `down`;
- nothing written into `site-packages`;
- for the wheel: hidden UI files make `agx up` fail with the fix, and the page answers 503.

**43 of 43 checks passed.**

| Artifact | SHA-256 |
|---|---|
| `agx-4.0.0-py3-none-any.whl` (77 files; `agx_env/web/` holds `index.html`, `login.html`, `app.css`, `app.js`) | `3cd22875f1e65fb297897051d08ac25f179f7534a670b4258094a17355f516d7` |
| `agx-4.0.0.tar.gz` (92 entries) | `45e0c2f711b230004e1c582522f2d6b9571c3b4a8bc1df58de1425e26e5f5413` |

The names still say 4.0.0 because the version is not bumped until you approve. `scripts/bump_version.py 4.0.1` (A28) now sets it in all three places, so the next build will be named consistently.

## 5. Skipped and not-executed tests

| Where | Skipped | Why |
|---|---|---|
| all hosts | 3 `TestAGX3IntegrationLive` tests | need `AGX_LIVE_TESTS=1`. Run separately: Ollama **ok**; cloud **skipped**, no key in temp state; desktop/dashboard-auth **not executed**, it targets the production dashboard on `:8765` |
| all hosts | `test_10_live_kokoro…cuda_roundtrip` | real local speech models are not installed in the venvs |
| Python 3.14 venv | `TestLiveBrowserOffline` (2), `RealBrowser` (2) | Playwright not installed in that venv; the browser tests run LIVE on 3.10 |
| Python 3.13 container (`python:3.13-slim`) | 17 | live-gated (3); no systemd (3: process mode is tested live instead); no bwrap (3 + 1 LIVE isolation); Playwright missing (2 + the `TestLiveBrowserOffline` class); speech models (1); missing tools in the slim image: ripgrep, node, git (1 each) |
| distro containers | 2 each | live-gated tests |
| not executed anywhere | native Windows 10/11, Windows PowerShell 5.1, GitHub `windows-latest`, macOS | no such machine here; `windows-latest` needs a push |

## 6. Git review

Base `0d16293` → worktree (uncommitted): **52 tracked files changed (+3144 / −553)** and **13 new files (2,574 lines)**.

| Area | Files | Lines |
|---|---|---|
| Runtime Python (excluding tests) | 28 | +2406 / −495 |
| Tests (tracked) | 9 | +436 / −9 |
| Installers + `agx` launcher | 9 | +154 / −41 |
| New: 2 test modules, `tests/__init__.py`, `tools/diagnostics/verify_wheel_dashboard.py`, `docs/PACKAGING.md`, 8 reports | 13 | 2,574 |

**Policy comparison: every 4.0 decision against the current one.** `check_tool_policy` from `0d16293` and the current one are called with the same arguments: every known tool and computer action, plus three commands, in 5 modes (`full`, `auto`, `ask`, `plan`, `read_only`) × 3 approvers (none / says no / says yes). That is **2,280 decisions**.

- **Tightened: 716.** 4.0 allowed these and 4.0.1 denies them. Examples: unknown tools; unknown computer actions; `make_dir`/`run_code` without approval; writes and state changes in plan/read_only mode.
- **Different: 24**, all of them `computer` + `volume`/`brightness` (with or without a value) in `full`/`auto`/`ask`, approver none or no. This is **not a loosening on any reachable path**:
  - In 4.0 the agent's computer tool never asked for these. Its `COMPUTER_ASK` was `("sleep", "reboot", "poweroff")`, and it did not call the central policy at all.
  - In 4.0.1 that tool goes through `check_tool_policy`, so the policy marks them `_COMPUTER_SAFE_CONTROLS` to keep 4.0's behaviour.
  - The only other callers that handle these actions (the voice and Command Center auto modes) use their own approvers. Those still ask first, and A19's test calls them directly.
  - No other caller passes a `computer` action to `check_tool_policy`: `supervisor` only wraps the agent's approver, `mcpclient` passes MCP tool names, `workspaces_os` passes `run_command`.
- `is_sensitive_computer_action`: nothing loosened. Dangerous-command rules: nothing loosened over 16 reference commands. No frozenset shared with 4.0 lost a member.

**Added-line scan** (5,718 added lines, new files included):

- no `breakpoint`/`pdb`/`console.log`, no `XXX`/`FIXME`/`HACK`;
- nothing that looks like a key or token (`sk-…`, `ghp_…`, `nvapi-…`, `AKIA…`);
- `git diff --check` clean;
- the new tests and tools refer to `:8765` only to assert they never use it.

**Personal paths:** the 4.0.1 reports now use relative paths. The 4.0 audit reports from the previous round still hold absolute home paths: `agx-4.0-independent-audit.md` (13, as `file:///…` links) and `agx-4.0-release-readiness.md` (3). They were written by another reviewer and are left as written; strip them before a public push if wanted.

## 7. Platform limitations

- **Linux is the only platform with live evidence.** Host: Arch, kernel 7.3, Python 3.10.14 and 3.14.10. Containers: Debian 12 (3.11.2), Ubuntu 24.04 (3.12.3), Arch (3.14.10) and Python 3.13.18. The containers run the `tests/agx4` subset plus the installer and a dashboard health check. The Python 3.13 container runs the full suite.
- **Windows 10/11: not verified.**
  - The Windows code paths are covered by MOCKED tests, a PowerShell 7.4.7 parse of the 7 scripts, and the native Python lifecycle (`agx up/down/status` without bash). That lifecycle was run LIVE **on Linux**.
  - No native Windows or Windows PowerShell 5.1 run took place, and the `windows-latest` CI job has not run (it needs a push).
  - Native Windows support is **not claimed**.
- **macOS: untested.**
- **The pip wheel was tested on Linux only:** a wheel on Python 3.10 and the sdist on Python 3.14, each in a clean venv.

## 8. Remaining risks

1. **Windows is unverified.** No native Windows 10/11 or Windows PowerShell 5.1 run, and the `windows-latest` CI job needs a push. The release notes must say "experimental / unverified", or 4.0.1 leaves Windows out.
2. **Mutation coverage is sampled, not exhaustive.** 24 targeted mutants and 28 sweep mutants cover every 4.0.1 security guard named in the audit. Guards outside that list were not mutated. The pattern found three times (a fake that raises inside code that catches every exception, or a broad `assertRaises`) may exist in older tests outside the security suites.
3. **Containers ran under rootless podman this time, not Docker.** The Docker daemon was stopped on the host and starting it needs sudo. Images are the same Docker Hub tags; the engine differs from the 12-11 runs.
4. **Equivalent mutants:** the `/bin/rm` prefix and `curl | zsh/dash` regex widenings are redundant with the shell-segment layer. If that layer is ever removed, those rules lose their second line of defence; no test pins the regex itself.
5. **Carried known limitations** (unchanged; see `agx-4.0.1-release-readiness.md` §4):
   - host `run_command` after approval sees the full filesystem and the network;
   - the offline guard is in-process;
   - there is no code sandbox on Windows or macOS;
   - MCP read-only classification is name-based;
   - containers and Windows CI run only the `tests/agx4` subset.
6. **Production runs 3.1.1**, the `main` checkout behind `:8765`, and is unaffected. 4.0.1 reaches it only after the commit → push → upgrade steps, each of which needs your approval.

## 9. Commands

```bash
cd agx-4.0-sandbox   # the worktree; every command below uses temp HOME/state and never :8765

# host suites (Python 3.10.14 pyenv venv, then a fresh Python 3.14.10 venv with rich, prompt-toolkit, pillow)
run() { AGX_STATE_DIR=$(mktemp -d) AGX_CHROMIUM=google-chrome PYTHONPATH=. "$PY" -m unittest "$@" -v; }
run discover -s tests -t .              # full
run discover -s tests/agx4 -t .         # agx4 subset
run discover -s tests                   # legacy discovery form
run discover -s tests/agx4/security -t .
run tests.agx4.cross_platform.test_agx401_lifecycle
run discover -s tests -t . -k offline -k Offline

# mutation check, per guard: copy the tree (no .git/state), restore the old code, run the guard's tests
#   control  = unmodified copy, tests must PASS;  mutant = old code, tests must FAIL
rsync -a --exclude .git --exclude state --exclude __pycache__ ./ $COPY/ && (cd $COPY && python $MUTATION.py)
(cd $COPY && AGX_STATE_DIR=$(mktemp -d) PYTHONPATH=. timeout 400 python -m unittest <test ids> -v)

# mutation sweep: each single-guard mutant against the FULL suite (which tests, if any, notice?)
(cd $COPY && AGX_STATE_DIR=$(mktemp -d) PYTHONPATH=. timeout 600 python -m unittest discover -s tests -t .)

# 4.0 vs current policy decisions (2,280 calls; audit writes stubbed). Candidate computer actions come from the
# string members of both modules' frozensets; _REGEX_META (L1's regex metacharacters) is excluded, it is not a policy set
git show 0d16293:agx_env/core/security.py > old_security.py
AGX_STATE_DIR=$(mktemp -d) PYTHONPATH=. python policy_compare.py old_security.py

# packaging: wheel on 3.10, sdist on 3.14, clean venvs, dashboard served from the install
python tools/diagnostics/verify_wheel_dashboard.py --wheel-python <py3.10> --sdist-python <py3.14> --keep

# distro containers + Python 3.13 (rootless podman behind a `docker` shim; tree mounted read-only)
PATH=<shim>:$PATH bash tools/diagnostics/verify_os_containers.sh debian|ubuntu|arch
PATH=<shim>:$PATH docker run --rm -v "$PWD:/src:ro" -v <out>:/out python:3.13-slim bash /out/inner.sh

# git review
git diff 0d16293 --stat; git ls-files -o --exclude-standard; git diff 0d16293 --check
```
