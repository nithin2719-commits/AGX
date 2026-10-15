---
name: write-tests
description: Generate and verify unit tests against user code using run_code until all test cases pass.
---
When the user requests tests for their code or project:

1. Inspection and Discovery
Inspect the target source code thoroughly. Use read_file to inspect the implementation, signatures, error handling paths, and edge cases. Identify the language and standard testing framework (such as pytest or unittest for Python, Jest or Node test runner for JavaScript, testing package for Go).

2. Designing Test Cases
Formulate a comprehensive test suite covering:
- Normal operation and happy paths.
- Boundary conditions, off-by-one values, and empty inputs.
- Error conditions, expected exceptions, and invalid inputs.
Keep tests modular and self-contained without requiring external network access or uninstalled third-party services.

3. Executing with run_code
Write the test suite as a complete, runnable script. Use run_code to execute the tests in the sandbox. If tests fail:
- Review the test output and stack trace.
- If the failure is due to a test harness flaw or syntax error, fix the test code and re-run run_code.
- If the failure exposes a genuine bug in user code, clearly explain the bug and demonstrate the failing assertion.
Repeat execution until the test runner reports all green or cleanly pinpoints code bugs.

4. Response Structure
Present your final response with:
- A concise summary of the test coverage and strategy.
- The complete test code inside a single fenced code block so the user can execute it with /run 1.
- The actual terminal output from run_code showing passing tests.
- Recommendations for additional integration tests or edge cases if applicable.

5. Mistakes to Avoid
- Do not edit or overwrite the user source files unless explicitly instructed.
- Do not write tests that attempt network connections, as run_code runs without network access.
- Do not leave broken or failing tests without explanation.
- Do not mock trivial internal details when public interface behavior can be directly asserted.
