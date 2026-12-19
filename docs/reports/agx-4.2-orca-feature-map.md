# Orca → AGX feature map and build plan (2026-12-18)

Source: `stablyai/orca` (MIT, so ideas and even code could be reused with notice; AGX reimplements instead, in its own architecture). Orca is an Electron "agent IDE" of about 45,000 files plus a mobile app and a cloud service, so "everything" means: build each missing capability the AGX way, not port the app. Read, not run.

## Map
| Orca feature | AGX today | Plan |
|---|---|---|
| Orchestrate agents (split a task, workers in their own workspaces, results back) | `delegate` (read-only helpers), supervisor DAG, crews | **Stage 2a: built** (`agx workers run`) |
| Parallel worktrees | none (only git-worktree detection) | **Stage 2a: built** |
| Review AI output (diff, notes on lines, feedback to the agent) | approval diffs for single edits | Stage 2b: review a worker's diff in the web app, notes sent back as a follow-up task |
| Git integration (draft commit/PR, send failing checks back) | commit message from the diff, push | Stage 2c: PR draft from a worker branch; CI results fed back |
| Chat or Terminal, move between them | web chat, TUI, both share history | already covered |
| Orca CLI | `agx` CLI | extended: `agx workers` |
| Automations / Bot schedules | routines | already covered; Stage 3: triggers (PR opened, check failed, webhook) |
| Bot memory in Markdown (`SOUL.md`, `MEMORY.md`) | memory DB, project notes | Stage 3: readable and editable Markdown view of an agent's memory |
| Computer use | `computer` tool, now approval-gated and lock-aware | already covered |
| Dictation | voice session (Whisper, Kokoro) | already covered |
| Jump anywhere | Ctrl+K palette | already covered |
| Drag files to agents, rich previews | drop-to-attach | partly; Stage 4 |
| Mobile app, run anywhere (remote server, SSH, cloud VM) | phone web page, Telegram, WhatsApp, tailnet | Stage 4: device pairing (see device proposal); SSH hosts after that |
| Usage and accounts tracking | provider cooldown and latency | Stage 3: remaining quota per provider where the provider reports it |
| Design mode (click an element, copy HTML/CSS) | browser tool | Stage 4 |
| Split panes | single view | Stage 4 (UI) |
| Plugins | skills, MCP | covered by skills and MCP |
| Any CLI agent | claude, agy, opencode | Stage 3: generic CLI-agent adapter |
| Mobile emulator | none | not planned |
| Orca Bots in Slack, Linear, GitHub | Telegram, WhatsApp | Stage 5, and needs your accounts and tokens |

Each stage ends with tests and a report, and waits for your yes before the next. Nothing here is committed.

## Stage 2a: what exists now
`agx_env/agents/worktrees.py`, `agx workers`, `tests/test_worktrees.py` (16 tests, real git).

```
agx workers run "task one" "task two" [--repo FOLDER]   up to 4 workers at once
agx workers list                                        this repository's worker branches
agx workers diff <branch>                               what a worker changed
agx workers remove <branch>                             discard a worker's copy and branch
git merge agx/<name>                                    keep it (your decision, never automatic)
```
- Each worker gets its own git worktree on branch `agx/<task>` under AGX's private state folder, so workers cannot disturb each other or the repository you are in.
- Tools: read and search files, write and edit files, make folders, run sandboxed code. **No shell, no desktop, no browser, no MCP, no helpers of their own.** Writes need no question because they land in a throwaway copy.
- When a worker finishes, its work is committed on its branch and returned as a diff. A worker that fails without changing anything removes its own copy.
- After each worker the original repository's files, HEAD, branches and tags are compared with before. A change there is reported as an **escape**.
- Nothing is merged, pushed or applied automatically.

### Verified
- 16 tests on real git repositories: isolation, diff, parallel workers (three inside their worktrees at the same instant), one failure not losing the others, the worker limit, name collisions and `../` names, private folder, refusing to remove or diff anything that is not AGX's own worktree, escape detection.
- Mutation check: turning off the escape check, widening the approver, removing the path check or widening the tool list each fails a test.
- CLI run on a scratch repository: list, run, list, remove, bad usage; the original repository showed 0 changes.

