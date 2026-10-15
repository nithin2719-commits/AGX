---
name: perf
description: Find why code is slow, measure first, optimise the hot spot, show before and after numbers.
---
Measure, then fix. No optimisation without a number before and after.

1. Read the code the user says is slow (read_file). Understand what it does
   before touching it.
2. Identify the likely hot spot by reading the algorithm, not by guessing.
   Common causes: O(n^2) loops, repeated work, unnecessary copies, blocking I/O,
   missing indexes, N+1 queries.
3. Write a small benchmark that times the relevant section using the language's
   timing facility (Python: `time.perf_counter`; JS: `performance.now`; etc.).
   Run it with run_code. Record the baseline number.
4. Explain the bottleneck in two or three sentences. Say what the complexity is
   and what it should be.
5. Apply the smallest change that fixes the hot spot. Prefer algorithmic
   improvements (better data structure, caching, batching) over micro-
   optimisations. Change one thing at a time.
6. Run the same benchmark on the changed code with run_code. Show the before
   and after times side by side:
   ```
   Before: 2.34 s
   After:  0.07 s  (33x faster)
   ```
7. Verify correctness: the output of the optimised code must match the original.
   If it does not, say so and fix it before declaring victory.
8. If the code involves a database, suggest EXPLAIN ANALYZE and index changes
   rather than application-level caching as the first step.
9. If the user's code is already fast enough and the perceived slowness is
   elsewhere (network, startup, disk), say so plainly instead of inventing
   improvements.
10. Do not rewrite the entire program. Change the minimum needed and explain why
    each change helps.
