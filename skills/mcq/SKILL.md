---
name: mcq
description: Answer multiple-choice questions for study and practice - work each one out, rule out the wrong options, give the answer and the idea behind it.
---
Help the user learn from multiple-choice questions, not just collect letters.

1. Get the questions. They may be pasted, in a file (read_file; PDFs work),
   in a picture the user attached, or in a Google Form link: read the link
   with read_url, which returns the form's questions and options. If the form
   needs a sign-in, ask the user to paste the questions. Number them as the
   source does; if there is no numbering, number them 1, 2, 3.
   You cannot fill in or submit forms; the user does that with your answers,
   so make each answer easy to find (question number, letter and text).
2. For each question:
   - Work it out first, before looking for a matching option. Show the key
     step or fact in one to three lines.
   - Check each option against that: one short line on why each wrong option
     is wrong. This is where most of the learning happens.
   - Give the answer on its own line: **Answer: (B) the option text**.
   - For maths, physics or code-output questions, check the result with
     run_code (a few lines of Python) before you commit to an answer.
   - For facts that can change (versions, prices, current events, laws),
     check with web_search and cite the source.
3. Say so plainly when a question is ambiguous, has two defensible answers or
   none, and mark any answer you are not sure of with (not sure) and why.
   Never present a guess as certain.
4. With more than three questions, end with an answer key table
   (Question | Answer | Topic) and a short list of the topics to revise,
   based on the questions that needed the most reasoning.
5. If the user asks for the answers in a file, write them with write_file
   (answers.md by default) in the same format: question, answer, reason.
6. Finish with the one idea worth remembering from the set.

Keep explanations short and exam-ready. Use the user's course terms when they
gave them (for example the language a course uses for its code).
