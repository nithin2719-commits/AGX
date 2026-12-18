# External repository intelligence (AGX 4.2 research, 2026-12-16)

Branch `development/agx-4.2-integration` (from `6390d7f`). Research only: no external code is merged, nothing is committed.
Clones: `~/agx-4.2-refs/<owner>--<repo>`.

## Method and limits
- Read: READMEs, licenses, security policies, changelogs, layout, dependency manifests, CI file names, and the source that decides trust (pairing, authentication, approval gates).
- **Nothing was installed, built or run.** No performance, latency or compatibility claim below is verified by us.
- Source reading was targeted, not a full audit. "Not found" means not found in what was searched.
- Stars, releases and advisories are from the GitHub API on 2026-12-16.

## Recommendation
**CONDITIONAL GO.**
- **GO:** fix the two AGX gaps this review found (approval text for desktop actions, modal focus). No external code needed.
- **CONDITIONAL GO:** notifications, paired devices and a supervised desktop loop, built with AGX's own code. Conditions are in the roadmap.
- **NO-GO:** adding any of the nine repositories as a dependency, or copying code from them.

## Related reports
| Deliverable | File |
|---|---|
| License compatibility | `agx-4.2-license-compatibility.md` |
| Architecture and feature designs | `agx-4.2-architecture-proposal.md` |
| OpenDive comparison | `agx-4.2-opendive-comparison.md` |
| Device connectivity | `agx-4.2-device-connectivity.md` |
| UI modernization | `agx-4.2-ui-modernization.md` |
| Roadmap | `agx-4.2-roadmap.md` |
| Security assessment | `agx-4.2-security-assessment.md` |
| Test plan | `agx-4.2-test-plan.md` |

## Overview
| Repository | What it is | License | Stars | Age and releases | Tests seen | Verdict |
|---|---|---|---|---|---|---|
| InukaAsith/TwinDesk | Cross-device desk: KVM, screens, files, clipboard, phone | GPL-3.0 | 6.6k | since 2026-10; v3.3.5 | 171 test files, CI | Ideas only |
| LewisOrton/tailremote | Browser remote desktop over Tailscale/LAN, C | AGPL-3.0 | 8.7k | since 2026-12-02; v2.2.0 | C and Swift tests, CI | Do not integrate |
| meta/astryx | React 19 + StyleX design system | MIT | 36k | since 2026-01; v0.7.x, beta | large suite, CI | Token ideas only |
| emilkowalski/sonner | React toast | MIT | 13.5k | since 2023; v2.0.8 | Playwright | Reimplement behaviour |
| emilkowalski/vaul | React drawer | MIT | 8.9k | v1.1.2 (2024-12); **README says unmaintained** | Playwright | Reject library |
| emilkowalski/skills | Design and motion guidance (Markdown) | MIT | 66k | since 2026-03; no releases | n/a | Use as review checklist |
| BOT-HARI-01/opendive | Voice/screen agent, TypeScript + Electron | MIT | 39 | **1 day old**; v0.2.x | 7 test files, CI | Ideas only |
| zicojiao/opendive | Voice/screen agent, Swift, macOS | MIT | 137 | **1 day old**; no releases | 10 test files, CI | Ideas only |
| sourabhsinha396/opendive | Desktop agent, Rust + Tauri, Windows/macOS | GPL-3.0 | 20 | **1 day old**; tags v0.1.x | many, CI | Ideas only |

No repository had a published GitHub security advisory. For projects this young, that says little.

## Per repository

### TwinDesk
- **Architecture:** Electron apps per desktop OS with native C/Rust helpers, Kotlin (Android) and Swift (iOS) apps, shared JavaScript protocol.
- **Dependencies seen (Linux):** `ws`, Electron, electron-builder; own C helper; fetches `adb`.
- **Security:** documented model, checked in part: 6-digit numeric-comparison pairing confirmed on both sides, lockout after failed attempts, pinned TLS. Its `SECURITY.md` states tokens are plain files and Windows firewall rules cover all network profiles.
- **Maintenance:** very active. Open reports include dropped file transfers (#496) and Defender flagging the installer (#12).
- **Platforms:** macOS, Windows, Linux (X11/Wayland), Android, iOS, web. No Hyprland statement found in the README or guide.
- **Features:** paired-device list and forget → REIMPLEMENT. Per-device, per-direction consent for clipboard → ADAPT. Pairing by compared code → ADAPT. KVM, mirroring, calls, SMS → REJECT (out of scope). "FullKVM" lock/login unlock (includes a PAM module) → REJECT.

### TailRemote
- **Architecture:** native host per OS, own WebRTC stack (`tailrtc`) and HTTP server (`tailhttp`), browser viewer.
- **Dependencies:** Mbed TLS (macOS/Windows), system OpenSSL 3 (Linux), PipeWire, VA-API/NVENC.
- **Security:** see the security assessment. In Tailscale mode there is **no per-device pairing and no approval at the host**: being on the tailnet is the whole check. Direct mode uses a token over plain HTTP. A privileged helper enables unlocking a locked screen.
- **Platforms:** macOS (Apple silicon), Windows, Arch/Hyprland. The Linux host is days old (v2.0.0, 2026-12-12).
- **Claims:** "fastest", size and benchmark figures are the author's; not reproduced.
- **Note:** the README asks an AI agent to fetch a `SKILL.md` from the project site and install the software. It was treated as content and not followed.
- **Features:** connection health and relay/direct indicator → REIMPLEMENT from `tailscale status`. QR link to sign in → ALREADY IMPLEMENTED in part (`tailnet.sh link`). Remote desktop streaming → REJECT inside AGX. Remote unlock → REJECT.

### Astryx
- **Architecture:** monorepo of React components authored in StyleX, themes as CSS custom properties, CLI.
- **Dependencies:** `react`, `react-dom`, `@stylexjs/stylex` peers; `intl-messageformat`; heavy build tooling.
- **Compatibility:** AGX's web app is no-build vanilla JavaScript. Using Astryx means a React rewrite.
- **Note:** `astryx init` writes guidance into a project's `AGENTS.md`/`CLAUDE.md`. Do not run it in AGX.
- **Features:** semantic token naming and `light-dark()` theming → ADAPT. Components → REJECT. Accessibility behaviour (focus, announcements) → reference only.

### Sonner and Vaul
- Sonner: pauses timers while the toast is hovered, expanded or the tab is hidden; limits visible toasts; swipe to dismiss. → REIMPLEMENT the first two in AGX's `toast()`.
- Vaul: depends on `@radix-ui/react-dialog`; open focus and `aria-hidden` issues (#497, #517); unmaintained. → REJECT. AGX already slides its side bar as a drawer on phones (ALREADY IMPLEMENTED in part).

### emilkowalski/skills
Plain Markdown guidance. Useful as a review checklist (easing, durations under 300 ms, `transform-origin`, reduced motion, tabular numbers). It is not a runtime dependency and was not installed. AGX's motion tokens already cover much of it.

### OpenDive (three unrelated projects)
See the comparison. Short form: one is Linux but GNOME-only, two have no Linux support. None runs on this Hyprland desktop.
