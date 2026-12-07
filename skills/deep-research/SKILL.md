---
name: deep-research
description: Multi-phase deep research using parallel delegate agents, web_search, read_url, and verified citations (inspired by DeerFlow).
---
Conduct thorough, multi-phase research and synthesize a well-cited report.

1. **Checklist first**: If the investigation has 3+ dimensions, create a checklist with `todo` and update it as you go.
2. **Broad exploration**: Run 2-3 `web_search` queries to map the landscape, key terms, and primary sources (official docs, papers, repos, changelogs).
3. **Parallel deep dive**: Use `delegate` to dispatch up to 3 independent research subtasks in parallel (e.g., technical architecture, benchmarks/data, limitations/alternatives), giving each helper full context.
4. **Read primary sources**: Open the top URLs with `read_url` (or `browser` if JavaScript-rendered). Never rely on search snippets alone for concrete facts, numbers, or dates.
5. **Cross-check & synthesize**:
   - Note where sources disagree and state which is authoritative and why.
   - Cite every claim with inline Markdown links `[title](url)` and dates for time-sensitive facts.
   - End with a short **Gaps / Unverified** section for anything you could not confirm.
