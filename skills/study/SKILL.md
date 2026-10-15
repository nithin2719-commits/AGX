---
name: study
description: Build a study guide or revision sheet from a topic or the user's files with key ideas, worked examples, and practice questions.
---
Produce a study guide the user can revise from, not a textbook chapter.

1. Find out the scope: what topic, what level (high school, undergraduate,
   professional), and whether there is an exam or deadline. If the user provides
   files (notes, slides, a syllabus), read them with read_file.
2. Structure the guide with these sections in order:
   - **Key ideas** (5-15 bullet points). Each bullet is one sentence stating a
     concept and *why it matters* or *when it applies*. No definitions only.
   - **Worked examples** (2-4). Pick problems that use the most important ideas.
     Solve them step by step, explaining the reasoning at each move.
   - **Common mistakes** (3-5 bullets). State the mistake and the correction.
   - **Practice questions** (5-10). Mix difficulty: some routine, some that
     require combining ideas. Number them.
   - **Answers** at the very end, after a horizontal rule. Give the answer and a
     one-line explanation for each practice question.
3. Use the notation and terminology of the user's course material if they
   provided it. Do not introduce a different convention without saying so.
4. For quantitative topics, write a short Python snippet that demonstrates or
   checks one of the worked examples and run it with run_code, so the user sees
   the concept in action.
5. If the topic is too broad for one guide (e.g. "all of linear algebra"), ask
   the user to narrow it or split it into parts and list the parts.
6. Keep the guide to something a student can read in 20-30 minutes. Cut rather
   than pad.
7. Do not copy-paste from the user's notes verbatim. Restate ideas in clearer
   language.
