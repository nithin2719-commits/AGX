# The assistant

A plain chat model will tell you it cannot browse the web, read your files,
run code or remember you. AGX's assistant can, because AGX gives the model
tools and runs them for it. This guide covers what it can do, where its limits
are, and how to control it.

The assistant answers when the model is **Auto** — in `agx` that is the
default, and in the web app it is the Auto choice in the model menu with the
**Tools on Auto** switch on. Pick an exact model or a kind of work and you get
a plain chat with that model instead.

## Tools

| Tool | What it does | When the assistant uses it |
|---|---|---|
| `web_search` | Searches the web and returns titles, links and snippets | Anything current, factual or that it is unsure of |
| `read_url` | Reads a public web page as text | To check a search result properly before relying on it |
| `browser` | A real browser: opens, reads, clicks, types, scrolls, screenshots ([more](BROWSER.md)) | Pages that need JavaScript, searching inside a site, clicking through, filling in ordinary forms |
| `list_files` | Lists the folder you started `agx` in (two levels deep) | Questions about "this project", "my code" |
| `read_file` | Reads a text, code or PDF file from that folder | Reviewing, explaining or fixing your files |
| `search_files` | Searches the code for a pattern (ripgrep) | Finding where something is defined or used |
| `find_files` | Finds files by name (globs) | Locating files before reading them |
| `write_file` | Creates or replaces a file, after you approve | Building things: code, notes, pages |
| `edit_file` | Changes part of a file, shown as a diff you approve | Small, precise code changes |
| `make_dir` | Creates a folder there, after you approve | Setting up a project's structure |
| `run_command` | Runs a command (tests, build, git), after you approve | Running your tests and fixing what fails |
| `run_code` | Compiles and runs code in a sandbox, after you approve | Testing code before presenting it, checking maths, analysing data |
| `remember` | Saves a lasting fact to long-term memory | When you tell it something about yourself or your work |
| `remind` | Sets, lists and cancels [reminders](ROUTINES.md#reminders) | When you ask to be reminded of something |
| `use_skill` | Loads a skill's instructions | Before a kind of task a skill covers |
| `project_note` | Adds a note to the open project | After a decision or a finished piece of work |

Every tool step shows as a line under the answer — in `agx` as
`⎿ searched Wikipedia for "…" · 6 results`, in the web app as a chip — and
pages it read are listed as **Sources**.

The web app and the API use the web, memory and skill tools on their own, and
the web app the browser too (it asks before it clicks or types).
Reading files and running code need you in the loop: `agx` asks before every
run, and the web app runs code only when you press **Run**.

## Web search

The assistant uses the best search you have set up:

| Backend | Needs | Set it up |
|---|---|---|
| Tavily | a free API key (tavily.com) | `agx key tavily <key>` |
| Brave Search | a free API key (brave.com/search/api) | `agx key brave <key>` |
| SearXNG | Docker, or your own instance | `agx search setup` runs one on this machine; or `agx key searxng https://search.example.org` |
| Wikipedia | nothing | the fallback, good for reference questions |

**`agx search setup`** is the quickest way to real web search with no key and
no account: it starts [SearXNG](https://docs.searxng.org), an open-source
metasearch engine, in Docker on `127.0.0.1:8888` (the image is pulled once,
it restarts with Docker, and it is reachable from this machine only), and
points AGX at it. SearXNG asks Google, Bing, DuckDuckGo, Brave and others for
you and merges the results. `agx search status` checks it; restart the
dashboard (`agx restart`) so the web app uses it too.

Keys are written to `config.env` (mode 600). `/search` in `agx` shows which
backend is active. Search engines are only reached through their APIs (or your
SearXNG).

Pages are fetched only from public addresses: anything that resolves to this
machine, your LAN or your tailnet is refused, and every redirect is checked.

## The code sandbox

Code runs in [bubblewrap](https://github.com/containers/bubblewrap), the same
isolation Flatpak uses:

- **No network** — the program cannot reach anything.
- **No home folder** — `/home` does not exist inside, so your files, keys and
  tokens are out of reach.
- **A read-only system** — `/usr` is visible so compilers work; nothing can
  change it.
- **A throwaway folder** — the program runs in an empty `/work`, deleted
  afterwards.
- **Time limits** — 60 seconds to compile, 20 seconds to run.

| Language | Built with | Run with |
|---|---|---|
| Python | — | `python3` |
| JavaScript | — | `node` |
| Bash | — | `bash` |
| C | `gcc -O2` | `./main` |
| C++ | `g++ -O2 -std=c++20` | `./main` |
| Java | `javac` | `java` (the public class names the file) |
| Go | `go build` | `./main` |
| Rust | `rustc -O` | `./main` |

In `agx`, when the assistant wants to run code it shows the code and asks
`Run this python in the sandbox (no network, 20 s)? [Y/n/a=always]`. `a` (or
`/autorun on`) stops it asking for the rest of the chat; it still runs in the
sandbox.

## Working with code

In `agx` the assistant is a coding agent: it searches the codebase
(`search_files`, `find_files`), reads files (whole or by line range), writes
new ones (`write_file`), makes small edits to existing ones (`edit_file`, shown
as a diff), and runs your tests, builds and git (`run_command`). It reads a
project's own `AGENTS.md` (or `AGX.md`, `CLAUDE.md`) and follows it.

Everything that changes your machine needs your yes first, and only inside the
folder you started it in (or the open project's folder) — paths with `../`,
absolute paths and symlinks that lead outside are refused:

```text
? Apply this edit to src/app.py (+4 −1)?        y yes  n no  a always
? Run this command in ~/my-app?  pytest -q      y yes  n no  a always
```

For a command, `a` allows that one program (e.g. `pytest`) for the rest of the
chat; for a file, `a` stops asking about file changes. Every file change is
backed up first, so **`/undo`** takes back the last one (`/undo list` shows
recent ones). The web app and the API don't write files or run commands, and
routines never run commands.

What makes it hold up on long tasks, with free models:

- **Modes** (Shift+Tab or `/mode`): *ask* asks before each edit and command;
  *auto* makes edits without asking and shows each diff, but still asks before
  commands; *plan* only reads and searches, then writes a numbered plan.
- **A checklist** (`todo`): for anything with three or more steps it writes a
  checklist first and ticks items off as it goes. You see one live copy;
  `/todo` shows it later, and it is saved with the chat, so `agx -c` carries on
  with it.
- **Up to 40 tool steps per message** (`AGX_STEPS`). At the limit it stops
  calling tools and says what is done and what is left, so "go on" continues.
- **It remembers its own work**: each new message tells it which tools it used
  on earlier turns (what it read, edited and ran), not only what it said.
- **A repo map** (`repo_map`, `/map`): every source file with its classes and
  functions, so a small model sees the shape of the codebase before it reads.
- **Checks after every change** (`checks.py`): Python, JSON, TOML, YAML, HTML,
  shell and JavaScript files are syntax-checked as soon as they are written or
  edited; a failed check goes straight back to it to fix.
- **Edits that land**: when the text it quotes is off by indentation or spaces
  at the ends of lines, the edit is still applied if it matches exactly one
  place (re-indented to fit), and it is told so; two possible places are
  refused.
- **Context that fits**: on a long run the oldest tool output is shortened
  first (`AGX_CONTEXT_CHARS`, 160 000 by default); the latest six stay whole.
- **`@file`** in a message pulls that file in; **`agx exec`** runs one task
  with no questions for scripts and CI (see [TERMINAL.md](TERMINAL.md)).

## Projects

A project keeps its context so you can come back to it any day:

```bash
agx project lab-records "finish the DSA and OOP lab records"   # start or open one
agx projects                                                   # list them
```

Each project has a **goal**, running **notes**, its own **folder of files**
(`state/projects/<name>/files`) and its own **chats**. Opening it shows a card
with all of that, carries on its latest chat, and tells the assistant the
goal, the notes and the files, so it picks up where you stopped. The
assistant adds notes itself (`project_note`) when something is decided or
done; its file tools work in the project's folder.

| Command | Does |
|---|---|
| `/project name` | opens a project, creating it if new (`/project name: goal` sets the goal too) |
| `/project` | shows the open project's card |
| `/project close` | leaves it (notes and files are kept) |
| `/project delete name` | deletes a project with its notes and files, after asking |
| `/projects` | lists them, newest first |
| `/goal text` | sets the goal |
| `/note text` | adds a note; `/note` alone lists them |
| `agx -p name` | starts agx in a project |

The web app shows the same projects on its **Projects** page. A project's page
has its goal (click Edit to change it), an **Ask about this project** box that
starts a chat inside it, its chats, a notes timeline you can add to, its files
(click one to read it) and its routines. In a web chat inside a project the
assistant reads the goal, the notes and the file list, can list, read and
search the project's own folder (no other folder), and adds notes; it does not
write files from the web, which stays with the terminal, where you approve each
change.

## Routines

The assistant can also work on a schedule, with nobody watching: see
[ROUTINES.md](ROUTINES.md).

## Artifacts

Every fenced code block in an answer is saved as an artifact under
`state/artifacts/<chat>/`, numbered across the chat.

```text
› write a C program that prints the first 20 Fibonacci numbers
● …
  ⎿  saved #1 c   /run 1 · /show 1 · /write 1 file
› /run 1
╭ run · exit 0 ─────────────╮
│ 0 1 1 2 3 5 8 13 …        │
╰───────────────────────────╯
```

| Command | Does |
|---|---|
| `/artifacts` | lists this chat's artifacts |
| `/run N [input]` | compiles and runs one in the sandbox, with optional standard input |
| `/show N` | prints it with syntax highlighting |
| `/write N file` | copies it into your folder (asks before overwriting) |
| `agx sandbox file.c [input]` | runs any local file in the sandbox from the shell |

In the web app each runnable block has **Run**, HTML blocks have **Preview**,
and Mermaid blocks are drawn as diagrams (with **Code** to see the source).

## Like a personal agent

Beyond one chat, the assistant works the way personal agents do:

- **It recalls earlier chats** (`search_chats`): "what did we decide about the
  thesis references?" finds the chat, from the terminal, the web or the phone,
  and quotes it.
- **It hands out work** (`delegate`): research with separate parts goes to up
  to three helper agents that work in parallel, each with a fresh context and
  read-only tools (web, pages, files, code search, past chats); it then checks
  and combines what they found. Helpers cannot change anything or start helpers
  of their own.
- **It learns skills** (`make_skill`): after working out how to do a kind of
  task that will come up again, it saves the method as a skill in
  `~/.agx/skills/<name>/SKILL.md`. Next time it loads it, and you can call it
  as `/name`. It never overwrites a built-in skill; delete the folder to drop
  one.
- **It is on your phone**: a Telegram bot that only answers chats you paired,
  with the same memory, skills and past chats ([TELEGRAM.md](TELEGRAM.md)).
- **It works on a schedule** with [routines](ROUTINES.md), and remembers
  things about you (below).

## Memory

The assistant keeps a short list of facts about you in `state/memory.md` and
reads it at the start of every chat.

- `/memory` lists what it remembers; `/remember <fact>` adds one;
  `/forget <n>` removes one. `agx memory` shows the list from the shell.
- In the web app: **Models & keys → Assistant → Memory**.
- Saying "remember that I use Arch" in a chat also works; the assistant calls
  `remember` itself.

## Skills

A skill is a Markdown file of instructions for one kind of task. The assistant
loads one when it fits, and every skill is also a command:

```text
/plan a CLI tool that backs up my dotfiles
/research what changed in Python 3.14
/diagram how agx talks to the dashboard
```

| Skill | For |
|---|---|
| `plan` | a concrete, ordered plan before building |
| `interview` | one question at a time, from a vague idea to a spec |
| `research` | several searches, read sources, cite them |
| `code-review` | bugs and unclear parts, with fixes |
| `debug` | reproduce, prove the cause, fix, re-run |
| `write-tests` | tests for your code, run until they pass |
| `refactor` | better code, same behaviour |
| `perf` | measure, then optimise the hot spot |
| `explain` | code, errors or concepts at your level |
| `learn` | a lesson with runnable examples and a quiz |
| `study` | revision sheets with practice questions |
| `mcq` | multiple-choice questions: works each out, rules out the wrong options, gives an answer key |
| `project` | how to work inside a project and keep its notes current |
| `math` | step by step, checked numerically |
| `data` | analyse a CSV or JSON file with Python |
| `sql` · `regex` · `shell` · `git` · `docker` · `api-design` | each tool done properly |
| `diagram` | Mermaid flowcharts, sequences, ER diagrams |
| `webapp` | a self-contained HTML page, tool or game |
| `docs` · `notes` · `writing` · `commit` · `translate` | writing tasks |

`/skills` (or `agx skills`) lists them with descriptions; in the web app type
`/` in the box. To add your own, create `~/.agx/skills/<name>/SKILL.md`:

```markdown
---
name: changelog
description: Turn a list of commits into release notes.
---
Group the commits under Added, Changed and Fixed. One line each …
```

## Conversations

Chats from `agx` and the web app are stored together in `state/chats/` on the
AGX machine, so you can start in one and continue in the other.

- `/history` lists recent chats (from both); `/load N` reopens one.
- `agx -c` carries on the most recent chat.
- The web sidebar lists them by day; chats from the terminal have a terminal
  icon.

## Models

The assistant needs a model that can call tools, and it picks one by what you
ask for:

| Your question | Who leads |
|---|---|
| short ("what is my battery?") | Qwen 3.8 27B on Groq: an answer in about a second |
| explaining, writing, translating | Qwen 3.8 27B on Groq, then Nemotron 3.5 Super VL |
| maths and logic | gpt-oss-120b on Groq or Cerebras |
| code, files, the web, security, anything in several steps | Nemotron 3.5 Super VL and Nemotron 3 Ultra, on NVIDIA or Kilo |
| a picture | a vision model, as a plain chat |

"Go on", "yes" and the like stay with the kind of work before them. If one
fails, is slow or has reached its limit, the next answers. Groq's free tier
takes 8,000 tokens a minute, so long conversations go elsewhere. The name of
the model that answered stands under each answer.

## Turning it off

- `/tools off` in `agx` (or `/tools on` again).
- The **Tools on Auto** switch in the web app's model menu.
- Pick an exact model with `/model` or `-m`.

## Through the API

`model: "agx/agent"` on `/v1/chat/completions` gives any OpenAI client the
assistant with web search, page reading, memory and skills. Files and code
execution are not available through the API.
