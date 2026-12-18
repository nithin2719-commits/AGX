# UI modernization proposal (2026-12-16)

## Decision
Keep the no-build vanilla JavaScript app and its design system (`docs/design-system.md`). Add behaviour, not libraries. No React, StyleX, Sonner or Vaul.

## Current state (read from the code)
| Area | Today | Gap |
|---|---|---|
| Tokens | colour, type, space, radius, depth, motion in `:root` | 324 colour literals sit outside `:root` |
| Themes | dark only, two looks | no light theme |
| Toasts | one element, about 100 call sites | a new message replaces the old one; errors vanish after 6.5 s; no pause on hover or hidden tab; errors use `role="status"` |
| Modals | `openModal` / `closeModal` | **no focus trap and focus is not returned** to the opener (no such code found) |
| Native dialogs | 11 lines call `confirm()` or `prompt()` | do not match the app; block the page |
| Drawer | side bar slides on narrow screens | no shared sheet behaviour |
| Command palette, shortcuts, reduced motion | present | none found here |

## Changes, in order
1. **Modal focus** (small): trap Tab inside the open dialog, close on Escape, return focus to the opener, mark the rest `inert`.
2. **Notifications** (medium, after Sonner's behaviour): keep the `toast(message, bad, act)` signature; stack up to 3; pause while hovered, focused or hidden; errors stay until dismissed and use `role="alert"`; identical messages merge. Ctrl+Z keeps working.
3. **In-app confirm and prompt** (small): replace the native dialogs with the existing modal style.
4. **Light theme** (large): first move literals into semantic tokens with no visual change, then add the light values with `light-dark()` and a System/Dark/Light choice. Glass look stays dark until contrast is measured.
5. **Sheet** (only if a screen needs it): one class for side and bottom sheets, reusing the modal focus code. No swipe physics.

## Not doing
New fonts, new motion, new dashboard widgets. The instruction from 4.1 stands: keep the UI minimal.

## Acceptance
axe-core stays at 0 violations; `tools/contrast.py` passes in every theme; keyboard walk of each dialog; no layout shift above 0.03; `tools/shots.py` at 1440 and 390 px.
