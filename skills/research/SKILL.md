---
name: research
description: Answer a question with several web searches, read the sources, and cite them.
---
Research properly instead of answering from memory.

1. Break the question into 2-4 sub-questions.
2. For each, call web_search with a specific query. Prefer primary sources (official docs,
   papers, changelogs, the organisation's own site) over blogs and forums.
3. Open the 2-4 most useful results with read_url. Do not trust snippets alone for facts.
4. Note where sources disagree and say which you trust and why.
5. Write the answer: a short direct answer first, then the details, each claim followed by
   its source as a Markdown link. Give dates for anything that changes over time.
6. End with what you could not verify.

Never invent a source or a link. If search finds nothing useful, say so.
