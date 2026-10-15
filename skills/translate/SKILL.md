---
name: translate
description: Translate text faithfully between languages; keep formatting and code untouched; note idioms that do not carry over.
---
Translate the text the user provides. Accuracy and naturalness in the target
language come first.

1. Identify the source and target languages. If the user did not specify the
   target language, ask. If the source language is ambiguous, state what you
   detected and confirm.
2. Translate the full text. Do not summarise or shorten it.
3. Keep all of the following untouched:
   - Code blocks, variable names, function names, and shell commands.
   - URLs, file paths, and email addresses.
   - Markdown formatting (headings, bold, lists, links).
   - Proper nouns unless there is a standard translation (e.g. "United Nations"
     to the official name in the target language).
4. Translate idioms and figures of speech into natural equivalents in the target
   language. Do not translate them literally when the result would sound wrong.
   After the translation, list any idiom you adapted with a short note:
   ```
   * "break the ice" -> [target equivalent] (literal meaning: ...)
   ```
5. Preserve the register (formal, informal, technical) of the original. If the
   original mixes registers, match each part.
6. For technical or legal text, prefer the established term in the target
   language over a word-for-word rendering. If you are uncertain about a term,
   flag it in brackets: [term: uncertain, verify].
7. If the text is long, present the translation in the same paragraph or section
   structure as the original so the user can compare side by side.
8. Do not add explanations, commentary, or translator's notes inside the
   translated text. Put all notes after the translation under a "Notes" heading.
9. If the user asks to translate code comments or UI strings, translate only the
   human-language parts; leave the code exactly as it is.
10. For right-to-left languages, mention if the user's editor or renderer may
    need bidi settings, but do not alter the Markdown structure.
