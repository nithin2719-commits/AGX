# AGX 4.0.1 — Release Readiness

**Date:** 2026-12-11, final verification completed 2026-12-14 · **Worktree:** `agx-4.0-sandbox` · **Branch:** `development/agx-4.0` (base `0d16293`, changes **uncommitted**)
**Companion reports:** `agx-4.0.1-final-verification.md` (latest numbers), `agx-4.0.1-fix-results.md`, `agx-4.0.1-security-regression.md`, `agx-4.0.1-cross-platform-results.md`

## Verdict

# CONDITIONAL GO (Linux) · NO-GO for a "Windows supported" claim

- Every **P0 (Critical)** and **P1 (High)** finding is fixed in code and covered by tests that are **proven able to fail**. A mutation check restores the old code and the test must fail: 24 of 24 do, with passing controls.
- **C2 has one open condition: platform verification.** Its code is fixed and passes mocked tests and a PowerShell 7 parse, but no native Windows 10/11 or Windows PowerShell 5.1 run took place. Native Windows support is not claimed.
- The final round (12-13/14) rebuilt every check after the 12-11 logs were lost. It found and fixed:
  - **three security tests that could never fail** (A22, A23, A29);
  - **four guards or fixes with no test** (A24–A27): MCP offline mode, the secret-read command rule, redaction of keys in ordinary MCP output, and M4's dashboard cross-drive fix;
  - **a release-tooling defect** (A28): `release.sh` would have shipped a wheel labelled 4.0.0.

  All of these now have tests that kill their mutants.
- Nothing has been merged, pushed, tagged, bumped or released.

---

## 1. Gate: P0 / P1 findings

| ID | Sev | Status | Evidence | Gate |
|----|-----|--------|----------|------|
| C1 `/api/health` | P0 | Resolved | LIVE HTTP + real `providers.status()` in six real states. Mutants (open circuits ignored, `unavailable` rule removed) are killed | ✅ |
| C2 Windows runtime | P0 | Code resolved; **native verification pending** | MOCKED Win32 tests; PowerShell 7.4.7 parse; the Windows lifecycle code run LIVE **on Linux**; no native run | ⚠️ condition |
| H1 sandbox isolation | P1 | Resolved | LIVE bwrap canaries; mutants killed: `--clearenv`, `--unshare-pid`, host env scrub | ✅ |
| H2 central authorization | P1 | Resolved | mutants killed: `run_tool` policy skipped, unknown-tool deny, protected PID, window controls made free, WhatsApp and dev-test bypass, computer audit | ✅ |
| H3 MCP | P1 | Resolved | mutants killed: `readOnlyHint` trusted, error redaction, **text redaction (A26)**, **offline URL and `--offline` (A24, A29)** | ✅ |
| H4 dangerous exec + offline | P1 | Resolved | LIVE sockets and Chromium. Mutants killed: socket hook, LAN opt-in, provider/images/agy guards, **secret-read rule (A25)**. Two regex widenings are equivalent: the shell-segment layer denies the same probes | ✅ |
| H5 packaging | P1 | Resolved | the **wheel runs the dashboard**: 43 of 43 LIVE checks, wheel on 3.10 and sdist on 3.14, clean venvs, final tree | ✅ |

Medium and low: M1–M5 and L1–L4 are resolved. Mutants are killed for M1, M2, M4 (after A27), M5 (`/ext/token`, planner) and L1/L3. **L1** was refined on 12-14: harmless `(foo|bar)+` is allowed and ambiguous `(a|aa)+` is still rejected.

Defects found and fixed during 4.0.1 beyond the audit: **A1–A29** (`agx-4.0.1-fix-results.md` §3).
- A12–A14 and A28 were already in 4.0.
- A15 was in this work's own new code.
- A22 and A23 were this work's own tests, which could not fail; A29 was a 4.0 test with the same weakness.

## 2. Test totals (final tree, frozen 2026-12-14 00:34:44)

