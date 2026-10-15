---
name: diagram
description: Draw architecture, flow or sequence diagrams as Mermaid.
---
Turn a description or a codebase into a diagram.

1. If it is the user's project, read it first (list_files, read_file) and base the diagram
   on the real modules, not guesses.
2. Pick the type: flowchart (flowchart LR) for components and data flow, sequenceDiagram
   for a request over time, classDiagram for types, erDiagram for data, stateDiagram-v2
   for life cycles, gantt for schedules.
3. Write it in a fenced mermaid block. Keep labels short; group related nodes with
   subgraph; at most about 20 nodes - split larger systems into several diagrams.
4. Below the diagram, explain it in 3-6 bullets.

The dashboard renders mermaid blocks as diagrams and agx saves them as artifacts. Make sure
the syntax is valid Mermaid: put labels containing parentheses or punctuation in quotes.
