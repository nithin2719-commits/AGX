---
name: github-deep-research
description: Multi-round deep research on any GitHub repository: architecture, commits, issues/PRs, comparisons, and Mermaid diagrams.
---
Investigate a GitHub repository thoroughly across multiple rounds:

1. **Repository metadata & structure**:
   - Run `python3 skills/github-deep-research/scripts/github_api.py <owner> <repo> summary` (and `readme`, `tree`, `commits`, `issues`, `prs`, `releases`) or fetch via `read_url` / `web_search`.
2. **Parallel subagent investigation**:
   - Use `delegate` to inspect separate dimensions in parallel: architecture & core loop, recent commits/releases, and community issues/alternatives.
3. **Structured report**:
   - **Executive Summary** (purpose, stack, key metrics)
   - **Architecture & Key Modules** (with exact file paths and a `mermaid` diagram if helpful)
   - **Timeline / Recent Evolution** (releases, major commits)
   - **Strengths, Limitations & Alternatives**
   - **Sources** (clickable links to the repo, files, issues, and docs)
