# AGX web design system

Source of truth: `:root` in `web/app.css`. Use these tokens; do not invent sizes. There is one dark theme with two "looks"
(`html[data-look="glass"]` over the desktop wallpaper, and `black`). There is **no light theme**.

## Colour
Hierarchy is brightness; colour only means something.
| Token | Value | Use |
|---|---|---|
| `--fg` / `--fg-2` / `--mute` / `--dim` | `#f2f2f3` / `#d4d4d8` / `#bdbdc2` / `#adadb3` | text, in descending importance. `--dim` is the floor: nothing fainter carries text |
| `--void`, `--bg`, `--s1`, `--s2`, `--s3` | black → `#27272a` | page, tile, card, hover/field, selected (glass look overrides these with translucent white) |
| `--line`, `--line-2`, `--edge` | | hairline, control border, tile edge |
| `--ok` `--warn` `--bad` `--info` | green, amber, red, blue | working, needs you, failed, information |
| `--claude`, `--agy` | indigo, sky | the two agents |
| `--acc`, `--acc-2`, `--acc-3`, `--acc-ink`, `--tint` | per look | accent from the wallpaper or your choice; text on an accent uses `--acc-ink` |
The glass panel is `--glass`: a 76% dark scrim. Do not make it more see-through without re-measuring contrast.

## Type
`--sign` (Orbitron) for titles and the clock, `--text` (Atkinson Hyperlegible) for reading, `--code` (JetBrains Mono) for code, numbers and metadata.
Scale: `--fs-2xs` 11, `--fs-xs` 12, `--fs-sm` 13, `--fs-md` 14, `--fs-base` 15, `--fs-lg` 17, `--fs-xl` 20, `--fs-2xl` 24. Display sizes use `clamp()`.

## Space, shape, depth
Space on a 4 px grid: `--sp-1..6`, `--sp-8`, `--sp-10`. Radius: `--r-xs` 4, `--r-sm` 6, `--r-md` 10, `--r-lg` 14, `--r-xl` 18, `--r-2xl` 24; pills 999px.
Elevation: `--sh-1` resting card, `--sh-2` menu or popover, `--sh-3` dialog. Layers: `--z-rail` < `--z-drawer` < `--z-pop` < `--z-modal` < `--z-toast` < `--z-boot`.

## Motion
`--dur-1` .1s (hover, press), `--dur-2` .16s (state), `--dur-3` .22s and `--dur-4` .32s (enter, leave), `--dur-5` .5s (large moves).
Easing `--ease-out`, `--ease-in-out`. Honour `prefers-reduced-motion` (the `STILL` flag in `app.js`).
Rule learned in 4.1: **one entrance per load.** The opening is the show; the app then fades in once. No second staged reveal, no counting up from zero.

## Components
| Pattern | Class / function | Notes |
|---|---|---|
| Button | `button`, `.btn`, `.primary`, `.danger`, `.plain`; icon-only `.ibtn` with `aria-label` | disabled means disabled, with a `title` saying why |
| Card | `.card`, `.os-card` | |
| Menu / popover | `.menu-pop`, rows `.hm-item` | closes on Escape and outside click; focus returns to its button |
| Empty state | `.gempty`, `.cmp-empty`, `.rc-empty` (one shared style) | icon, what is missing, what to do |
| Loading | skeletons (`.skel`, `.skel-card`), `.xspin`; reserve space for late data | never hide a real loading or error state |
| Error | inline text in `--bad` with a way to retry | say what actually failed ("Can't reach AGX" is not "No model could answer") |
| Toast | `toast(message, bad, {label, run})` | one optional action, for example Undo |
| Code | `.artifact` with `hl()` colour | all code goes through `esc()` |

## Accessibility rules
Text at least 4.5:1 (3:1 when large); measure on rendered pixels with `tools/contrast.py`, not by eye. Every control has a name; scrollable output is focusable;
keyboard: Ctrl+K palette, Escape closes, Ctrl+Z undoes a delete. Run `tools/shots.py --axe` after visual changes.

## Performance rules
A refresh that changes nothing writes nothing to the DOM (tested). Long chats use `content-visibility:auto`. Full-screen blur is expensive:
on the NVIDIA offload path it drops frames while anything animates (see the performance report), so keep animations off large glass panels.
