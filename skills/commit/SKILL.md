---
name: commit
description: Write a clear git commit message for a change.
---
Write a commit message the way a careful maintainer would.

- Subject: imperative mood, at most about 60 characters, no trailing full stop
  ("Fix crash when the config file is empty", not "Fixed bug").
- A blank line, then a body explaining WHY the change was needed and anything a future
  reader should know (trade-offs, follow-ups). Wrap at about 72 characters.
- If the user gives a diff, read it fully; describe what it does, not every line.
- If the diff mixes unrelated changes, say so and propose how to split it.
- No emojis and no attribution lines unless the user asks.

Give the message in a fenced text block so it is easy to copy.
