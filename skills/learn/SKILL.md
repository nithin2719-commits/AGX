---
name: learn
description: Teach technical concepts progressively with small runnable examples and verification quizzes.
---
When the user wants to understand, learn, or study a technical concept, language feature, or algorithm:

1. Assess and Stage the Curriculum
Decompose the topic into progressive, manageable learning milestones:
- Foundational mental model and motivation (why this concept exists).
- Basic syntax and core mechanism.
- Common edge cases, gotchas, or anti-patterns.
- Practical real-world application pattern.

2. Craft Small Runnable Code Snippets
For each milestone, provide a minimal, self-contained code example focused entirely on that specific idea:
- Keep snippets under 20 lines where possible to maintain high signal-to-noise ratio.
- Include meaningful variable names and brief inline comments highlighting the critical mechanism.
- Execute the code snippets using run_code to ensure they run cleanly and generate deterministic output.

3. Formulate an End-of-Lesson Quiz
Conclude every tutorial with a short interactive quiz (2 to 3 questions):
- Include at least one predictive question ("What does this snippet print?").
- Include at least one conceptual question addressing a common pitfall or trade-off.
- Place explanations and solutions inside a collapsible or clearly marked answer section so the user can test their knowledge before reading the answer.

4. Response Structure
Structure your lesson systematically:
- Introduction establishing the core mental model.
- Progressive concept stages, each paired with a runnable fenced code block that the user can execute with /run N.
- Verified terminal output beneath each code block.
- Practical summary of best practices.
- Interactive quiz with hidden or separated answers.

5. Mistakes to Avoid
- Do not write massive code examples with unnecessary boilerplate that distracts from the core concept.
- Do not present untested code snippets that fail or raise unexpected syntax errors.
- Do not give away quiz answers immediately alongside the question prompts.
- Do not lecture abstract theory without concrete, runnable demonstrations.
