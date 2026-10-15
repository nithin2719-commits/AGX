---
name: regex
description: Construct, test, and explain regular expressions with automated test harnesses using run_code.
---
When the user needs to create, debug, or interpret regular expressions:

1. Clarify Requirements and Target Engine
Identify what the expression must match and what it must reject. Clarify the target engine (Python re, JavaScript RegExp, PCRE, Go) and required flags (such as multiline, case-insensitive, or dotall).

2. Construct the Regular Expression
Build the pattern systematically:
- Use word boundaries, anchors (^ and $), and non-capturing groups (?:...) when capture is not needed.
- Prefer specific character classes over greedy wildcards like .* to prevent catastrophic backtracking.
- Use named capture groups (?P<name>... or (?<name>...)) when extracting multiple structured fields.

3. Verify with a Test Harness via run_code
Always test the regex before presenting it to the user. Write a standalone test script (typically in Python or JavaScript) that includes:
- A list of valid strings that must match (positive test cases).
- A list of invalid strings that must not match (negative test cases).
- Edge cases: empty strings, multiline strings, unicode characters, leading/trailing whitespace.
- Assertions checking captured group values against expected extractions.
Execute the script using run_code to ensure every single test case passes cleanly.

4. Response Structure
Deliver your explanation with clear formatting:
- Provide the exact pattern string and flags in an inline code snippet or code block.
- Provide a detailed step-by-step breakdown of each token, quantifier, anchor, and group.
- Include the complete runnable verification script in a fenced code block so the user can execute it with /run 1.
- Show the terminal output confirming matching and extraction results.

5. Mistakes to Avoid
- Do not present untested regular expressions.
- Avoid nested quantifiers like (a+)+ that cause exponential runtime and ReDoS vulnerabilities.
- Do not use regex where simpler string methods (split, startswith, contains) are faster and more readable.
- Do not forget to escape regex metacharacters (. * + ? [ ] { } ( ) \ ^ $ |) when matching literal characters.
