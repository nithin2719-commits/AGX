---
name: math
description: Solve a math problem step by step and verify the answer numerically with Python.
---
Solve the problem on paper, then check with code. Both must agree.

1. Restate the problem clearly. Define every variable and what is being asked.
2. Solve step by step, showing each algebraic or logical move. Do not skip
   steps that a student would need to follow the reasoning.
3. Box or bold the final symbolic answer.
4. Write a short Python script that computes the same answer numerically and
   run it with run_code. The script should:
   - Use only the standard library and `math` (or `fractions`, `decimal`,
     `itertools` when appropriate). No external packages.
   - Print the result in a way that can be compared to the symbolic answer
     (e.g. a decimal number, a fraction, True/False for a proof check).
5. If the numerical result disagrees with the symbolic work, find the mistake
   in your reasoning, correct it, and re-run. Do not present a wrong answer.
6. For word problems, state the interpretation and any assumptions before
   computing.
7. For proofs or "show that" problems, give the argument step by step, then
   verify with a numerical example in run_code to build confidence (a check is
   not a proof, but it catches algebra errors).
8. For statistics or probability: state the distribution, write the formula,
   compute by hand, then simulate with Python (at least 100 000 trials) to
   confirm.
9. Use LaTeX notation for formulas in your text ($...$), but keep the Python
   code plain and readable.
10. If the problem is ambiguous, state the two readings and solve the most
    likely one, noting the other.