| Run | Result |
|---|---|
| Host, Python 3.10.14: full / agx4 / legacy | **637 OK** (4 skipped) / 90 OK / 637 OK (4 skipped) |
| Host, Python 3.14.10: full / agx4 / legacy | **635 OK** (7 skipped) / 88 OK (1 skipped) / 635 OK (7 skipped) |
| Python 3.13.18 container: full / agx4 / legacy | 635 OK (17 skipped) / 88 OK (2 skipped) / 635 OK (17 skipped) |
| Debian 12, Ubuntu 24.04 and Arch containers | **pass** (`CONTAINER_PASS:*`): installer, dashboard health, `tests/agx4` 88 OK each. Run on rootless podman |
| Targeted mutation checks | **24 of 24 killed**, 24 of 24 controls pass |
| Mutation sweep (28 single-guard mutants vs the full suite) | 21 killed first time; 4 real gaps fixed and now killed; 3 equivalent |
| Policy comparison against 4.0 | 2,280 decisions: none loosened on a reachable path; 716 tightened |
| Packaging (wheel 3.10 / sdist 3.14) | **43 of 43** |
| Live Ollama inference + streaming | ok |
| Live cloud inference | skipped: no key in the temp state |
| Live dashboard-auth test | **not executed**: it targets the production dashboard on `:8765` |
| Native Windows 10/11, Windows PowerShell 5.1, GitHub `windows-latest`, macOS | **not executed** |

## 3. Conditions to move from CONDITIONAL GO to GO

1. **Your review and approval** of the uncommitted diff, then commits on `development/agx-4.0`. A proposed 4-commit split with messages is in `~/AGX-4.0.1-release/COMMIT-PLAN.md`, with no Claude trailers.
2. **Windows:** after you approve a push, the `windows-cross-platform` job must be green on `windows-latest`, **and** a manual Windows 10 22H2 VM pass under Windows PowerShell 5.1:

   `setup.ps1` → `agx.cmd up` → `agx status` → `agx down` → `update.ps1 -SkipPull` → `uninstall.ps1`

   Until then, the release notes label Windows **experimental / unverified**, or Windows is left out of 4.0.1.
3. **Release mechanics, awaiting approval:**
   - rename CHANGELOG `[Unreleased]` to `[4.0.1] - <date>`;
   - run `scripts/release.sh 4.0.1`. It now bumps `agx.py`, `agx_env/__init__.py` and `pyproject.toml` together (A28), runs the suite, commits and tags. It pushes nothing.
4. **Production** (`~/agent-team`, 3.1.1 on `:8765`) moves to 4.0.1 only after merge and push. Then `agx upgrade` there. Each step needs your yes.

## 4. Known limitations carried into 4.0.1

- Default agent `run_command` executes on the host after approval. The environment is scrubbed, but the command sees the whole filesystem and the network. bwrap isolation applies to `run_code`, `sandbox=True` and `AGX_SANDBOX_CMDS=1`.
- The offline guard is in-process. Approved host shell commands and local MCP server processes can open their own connections. The browser and MCP launchers carry their own guards.
- No code sandbox on Windows/macOS. Windows `run_code` needs explicit `AGX_ALLOW_UNSANDBOXED_CODE=1`, and then uses a Job Object, which is not an isolation boundary.
- MCP read-only classification is name-based and conservative.
- `/api/health` always returns HTTP 200 and puts the state in the body, because `agx up/status` treats non-200 as "dashboard down".
- `safe_compile_regex` is still conservative for non-literal alternatives (a character class inside a repeated alternation is rejected). It has no runtime caller today.
- Container and Windows CI jobs run the `tests/agx4` subset, not the full suite. The full suite runs in the Python 3.13 container.
- macOS is untested. Python 3.13 is tested in a container only, with no installer run.
- Off Linux, `kill_tree` stops a non-leader process and its direct PID only: descendants are found through `/proc`, which macOS lacks. Windows uses `taskkill /T`.

## 5. Explicitly not done (per the rules)

- No merge, push, tag, release, version bump or commit.
- No change to the production checkout: not its config, its data, or its running dashboard. Its `main` was compared with GitHub read-only (`git ls-remote`): both are at `1f3121c`, so `agx upgrade` has nothing to pull.
- Every live test used a temp HOME and state, a free port and `AGX_OFFLINE=1`. Containers mounted the tree read-only. No destructive command ran on the host: dangerous-command tests assert refusal before execution, and isolation tests use synthetic canaries.
