# Test plan (2026-12-16)

Baseline: the 4.1 report records 714 tests OK on Arch (4 skipped) and 2 `run_code` failures each on Debian 12 and Ubuntu 24.04 containers. **Not re-run for this research pass** (documents only). Re-run before the first change.

| Area | Test | Method |
|---|---|---|
| Regression | full suite on Arch; non-browser suite in Debian/Ubuntu containers | existing runners; report failures as failures |
| F1 | approver receives text, target and coordinates; secrets redacted; window change refuses; locked screen refuses | unit, with recording approver |
| Modals | Tab stays inside, Escape closes, focus returns | browser (`tests/webharness.py`) |
| Toasts | stacking, pause on hover and hidden tab, errors persist, Ctrl+Z | browser |
| Accessibility | axe-core 0 violations; contrast per theme; keyboard walk | `tools/shots.py --axe`, `tools/contrast.py` |
| Responsiveness | 1440 and 390 px; layout shift ≤ 0.03 | screenshots and existing test |
| Pairing | code expiry, single use, rate limit, confirm required, remote session cannot pair | unit and HTTP |
| Permissions | every route × every device permission; default deny for new routes | table-driven |
| Disconnect | revoke ends open streams; offline device shown offline; reconnect | two browser contexts |
| Desktop loop | approval by target; stop releases keys; stale frame refused; no self-click; injection text on screen | fake model and desktop, then nested headless Hyprland |
| Voice | "stop" halts the loop; spoken yes does not approve; interruption and latency | synthetic fixtures; real microphone only when you take part |
| Windows | unit tests only unless a real machine is available | mark **UNVERIFIED** |

Rules: isolated `HOME` and `AGX_STATE_DIR`, port 8811, never 8765; no windows on your workspace; do not weaken sandbox or policy to pass; measured numbers kept apart from estimates.
