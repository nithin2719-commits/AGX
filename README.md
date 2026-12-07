<div align="center">

<img src="assets/banner.png" alt="AGX: every free AI model, image generation and a crew of coding agents, in your terminal, your browser and one OpenAI-compatible API" width="100%">

<br>

[![ci](https://img.shields.io/github/actions/workflow/status/nithin2719-commits/AGX/ci.yml?style=flat-square&label=ci&labelColor=1b2233&color=4f8cff)](.github/workflows/ci.yml)
[![license](https://img.shields.io/badge/license-MIT-1b2233?style=flat-square&labelColor=1b2233&color=4f8cff)](LICENSE)
[![python](https://img.shields.io/badge/python-3.10%2B-1b2233?style=flat-square&logo=python&logoColor=white)](#install)
[![api](https://img.shields.io/badge/API-OpenAI--compatible-1b2233?style=flat-square)](docs/API.md)
[![cost](https://img.shields.io/badge/cost-%240%20%C2%B7%20free%20tiers%20only-1b2233?style=flat-square)](#models)

**An AI agent on every free model tier: it codes, uses a real browser, and you steer it from your phone.<br>No per-token bills: free tiers and your own machine only.**

[Install](#install) · [Why AGX](#why-agx) · [Assistant](#the-assistant) · [Browser](#a-real-browser) · [Remote control](#remote-control) · [Routines](#routines) · [Terminal](#the-terminal) · [Web](#the-dashboard) · [API](#the-api) · [Models](#models) · [The crew](#the-crew) · [Docs](docs/)

<br>

<img src="assets/terminal.gif" alt="agx opening full screen: the AGX logo at the top left jumps in letter by letter and bobs in a wave, under it a welcome card with commands, ready models and recent chats, and the input box pinned at the bottom" width="760">

</div>

---

AGX gathers the free tiers of NVIDIA NIM, OpenCode Zen, OpenRouter, OVHcloud,
Hugging Face, GitHub Models and more — plus Ollama on your own machine — behind
one router that picks the best model for the job and quietly falls back when one
is busy, slow or out of quota. You reach it three ways:

| | |
|---|---|
| **`agx`** in your terminal | An assistant that searches the web, reads and creates your files, runs code in a sandbox, keeps projects and remembers you; images drawn inline (kitty, Ghostty, WezTerm); 28 skills as slash commands. |
| **The dashboard** at `localhost:8765` | A chat app with image mode, a gallery, model and key management — and the control room for your agent crew. |
| **`/v1`** | An OpenAI-compatible API. Point any OpenAI SDK, opencode, or your own scripts at it and every free model is one `base_url` away. |

Nothing here spends money: providers are used on their free tiers only, and
AGX already works with no keys at all (OpenCode Zen for chat, Pollinations for
images). A free NVIDIA key adds the fastest models and FLUX image generation.

## Why AGX

- **It costs nothing.** Every model and image comes from a free tier or your own
  machine, behind one router that picks the best one and falls back when one is
  busy, slow or out of quota. It even works with no keys at all.
- **It writes code, not just chat.** A coding agent that searches your codebase,
  edits files as diffs you approve, runs your tests and git, and can undo its
  own changes — plus web search, a sandbox, memory and 28 skills.
- **It uses a real browser.** Chromium, driven like a person: it opens pages,
  clicks, types, scrolls and takes screenshots, and asks you once per site
  before it acts. [More](#a-real-browser)
- **Start at your desk, finish on your phone.** `/rc` hands a running terminal
  session to Telegram or the web app: watch each step, approve commands and
  edits with a tap, send the next message. [More](#remote-control)
- **Real web search with no key.** `agx search setup` runs your own SearXNG
  (Google, Bing, DuckDuckGo and more) in Docker, on this machine only.
- **Any MCP server's tools.** `agx mcp add <name> <command>` connects GitHub,
  databases, Notion, draw.io or your own tools; it asks before each call that
  can change something. [More](docs/MCP.md)
- **It keeps your work.** Projects hold a goal, notes, files and chats, so you
  pick up any day where you stopped, in the terminal or the web app.
- **It works while you don't.** [Routines](#routines) run on a schedule:
  "every day at 8am, put today's AI news in brief.md".
- **It's a personal agent.** Text it on [Telegram](docs/TELEGRAM.md) or your own
  [WhatsApp](docs/WHATSAPP.md); it recalls your earlier chats, splits research
  across helper agents working in parallel, and saves what it learns as new
  skills.
- **One install, three ways in.** A full-screen terminal app, a web app with
  image mode and a gallery, and an OpenAI-compatible API for anything else.
- **Pictures too.** FLUX images in seconds, drawn right in the terminal.
- **Many models, one glance.** [Compare](#compare-models) the same prompt across
  several free models at once and keep the answer you like best.

## Install

```bash
curl -fsSL https://raw.githubusercontent.com/nithin2719-commits/AGX/main/install.sh | bash
```

or clone it yourself:

```bash
git clone https://github.com/nithin2719-commits/AGX.git ~/agx
cd ~/agx && bash install.sh
```

`install.sh` puts `agx` on your `PATH`, runs the dashboard as a user service and
tells you what is missing (`AGX_HOME` picks the folder, `AGX_NO_SERVICE=1`
skips the service). Update any time with `agx upgrade` (`agx upgrade --check`
just looks). Then:

```bash
agx                                  # chat in the terminal
agx img "a neon ramen stall in the rain" -a 16:9
open http://localhost:8765           # the dashboard
```

Optional, each adds more: [`opencode`](https://opencode.ai) (nine free models,
no key), a free [NVIDIA key](https://build.nvidia.com) (Nemotron, Qwen Coder,
FLUX), [Ollama](https://ollama.com) (private local models). Keys go in through
the dashboard's **Models & keys** panel and are stored in `config.env` (mode 600).

---

## The assistant

On Auto, AGX is not just a chat model: it has **tools** and uses them.

- **Web search and reading pages**, with the sources listed under the answer:
  your own SearXNG (`agx search setup`, no key), Tavily or Brave with a free
  key, or Wikipedia with nothing set up.
- **A real browser** for pages that need one: it clicks, types and takes
  screenshots, and asks before it acts on a site ([below](#a-real-browser)).
- **Outside tools over MCP**: connect any MCP server (`agx mcp add`, or paste a
  Claude Desktop `mcpServers` block into `~/.agx/mcp.json`) and its tools are
  the assistant's too, each call shown to you first unless the server marks the
  tool read-only ([docs/MCP.md](docs/MCP.md)).
- **Your files**: it lists and reads the folder you started `agx` in, PDFs too.
- **A code sandbox**: Python, JavaScript, Bash, C, C++, Java, Go and Rust run
  in bubblewrap with no network and no access to your home folder, only after
  you say yes (`agx`) or press **Run** (web).
- **Artifacts**: every code block it writes is saved; `/run 1` compiles and
  runs it, `/show 1` prints it, `/write 1 main.c` puts it in your folder.
- **Memory**: it remembers what you tell it about yourself across chats.
- **28 skills**, each also a command: `/plan`, `/research`, `/debug`, `/mcq`,
  `/code-review`, `/write-tests`, `/diagram` (drawn as a Mermaid diagram in the
  web app), `/webapp`, `/learn`, `/study`, `/sql`, `/git` … and your own in
  `~/.agx/skills`.
- **A coding agent**: searches the codebase and maps it, writes and edits files
  as diffs, runs your tests and git, reads your `AGENTS.md`, and `/undo`s its last
  change. <kbd>Shift</kbd>+<kbd>Tab</kbd> switches **ask** / **auto** (edits
  without asking) / **plan** (changes nothing); it keeps a live **checklist** on
  long tasks, syntax-checks every file it touches, works up to 40 steps per
  message, and `@file` pulls a file into a message. `agx exec --yes "fix the
  failing tests"` does a task with no questions, for scripts and CI.
- **Projects** that keep a goal, notes, files and chats together:
  `agx project lab-records` picks up where you stopped, any day, and the web
  app's Projects page shows the same ones.
- **Saved conversations** shared by the terminal, the web app and Telegram, and
  searchable by the assistant itself.
- **Helper agents** for research with several parts, and **skills it writes
  itself** (`~/.agx/skills`) once it has worked out how to do something.

<img src="assets/terminal-coding.png" alt="agx in auto mode after a task: a ticked-off checklist, the variance and stdev functions it added, the four tests it wrote and the passing test run, on a free NVIDIA model" width="100%">

Everything about it is in [docs/ASSISTANT.md](docs/ASSISTANT.md).

## A real browser

The assistant drives Chromium like a person: it opens pages (JavaScript apps
too), clicks, types, picks from lists, scrolls, uses tabs and takes
screenshots. Each step it reads the page's text and a numbered list of what can
be clicked or typed into, then acts on the numbers.

<img src="assets/web-browser.png" alt="The web chat: asked to switch GitHub Trending's language filter to Rust, AGX opened the page, asked 'May AGX click the button Language: Any on github.com?' (allowed for this site), typed Rust into the filter, clicked the Rust option and listed the top three Rust repositories, in 38 seconds on a free NVIDIA model" width="100%">

- **It asks before it acts.** Reading is free; the first click or typing on a
  site asks you (y / always for that site / n), in the terminal, the web app or
  on Telegram.
- **You sign in, not the model.** It never types passwords: `agx browser show`
  puts the browser on your screen, you sign in once, and it stays signed in.
- **Watch it work** with `agx browser show`, or get a `/shot` on your phone.
- **Guard rails:** it stays off your LAN, tailnet and localhost (so a page
  cannot steer it into your router or AGX's own dashboard), stops to ask before
  spending money or posting in your name, and only reads tests, quizzes and
  graded forms; it does not fill them in.

One browser (its own profile in `~/.agx/browser`) is shared by the terminal,
the web app, Telegram and routines. More in [docs/BROWSER.md](docs/BROWSER.md).

## Remote control

Start a task in the terminal, walk away, finish it from your phone:

```bash
agx rc                     # or /rc in a running agx
```

Your phone follows the session (Telegram, or the web app's **Remote** page):
each step as it happens, the answers, and every question (*Run this command?*,
*Apply this edit?*, *Click “Sign in” on github.com?*) with **Yes / Always / No**.
The first answer wins, a key in the terminal or a tap on the phone. What you
send from the phone is agx's next message.

<table>
<tr>
<td width="68%"><img src="assets/web-remote.png" alt="The Remote page on a desktop: the shop session, an edit to shop/cart.py shown as a diff and allowed from Telegram, the test command allowed from Telegram, the passing run, and agx's explanation of the fix"></td>
<td width="32%" align="center"><img src="assets/remote-phone.png" alt="The Remote page on a phone: a message sent from Telegram, the steps so far, and the question Run this command in ~/shop? with the command and Yes, Always and No buttons"></td>
</tr>
<tr>
<td align="center"><sub>A real session: two failing tests fixed by a free model, every step approved from the phone.</sub></td>
<td align="center"><sub>The same session on a phone, at the moment it asks.</sub></td>
</tr>
</table>

More in [docs/REMOTE.md](docs/REMOTE.md).

## Watchers

Routines run on a clock; watchers run when something changes on your machine.
Point one at a folder with a task, and when files appear or change there the
assistant reads them, does the task and sends you a desktop notification:

```bash
agx watch add invoices ~/Downloads "say what each new file is and its key number or date" --glob '*.pdf'
agx watch add notes ~/Notes "summarise what changed in one line" --change
agx watchers                     # what is watched and what happened last
```

A watcher starts from what is already in the folder, so only later changes
fire. It waits for a file to finish downloading, runs at most every 45 seconds,
and is read-only: it reads the files and the web but never writes files or runs
commands. Only folders inside your home directory can be watched. Each run is
saved as a report (`agx watch log <name>`).

## On your phone

Make a bot with @BotFather, then:

```bash
agx telegram setup <token>     # checks and saves it
agx telegram pair              # a six-digit code: send it to your bot
```

Now you can text your AGX from anywhere: ask, `/img` a picture, send a photo
with a question, `/run` a routine, `/shot` to see its browser. It can use the
browser on your computer and asks with buttons before it clicks or types. Only
paired chats are answered, and the phone assistant itself never writes files
or runs commands; for that, [remote control](#remote-control) lets you approve
a terminal session's steps with a tap. More in [docs/TELEGRAM.md](docs/TELEGRAM.md).

Prefer WhatsApp? AGX links to your own WhatsApp as a device (scan a QR, like
WhatsApp Web) and answers your "message yourself" chat — never your real
conversations with other people:

```bash
agx whatsapp setup             # installs a small helper
agx whatsapp pair              # scan the QR from WhatsApp > Linked devices
```

Or link it from the web app's **Phone** page (or `/phone link` in agx), where the QR appears on screen.
The web app's **Computer** page (and `/pc` in agx) shows the machine's health and has its everyday
controls, and the assistant can use them too: ask for a screenshot or the volume in plain words.
Send code in a ``` block and it runs in the sandbox and replies with the output
in about a second, no model involved; quick words like `lock`, `vol 40` or
`battery` skip the model too. `/shot` sends a picture of your desktop, `/img` draws one. Running commands on
your computer is off until you turn it on (`agx whatsapp commands on`), and then
every command waits for you to reply *yes* / *always* / *no* — the same safety
gate as Telegram. More in [docs/WHATSAPP.md](docs/WHATSAPP.md).

## Routines

Work the assistant does on its own, on a schedule you write in plain words.
The dashboard service runs them; each run is saved as a report and ends with a
desktop notification.

```bash
agx routine add morning-brief "every day at 8am" \
  "Search the web for today's three biggest AI stories and write them, with links, into brief.md"
agx routine add standup "weekdays at 9:30" -p my-app \
  "Read the project notes and files and list what is done, what is next and what is blocked"
agx routines                     # what runs when, and how the last run went
agx routine run morning-brief    # run one now and watch it
```

Nobody is there to approve, so a routine writes files only in its own folder
(or its project's) and runs code only in the sandbox. More in
[docs/ROUTINES.md](docs/ROUTINES.md).

The web app has the same routines on its **Routines** page: switch one on or
off, run it now, read its reports, or write a new one. The form reads the
schedule as you type and tells you when the first run will be.

<img src="assets/web-routines.png" alt="The Routines page: each routine with an on/off switch, its schedule, the next and last run with a coloured status, and Run now, Reports, edit and delete" width="100%">

## The terminal

<table>
<tr>
<td width="50%"><img src="assets/terminal-chat.png" alt="Full-screen agx: the assistant wrote a prime checker, ran it in the sandbox (a green output card listing the primes up to 30), then answered with the highlighted code; the header keeps the AGX mark at the top left"></td>
<td width="50%"><img src="assets/terminal-image.jpg" alt="agx drawing an isometric neon server room inside the full-screen app with FLUX.2 klein in 1.9 seconds"></td>
</tr>
<tr>
<td align="center"><sub><b>Answers</b> stream in at full width. The assistant runs its code in a sandbox (after you say yes) and shows the output before it answers.</sub></td>
<td align="center"><sub><b>Pictures</b> appear inside the app at full resolution in kitty, and scroll with the conversation; colour blocks anywhere else.</sub></td>
</tr>
</table>

```bash
agx                                   # interactive chat; agx -c carries on the last one
agx "why does my build take so long?" # one answer, streamed
git diff | agx -m code "review this"  # piped input is attached
agx -m opencode/big-pickle "hi"       # any exact model
agx img "isometric tiny server room" --wide --dev -n 2
agx see screenshot.png "what is wrong with this layout?"
agx remix photo.jpg "make it a snowy night"
agx models · agx status · agx gallery · agx api
agx crew · agx task SignFlow "fix the login bug" · agx run SignFlow both
```

`agx` opens **full screen**, like an app: the conversation scrolls inside it
(mouse wheel, <kbd>PgUp</kbd>/<kbd>PgDn</kbd>), the input box stays at the bottom,
and resizing or switching tabs redraws everything cleanly. <kbd>Enter</kbd> sends
(or queues while a reply is coming), <kbd>Alt</kbd>+<kbd>Enter</kbd> adds a line,
<kbd>Esc</kbd> stops a reply, <kbd>/</kbd> opens the command and skill menu
(`/img`, `/see`, `/remix`, `/model`, `/plan`, `/research`, `/history` …), and
dropping a picture into the window attaches it. `agx --inline` keeps the older
prompt that prints into your scrollback. From another machine on your tailnet:
`AGX_URL=https://<host>.ts.net AGX_TOKEN=<token> agx`.
The full guide is in [docs/TERMINAL.md](docs/TERMINAL.md).

## Compare models

Ask several of your free models the **same** prompt at once and read their
answers side by side — handy for picking which model to trust for a kind of
task. Open **Compare models** in the web app, or from the terminal:

```bash
agx compare "write a haiku about recursion"
```

It picks a mix of different models automatically (skipping ones that are
resting), or you can choose up to four by name. Each column streams on its own;
if an auto-picked model hangs, that column falls through to another and tells
you which one answered.

<img src="assets/web-compare.png" alt="Compare models: one prompt answered side by side by three free models, each column streaming with its model name and timing" width="100%">

## The dashboard

<img src="assets/web-chat.png" alt="The AGX dashboard: a chat with a comparison table, headings and copyable Go and bash code blocks" width="100%">

<table>
<tr>
<td width="50%"><img src="assets/web-image.jpg" alt="Image mode: a prompt and the FLUX.2 klein picture of an astronaut on a glowing salt flat, with Save, Vary, Remix, Ask about it and Prompt actions"></td>
<td width="50%"><img src="assets/web-gallery.jpg" alt="The gallery: a masonry grid of drawn images"></td>
</tr>
<tr>
<td align="center"><sub><b>Image mode.</b> Pick the engine and shape, then Vary, Remix or ask a vision model about the result.</sub></td>
<td align="center"><sub><b>Gallery.</b> Everything drawn from the web, the terminal and the API, in one place.</sub></td>
</tr>
<tr>
<td width="50%"><img src="assets/web-api.png" alt="The API and terminal page: base URL, masked key with copy, code tabs for curl, Python, JavaScript, Terminal and opencode"></td>
<td width="50%"><img src="assets/dashboard.png" alt="A project open as a conversation with its agents, beside its progress, tasks and plan"></td>
</tr>
<tr>
<td align="center"><sub><b>API &amp; terminal.</b> Your endpoint, key and copy-paste examples for every client.</sub></td>
<td align="center"><sub><b>The crew.</b> Each project as a conversation with its agents, with tasks, plan and commits beside it.</sub></td>
</tr>
<tr>
<td width="50%"><img src="assets/web-projects.png" alt="A project page: its goal, an ask box, its chats and routines, a notes timeline and its files"></td>
<td width="50%"><img src="assets/web-routine-form.png" alt="The new routine form: name, a schedule read back as Mon, Thu at 19:00 with the first run date, example schedules, what to do and an optional project"></td>
</tr>
<tr>
<td align="center"><sub><b>Projects.</b> A goal, notes, files and chats that carry over; ask inside one and the assistant reads all of it.</sub></td>
<td align="center"><sub><b>Routines</b> in plain words, checked as you type.</sub></td>
</tr>
<tr>
<td width="50%"><img src="assets/web-lightbox.jpg" alt="An image opened large with its prompt, engine, model, size, seed and time, and Download, Vary, Remix, Ask about it, Use prompt and Delete"></td>
<td width="50%" align="center"><img src="assets/web-mobile.jpg" alt="The gallery on a phone, two columns of pictures with short captions" width="62%"></td>
</tr>
<tr>
<td align="center"><sub><b>Every picture</b> keeps its prompt, engine, size and seed, so you can vary or remix it later.</sub></td>
<td align="center"><sub><b>On your phone</b> over Tailscale, the same app fits a narrow screen.</sub></td>
</tr>
</table>

Replies stream with a live "thinking" line and can be stopped with <kbd>Esc</kbd>;
the last exchange can be retried or edited; Markdown renders tables, task lists,
links and code with copy and live HTML preview. Chats are saved on your machine,
shared with the terminal and grouped by day. <kbd>Ctrl</kbd>+<kbd>K</kbd> jumps to any
page, project, routine or chat. It works on a phone too.

## The API

```python
from openai import OpenAI

agx = OpenAI(base_url="http://127.0.0.1:8765/v1",
             api_key=open("/home/you/agent-team/state/token").read().strip())

print(agx.chat.completions.create(model="agx/code",
      messages=[{"role": "user", "content": "Write a Python port scanner"}]).choices[0].message.content)

img = agx.images.generate(model="flux-fast", prompt="a red fox in snow", size="1344x768",
                          response_format="url")
```

| Endpoint | |
|---|---|
| `GET /v1/models` | every model and image engine you can name |
| `POST /v1/chat/completions` | streamed or not; `image_url` parts go to a vision model |
| `POST /v1/images/generations` | `prompt`, `model`, `size` or `aspect`, `n`, `seed`, `response_format` |
| `POST /v1/images/edits` | remix a picture (JSON: `image`, `prompt`) |
| `GET /v1/images` · `GET /v1/health` | the gallery · what is ready right now |

Model names: `agx/auto` (best free model, falls back on its own), a kind of work
(`agx/code`, `agx/reason`, `agx/quick`, `agx/write`, `agx/cyber`), a size
(`agx/small`, `agx/big`, `agx/vision`), or any exact `<provider>/<model>`. The
same token protects the API and the dashboard. Full reference:
[docs/API.md](docs/API.md); runnable clients in Python, Node and curl are in
[examples/](examples/). How the pieces fit together: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Models

| Provider | Key | What it adds |
|---|---|---|
| NVIDIA NIM | free key | Nemotron 3 Ultra / Super (first word in ~1 s), Qwen3 Coder 480B, FLUX images |
| OpenCode Zen | **none** | nine free models (Big Pickle, Nemotron 3 Ultra, MiMo, Step-5 …), four read images |
| OVHcloud | **none** | Llama 3.3 70B, Mistral Small, Qwen, gpt-oss; EU-hosted |
| OpenRouter | free key | dozens of `:free` models, 50 requests a day |
| Hugging Face · GitHub Models · Gemini · Groq · Cerebras · Mistral · Z.ai · ChatAnywhere | free keys | each joins the router when its key is saved |
| Ollama | none, local | private models on your machine; cyber/CTF work stays local first |

**Routing learns.** AGX measures how long each model takes to say its first word
and skips one that took over 20 s while a quicker one is free; the record fades
after four hours, so it is retried. A model that 404s, times out or rate-limits
rests on its own and the next one answers. In practice the default chat starts
answering in about a second.

## Images

| Engine | Needs | Speed | Notes |
|---|---|---|---|
| `flux-fast` — FLUX.2 klein 4B | NVIDIA key | 2–5 s | the default; up to 1344×768 |
| `hf-flux` — FLUX.1 schnell | nothing (a Hugging Face token raises the quota) | ~6 s | the official Space, on the free daily ZeroGPU quota |
| `pollinations` | nothing | ~5 s | the last no-key fallback |
| `flux-dev` — FLUX.1 dev | NVIDIA key | 5–45 s | most detail |

Seven shapes (square, wide, tall, 4:3, 3:4, 3:2, 2:3), optional prompt
enhancement by a fast model, and **remix**: a vision model describes your
picture with the change applied and FLUX redraws it. Every image lands in
`state/images` with its prompt, seed and engine, shared by all three front ends.

---

## The crew

AGX began as an operations console for a team of autonomous coding agents, and
that team is still here: Claude Code and Antigravity (`agy`) plan, build, review
and commit work across your projects on a schedule, and resume on their own after
a usage limit resets.

| Capability | How it works |
|---|---|
| **Plan collaboratively** | A three-round meeting: one agent proposes, the other challenges from the real code, they agree a task list. |
| **Build autonomously** | Each agent claims one task, edits only inside the project, runs tests and commits one change at a time. |
| **Remember per project** | `PROJECT.md`, `PROGRESS.md` and a Neo4j knowledge graph, scoped to the project and carried in its repo. |
| **Understand the codebase** | Graphify builds an AST-level graph so agents navigate instead of grepping blindly. |
| **Fall back to free APIs** | With no Claude/agy quota, a free-tier worker (via opencode and `providers.py`) handles lighter tasks. |
| **Steer from your phone** | `tailnet.sh` publishes the dashboard over HTTPS on your Tailscale network. |
| **Stay in control** | Start, stop, commit, push and question the agents from the dashboard or `agx crew`. One button stops everything. |

<p align="center"><img src="assets/code-graph.png" alt="A Graphify code graph of a project, nodes coloured by community" width="70%"><br>
<sub>The code graph agents navigate by, built per project with Graphify.</sub></p>

```
            agx (terminal)        dashboard (web)        any OpenAI client
                   │                     │                       │
                   └──────────┬──────────┴───────────┬───────────┘
                              ▼                      ▼
                   providers.py · router      images.py · engines
           NVIDIA · OpenCode · OVH · OpenRouter   FLUX · Pollinations · HF
             HF · GitHub · … · Ollama (local)          state/images
                              │
                              ▼
          the crew: meet.sh · run.sh · systemd timers · Neo4j · Graphify
```

```bash
bash add-project.sh /path/to/repo   # register a project (memory + graph auto-built)
bash meet.sh /path/to/repo          # two-agent planning meeting
bash cycle.sh                       # meet where work ran out, then both agents work
bash stop.sh                        # stop every agent
```

## Roadmap

- [x] Full-screen terminal app with mouse selection and pictures
- [x] Assistant with web search, files, sandboxed code, memory and skills
- [x] Projects and scheduled routines
- [x] Coding agent: search, diff edits, run tests, undo
- [x] Plan and auto modes, a live checklist, repo map, checks after edits, `agx exec`
- [x] Telegram, helper agents, skills it writes itself, searching past chats
- [x] Watchers: the assistant acts when files change on your machine
- [x] Projects and routines in the web app
- [ ] Ask a whole folder of notes and PDFs, with cited answers
- [x] Compare models side by side
- [x] A real browser the assistant drives, asking before it acts
- [x] Remote control from the phone: follow a terminal session, approve with a tap
- [x] Real web search with no key (your own SearXNG)
- [x] Connect outside tool servers (MCP)
- [ ] Full-resolution pictures in Ghostty and WezTerm's full-screen mode

Ideas and bug reports are welcome in [issues](../../issues).

## Requirements

- Linux (developed on Arch) with Python 3.10+; `rich`, `prompt_toolkit` and
  `pillow` make the terminal client look its best
- Optional: opencode, Ollama, Tailscale, and free keys for any provider above
- For the browser: Chromium or Chrome and `pip install playwright`; for your
  own search engine: Docker
- For the crew: Claude Code and/or Antigravity (`agy`), Docker for Neo4j, systemd

## Security

The dashboard listens on 127.0.0.1 only. Every write and every `/v1` call needs
the token in `state/token` (mode 600); requests addressed to any other host name
are refused, which stops DNS rebinding; remote access is opt-in over Tailscale
with a sign-in cookie. Keys never go back to the browser. Images fetched for the
API must be on public addresses. OpenCode chat replies run its read-only plan
agent in a fresh empty folder with shell and file access denied. The browser
asks before it clicks or types on a site, never types passwords, and stays off
localhost, your LAN, your tailnet and the dashboard. Remote control goes through
the dashboard with the same token. Claude workers
run with a scoped allowlist; `agy` has no allowlist option, so give it projects
on a branch you can discard. Details and how to report a problem:
[SECURITY.md](SECURITY.md).

## Contributing

`python3 -m unittest discover -s tests -v` runs the offline tests; CI also checks
every module, the web app, the shell scripts and that the changelog covers the
version. Releases are automated: `scripts/release.sh 0.12.0` tests and tags, and
pushing the tag publishes a GitHub release with that version's changelog. See
[CONTRIBUTING.md](CONTRIBUTING.md). AGX is [MIT licensed](LICENSE).

<p align="center"><sub>If AGX saves you a subscription, a ⭐ helps other people find it.</sub></p>