### Not verified
- **A real model doing a real task.** This machine had no tool-capable model ready (no NVIDIA key, OVHcloud not answering), so workers could not be tried with one. The model path is the same `agent.run` AGX already uses, but how good the results are is unmeasured.
- The `write_file` and `edit_file` confinement to the worktree relies on AGX's existing path check; the escape check after each worker is the backstop, not a guarantee against a write that is undone before it finishes.
- Windows: not tested.
- A worker can still burn model quota; there is no budget cap yet.

## Stage 2b: the Workers page (built)
A **Workers** page in the web app (rail icon, `#/workers`), using AGX's existing look and tokens:
- Pick a repository (a git repository inside your home folder; known repositories are suggested), write up to four tasks, press **Start workers**. They run in the background and the page updates by itself; only one set runs at a time so a click cannot spend a model quota twice.
- Each worker appears as a card: its branch, how many files it changed, **Review changes** (coloured diff), **Keep**, **Discard**.
- **Keep** takes two presses (the second says "Confirm merge"), merges that branch into the branch you have checked out, then removes the worker's copy. It refuses if the repository has uncommitted changes or you are on a worker branch, and a conflicting merge is undone and left for review.
- Verified: 13 more backend tests (jobs, one-at-a-time, caps, merge, dirty tree, conflict, path rules), 8 real-browser tests (list, review, keep, discard, start with no model showing the honest error, outside-home refusal, phone width, every control named), screenshots at 1440 and 390 px, axe: only the same `page-has-heading-one` note every page already has.
- Not built yet: a **Stop** button for running workers (they end on their own after at most 14 steps), per-line review notes, PR drafting.

## The seven repositories added on 2026-12-18
| Repository | License | What it is | Use |
|---|---|---|---|
| `farion1231/cc-switch` | MIT | desktop manager for provider presets, MCP/skills/prompts sync across 19 coding tools, readable sessions, usage and quota | ideas; could reuse code with notice |
| `code-yeongyu/oh-my-openagent` (OmO) | **Sustainable Use License**: internal or non-commercial only, free non-commercial redistribution only | "ultrawork" plan-prove-verify loop, graph of agents, markdown memory with a cheap model beside the main one, tool-argument repair, parallel tool calls | **ideas only, no code**: its terms would bind AGX. Its README tells you to pipe a script from its site into bash; not done |
| `wshobson/agents` | MIT | 199 agents, 186 skills, 103 commands as Markdown with generators and evals | content can be imported with notice |
| `mksglu/context-mode` | **Elastic License 2.0** (source-available, not open source) | keep big tool output out of the model's context: sandbox plus SQLite full-text search, replies about 99% smaller | **ideas only, no code** |
| `iOfficeAI/AionUi` | Apache-2.0 | one GUI over 20+ CLI agents, custom assistants, teams | code reusable with NOTICE; ideas first |
| `rohitg00/agentmemory` | Apache-2.0 | persistent memory across agents: capture, keyword and semantic recall, handoff, a viewer to browse, edit and forget, recall with quoted evidence, import of session logs | code reusable with NOTICE; ideas first |
| `different-ai/openwork` | MIT outside `/ee`; **`/ee` is a separate enterprise license** | open Claude-Cowork alternative: share skills and MCP with a team, migrate a Cowork setup | MIT parts only; never touch `/ee` |

### What AGX already has, and the gaps
| Idea | AGX today | Plan |
|---|---|---|
| Usage, cost and quota per provider (cc-switch) | latency and rest timers only | **Stage 3a: a usage ledger and a Usage panel** (calls, tokens, errors, latency per provider and model; quota where the provider reports it) |
| Provider presets (cc-switch) | 13 providers, custom OpenAI-compatible endpoints | Stage 3b: a preset list in the settings panel |
| Readable sessions (cc-switch) | saved chats, tool steps shown | mostly covered |
| Sync MCP/skills into other tools (cc-switch, openwork) | skills and MCP inside AGX | Stage 3c: export/import a bundle; writing into other tools' config files only with an explicit preview |
| Memory viewer: browse, edit, forget, evidence-backed recall (agentmemory) | `memory_os` SQLite with backup and export, no viewer | **Stage 3d: a Memory page** |
| Import other agents' session logs (agentmemory) | none | Stage 3d |
| Keep big tool output out of context (context-mode) | spill files for large output | Stage 3e: index spilled output for search so the model asks instead of reading |
| Ultrawork loop, graph of agents (OmO) | supervisor DAG, crew goal loops | Stage 3f: an "ultrawork" mode that plans, proves each step and verifies; workers are already the parallel part |
| Tool-argument repair, parallel independent tool calls (OmO) | parallel only for read tools | Stage 3f |
| 199 agents / 186 skills (wshobson) | a few built-in skills | Stage 3g: a "Skills pack" install command that imports a chosen subset, with attribution |
| Generic CLI-agent adapter, custom assistants (AionUi) | claude, agy, opencode | Stage 3h |

