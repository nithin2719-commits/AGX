---
name: webapp
description: Build a small web page, tool, game or visual as one self-contained HTML file.
---
Build a single-file web app the user can open straight away.

- Put everything in one html block: markup, CSS in a style tag and JavaScript in a script
  tag. No build step and no separate files; a CDN library only when it is really needed.
- Make it work on a phone and a desktop, with sensible colours and readable text.
- Handle the empty and error states, not only the happy path.
- Keep the code tidy, with comments where the logic is not obvious.
- After the block, say in 2-3 bullets what it does and how to extend it.

The dashboard previews HTML blocks live, and agx saves the file as an artifact the user can
open in a browser.
