---
name: browser-automation
description: Operate live websites and web apps with AGX's browser tool (element refs, real cursor clicks, forms, tabs, waits, and visual verification).
---
Automate any browser workflow cleanly using AGX's `browser` tool (connected to your Chrome extension or Chromium):

1. **Attach / show first**: If the user wants to watch or use their active browser, call `browser(action="show")` or `browser(action="open", url=...)`.
2. **Act on fresh element refs**:
   - Every action returns the current `url`, `title`, `scroll`, `text`, and numbered `[ref]` elements.
   - Refs change whenever the page updates — always use the latest `[ref]` list before clicking or typing.
   - If an element is off-screen (`·`), use `scroll` (`down`/`up`/`top`/`bottom`) or let `click`/`type` scroll it into view.
3. **Forms & inputs**:
   - Use `type` with `ref`, `text`, and `submit=True` for search boxes or single-field submits.
   - Use `click` on non-password fields (email, username, Registration ID) to trigger Chrome autofill when helpful; never type passwords or card details yourself.
   - Use `select` for dropdowns, `check` for checkboxes/switches, and `press` for keys (`Enter`, `Tab`, `Escape`, `ArrowDown`).
4. **Dynamic SPAs & multi-tab flows**:
   - Use `wait` (`seconds` or `text`) when a page loads asynchronously after a click.
   - Use `tabs`, `tab`, and `close_tab` to manage multiple tabs, and `screenshot` when visual verification is needed.
5. **Boundaries**:
   - Stay off AGX's own dashboard and read-only on tests, quizzes, and graded forms.
   - Confirm before any action that spends money, sends messages, or posts publicly.
