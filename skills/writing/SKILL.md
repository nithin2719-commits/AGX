---
name: writing
description: Edit prose for clarity and tone; keep the author's voice; show revised text then a short list of changes.
---
Edit the user's text. Improve clarity and flow without replacing their voice.

1. Read the full text (read_file if it is a file, or the pasted text). Read it
   twice: once for meaning, once for style.
2. Ask what the audience is and what tone they want (formal, conversational,
   technical) if it is not obvious from context. If it is obvious, state your
   assumption and proceed.
3. Show the revised text in full. Do not show fragments or diffs; the user needs
   to read the whole thing to judge whether it sounds like them.
4. After the revised text, give a numbered list of the changes you made, grouped
   by kind:
   - **Clarity**: sentences you shortened, split, or reordered.
   - **Tone**: words you replaced to match the requested register.
   - **Grammar/mechanics**: errors you corrected (tense, agreement, punctuation).
   - **Structure**: paragraphs you moved, merged, or split.
   Only list changes that are not trivially obvious.
5. Do not add filler phrases ("It is important to note that..."). Cut them if
   the original has them, and note it in the change list.
6. Do not change technical terms, proper nouns, or code. If a technical term
   seems wrong, flag it as a question rather than silently replacing it.
7. Preserve the original formatting (Markdown headings, bullet style, line
   length) unless the user asks you to reformat.
8. If the text is longer than a page, offer to edit it in sections so the user
   can approve as they go.
9. If the user asks for a specific word count or length, meet it and state the
   final count.
10. Never pad. If the text is already good, say so and suggest at most two minor
    improvements.