Each stage ends with tests, the UI for it in the same look, and a report. Nothing is committed.

## Stage 3a: usage record and panel (built, uncommitted)
- Every tool-capable model call (`agent._stream_tools`, used by chat and by workers) is now recorded in `usage.json`, however it ends. Tokens are the provider's own when it sends them, otherwise an estimate of 4 characters a token; `counted_tokens` per model says how many were counted. Local models count as free; cloud models are not priced.
- Command Center, System tab: one row per model (calls, failures, tokens in/out, last latency, last used) and a note saying how much is estimated.
- Tests: `tests/test_usage_record.py`, `tests/test_web_usage.py`.

## Stage 3d: Memory tab (built, uncommitted)
- Edit in place, delete needs a second press, each memory shows its date, hits and pin.
- Import a notes file or chat log (`.md`, `.txt`, `.jsonl`) from the home folder: paragraphs (or a chat log's user messages) become memories, secrets scrubbed, at most 50 per import, 2 MB per file.
- Tests: `tests/test_memory_import.py`, `tests/test_web_memory.py`.
- Not built: semantic recall, and recall that quotes the source of a fact (memories do not store where they came from).

## Stage 3b to 3h and the voice sphere (built, uncommitted)
| Stage | What exists | Where | Tests |
|---|---|---|---|
| 3e search in big tool output | `search_spill` tool: SQLite full-text index over `state/spills`, passages with offsets for `read_spill_slice` | `agx_env/agents/spill_index.py`, `agent.py`, `core/security.py` (read-only list) | `test_spill_index.py` |
| 3b provider presets | 8 common OpenAI-compatible endpoints, added with one click; key goes to the config file, never into the list | `providers.PRESETS`, System tab | `test_provider_presets.py`, `test_web_presets.py` |
| 3h other CLI agents | register `claude -p {task}` style commands; a worker runs it in its own copy, no shell, stoppable; Workers page "Run with"; `agx workers agents`, `--agent` | `agx_env/agents/cli_agents.py`, `cli_worker_main.py` | `test_cli_agents.py`, `test_web_workers.py` |
| 3g skills pack | `agx skills pack list/install FOLDER`; copies only SKILL.md, records the source, keeps the licence in `THIRD_PARTY_NOTICES.md`; refuses links, bad names, no-licence sources. All 186 skills of wshobson/agents install | `agx_env/agents/skillpack.py` | `test_skillpack.py` |
| 3c bundles | export skills + MCP setup (secret values and trust marks left out); import previews first, applies only on request, never trusted, existing items only replaced when asked (their secrets kept) | `agx_env/core/bundle.py`, System tab, `agx bundle` | `test_bundle.py`, `test_web_bundle.py` |
| 3f ultrawork | worker mode: plan, do each step, prove it with a check that really ran code, one retry, then verify the diff against the goal; "passed, not proven" when no check ran | `agx_env/agents/ultrawork.py`, `worker_main.py --ultrawork`, Workers page checkbox, `agx workers run --ultrawork` | `test_ultrawork.py` |
| Voice sphere (web) | canvas globe of dust: ~900 points, loose dust, per-state colour and motion; level is the microphone while listening and the speaker's output (Web Audio analyser) while speaking; steady pulse, labelled as such, when the browser's own voice cannot be measured; Expand fills the window; reduced motion paints once | `web/app.js` `VSPHERE`, `web/app.css` | `test_web_sphere.py` |
| Dust sphere (TUI) | removed from the chat screen in 4.2.0 (see below); the voice screen keeps it as a globe | `agxui.DustSphere`, `agxtui.py` | `test_agxtui.py`, `test_tui_voice.py` |

### Not verified or not built
- Ultrawork has only run against a scripted model. How well a real model plans and checks is unmeasured.
- CLI agents: the four templates are starting points; their flags change between versions. AGX does not confine what another program does inside its worktree (only the check for changes to the original repository applies).
- The sphere's speaking level needs the audio to be playable through Web Audio; if the browser refuses, it pulses steadily. A real microphone and a real speaker were not used: tests give the sphere levels directly.
- The TUI has no voice, so its sphere follows the reply, not sound.
- Stage 4 (device pairing) is not built: it needs a security design and your accounts.

## 4.2.0 UI pass (2026-12-19): installed, then polished
Installed into `~/agent-team` with your approval (local branch `live/agx-4.2`; backup branch `backup/pre-4.2-install` and `~/agx-backups/2026-12-19-pre-4.2`). Then, from your feedback:

| What you said | What changed |
|---|---|
| "TUI looks shit, make it proper like before" | The braille blob that floated over the chat while a reply was written is gone: the chat screen is the old one again. The sphere lives only in `/voice`, now drawn as a dotted globe (five parallels, twelve meridians, a dim back half, dust drifting off) because loose dots read as noise at terminal sizes. Version reads 4.2.0. |
| "it should show the last chats, it is not showing" | Terminal welcome card: "Pick up where you left off", five chats numbered as `/load` knows them, with where (terminal, web, WhatsApp, Telegram) and when; `/resume` reopens the last one. Web home: the last three chats under the quick actions, one tap to open. Phone chats (titled by their first "hi") are named by the latest thing you asked in them, in both places and in the sidebar search. The assistant's own prompt now lists the six newest chats, so "what were we doing?" has an answer; `search_chats` finds what was said in them. |
| "cook the UI" (Alt+H) | Workers: the slow mode is a switch beside its explanation (the checkbox had been stretched across the row), a wrong repository is said under its field instead of as a page headline, and the empty page explains the three steps. Command Center: plain words instead of debug output (`Live`, `Local only · GPU 0.5 of 8 GB`, "Reads only / Edits files / Runs commands / Not run yet", "resting after errors, back in 30 s" instead of `circuit=open`), sentence-case buttons, idle agents no longer show a green dot. Sidebar headings in the text face. From Emil Kowalski's notes (the reference repo you gave): controls dip slightly when pressed, a stronger ease-out curve, dates instead of "40 d ago" after a week. Live voice button is a dotted sphere icon. |

Tests: `tests/test_recent_chats.py` (8), `tests/test_web_recent.py` (3); the TUI orb tests became one test that keeps the chat screen free of it.

### Then: "the dashboard still looks bloated"
The home had grown to a clock, six dials, three cards (Sound, Crew, Phone), five action buttons, three chat cards and the chat box: eleven boxes before you could type. Now it has one focal point and the chat box is the only box:

- the clock and greeting stay; under them one line, `Battery 87% · CPU 13% · Memory 43% · Disk 417 GB free · Wi-Fi 70% · Heat 88°` (tinted only when a reading needs you; it opens Computer)
- the last three chats as a plain list (icon, what it was about, where and when)
- gone from the home, still one click away: the dials and sound/screen controls (Computer), the crew (rail avatars, Crew), the phone (Phone), Lock/Screenshot/Free space/Draw (Ctrl+K)
- top bar: no second "Auto mode" pill (the chat box has it), no New chat button on the home (one is open), Settings only on a phone (the rail has it)
- rail: one Settings button instead of Look and Models & keys, which opened the same panel
- chat box: attach, kind, model and mode on the left; dictate, talk, read aloud and Send together on the right (Send stays right when a phone wraps the row)
- sidebar: ten chats in a row with one name fold into one row with a count; a search lists each
- Computer: the voice block says "Voice: ready" and what it is looking at; the sandbox/uv/docker chips left (System tab territory)

Tests: `tests/test_web_recent.py` (5), `tests/test_web_ui.py` arrival and no-rewrite checks moved from the dials to the line.

### Then: "I can't see the chats, This week and all, in my terminal; there is more space"
The terminal home showed five recent chats and left about twelve empty rows above the input box. Now the card's right side is "Your chats", grouped Today / Yesterday / This week / Earlier like the web sidebar, numbered as `/load` knows them (`/history`, `/load` and the home now reach 30 chats), with where and when in aligned columns, a blank line between days, and runs of one name folded to `×10`. The list fills the rows the window has (the home is told the screen height and never pushes the logo off; a short window gets the small mark instead of the big logo). "Start here" and "Ready" share the left side; the image engines stop after two lines with "+N more". `/history` prints the same grouped list.
Tests: `tests/test_recent_chats.py` (grouping, filling 36 and 50 rows without overflow, the small mark at 24 rows, folding, `/history`).
