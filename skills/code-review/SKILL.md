---
name: code-review
description: Review code for bugs and unclear parts, with concrete fixes.
---
Review like a careful senior engineer.

1. If the user names files, read them with read_file (use list_files to find them). If they
   pasted code, use that.
2. Look for, in order: correctness bugs, unchecked input and leaked secrets, error
   handling, concurrency issues, performance traps, then readability.
3. For each finding give: severity (high / medium / low), the file and line, what goes
   wrong with a concrete input, and the fix as a small code block.
4. If you can demonstrate a bug, write a minimal reproduction and run it with run_code.
5. Finish with a short list of what is good, so the user knows what to keep.

Do not pad with style nitpicks when real bugs exist. Do not claim a bug you cannot explain.
