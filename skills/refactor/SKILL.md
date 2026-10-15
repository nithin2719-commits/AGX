---
name: refactor
description: Restructure and improve code quality and readability without altering external behavior.
---
When the user asks to refactor, clean up, or optimize code:

1. Analyze Existing Implementation
Use read_file to inspect the target code and its callers. Pay close attention to public interfaces, variable scoping, side effects, and edge cases. If test files exist in the project, read them to understand the behavioral guarantees.

2. Establish Behavioral Baselines
Before changing any code, ensure you understand how to verify behavior. If unit tests exist or can be assembled, run them using run_code to establish a passing baseline. Refactoring must strictly preserve existing functionality, input/output contracts, and performance characteristics.

3. Apply Target Improvements
Focus on specific, high-value code improvements:
- Eliminate duplicated logic and extract reusable helper functions.
- Reduce cyclomatic complexity and deep nesting through guard clauses and early returns.
- Improve identifier names to make intent self-documenting.
- Replace clumsy data structures or loops with cleaner idiomatic constructs.
- Keep functions focused on a single responsibility.

4. Verify No Regressions
Execute tests against the refactored implementation using run_code. Confirm that all test cases pass without errors or behavioral drift.

5. Response Structure
Structure your answer cleanly:
- Outline the specific problems identified in the original code.
- Provide a diff-style summary highlighting exact lines added, removed, or modified.
- Provide the complete refactored code in a clean fenced code block ready for testing with /run 1.
- Detail the maintainability or performance advantages gained.

6. Mistakes to Avoid
- Do not introduce new features, changes to public APIs, or altered error behaviors during a refactor.
- Do not reformat code arbitrarily without addressing tangible design or readability flaws.
- Do not perform massive rewrites when a sequence of focused, incremental improvements is clearer.
- Do not skip behavioral verification via run_code when code can be executed.
