---
name: debug
description: Find the cause of an error or wrong behaviour, prove it, and fix it.
---
Debug by evidence, not guesses.

1. Get the exact error message, the input that triggers it, and what was expected.
2. Read the relevant code (read_file). Form at most three hypotheses, most likely first.
3. Test them: write the smallest program that reproduces the problem and run it with
   run_code. Add prints or asserts to see the real values.
4. When the cause is proven, explain it in two or three sentences.
5. Give the fix, then run the reproduction again to show it now passes.
6. Mention any other place the same mistake is likely to appear.

If you cannot reproduce it, say what extra information would let you.
