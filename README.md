<div align="center">

<img src="assets/banner.png" alt="AGX: every free AI model, image generation and a crew of coding agents, in your terminal, your browser and one OpenAI-compatible API" width="100%">

<br>

![AGX Cinematic Introduction](docs/assets/video/agx-intro.gif)

<br>

[![ci](https://img.shields.io/github/actions/workflow/status/nithin2719-commits/AGX/ci.yml?style=flat-square&label=ci&labelColor=1b2233&color=4f8cff)](.github/workflows/ci.yml)
[![license](https://img.shields.io/badge/license-MIT-1b2233?style=flat-square&labelColor=1b2233&color=4f8cff)](LICENSE)
[![python](https://img.shields.io/badge/python-3.10%2B-1b2233?style=flat-square&logo=python&logoColor=white)](#install)
[![api](https://img.shields.io/badge/API-OpenAI--compatible-1b2233?style=flat-square)](docs/API.md)
[![cost](https://img.shields.io/badge/cost-%240%20%C2%B7%20free%20tiers%20only-1b2233?style=flat-square)](#models)

**An AI agent platform across local models and free model tiers: full-screen TUI, Command Center, local live voice, coding agents, a real browser, and phone control — with zero per-token bills.**

[Install](#install) · [Why AGX](#why-agx) · [Terminal](#the-terminal) · [Dashboard](#the-dashboard) · [Command Center](#command-center) · [Voice](#real-time-local-voice) · [Workflows](#workflows--persistent-memory) · [GPU & Offline](#gpu-vram-governance--offline-mode) · [API](#the-api) · [Docs](docs/)

<br>

<img src="assets/terminal.gif" alt="agx opening full screen: the AGX logo at the top left jumps in letter by letter and bobs in a wave, under it a welcome card with commands, ready models and recent chats, and the input box pinned at the bottom" width="760">

</div>

---

AGX unites **local AI inference (Ollama, Faster-Whisper, Kokoro-82M)** with the
free tiers of NVIDIA NIM, OpenCode Zen, OpenRouter, OVHcloud, Hugging Face,
GitHub Models, Groq, Cerebras and more behind one resilient router. You reach it
three ways:

| | |
|---|---|
| **`agx`** in your terminal | Full-screen Rich TUI with coding checklists, diff approvals, inline kitty/Half-block images, `/voice`, `/pc`, `/phone`, `/rc`, and 31 built-in skills as slash commands. |
| **The dashboard & Command Center** at `localhost:8765` | Obsidian frosted-glass UI with live system gauges, Live Voice orb, 12 specialist agents (`#/os`), workflows DAG, persistent SQLite memory, gallery, computer controls and key manager. |
| **`/v1`** | An OpenAI-compatible HTTP API (`/v1/chat/completions`, `/v1/images/*`, `/v1/models`) protected by your local token and latency-aware router. |

Nothing here spends money: providers are used on their free tiers or directly on
your own machine, and offline mode (`AGX_OFFLINE=1` / `agx offline on`) locks all
routing and voice inference strictly to local models.

## Why AGX

- **Zero subscriptions, local-first optionality.** Every model and image runs locally (Ollama, Faster-Whisper CUDA, Kokoro-82M CPU ONNX) or on free tiers — behind one latency-aware router with circuit-breaker fallback.
- **Full-screen Terminal TUI (`agx`) & coding agent.** Searches and maps codebases across 20+ languages, edits files as diffs, syntax-checks writes, runs tests in a `bwrap` sandbox, keeps live checklists, and supports `/undo`, **31 skills**, and `agx exec`.
- **Command Center & 12-agent Supervisor (`#/os`).** Decomposes complex goals into checkpointed DAG plans (`agx plan`, `agx supervise`), coordinates **12 scoped specialist roles** (`ro`, `write`, `exec`) across 5 dedicated workspaces, and recovers interrupted runs (`agx recover`).
- **Real-time local voice with barge-in (`agx voice`, [docs/VOICE.md](docs/VOICE.md)).** Continuous 16 kHz capture → **Faster-Whisper** (`small.en` CUDA) → AGX Agent → **Kokoro-82M INT8** (CPU ONNX, `0 MiB` VRAM), governed by an 11-state session machine with sub-millisecond interruption cancellation and full tool approval parity.
- **Thread-safe GPU / VRAM governance (`providers.py`).** Reserves VRAM headroom, preloads CUDA `libcublas.so.12`, evicts idle Ollama models automatically under contention, and falls back cleanly to CPU `int8`.
- **Workflows DAG & SQLite WAL + FTS5 memory.** Plan natural-language workflows with approval checkpoints (`agx workflow`), search secret-scrubbed cross-session memory, and enable configurable proactive health/repo alerts (`agx proactive`).
- **A real browser & MCP ecosystem.** Chromium driven via Playwright asks before acting per site ([docs/BROWSER.md](docs/BROWSER.md)), while stdio MCP servers (`agx mcp add`) add external tools behind explicit approval gates ([docs/MCP.md](docs/MCP.md)).
- **Start at your desk, control from your phone.** `/rc` hands live terminal sessions to [Telegram](docs/TELEGRAM.md) or [WhatsApp](docs/WHATSAPP.md) QR links with Yes/Always/No approval buttons, `/shot` screenshots, and sandboxed code execution (`/py`, `/c`, `/cpp`, `/rs`, `/go`, `/js`).
- **Real web search & free image engines.** Local Docker SearXNG (`agx search setup`) plus 8+ zero-cost image engines (FLUX.2 klein, Z-Image Turbo, SD 3.5 Large Turbo, FLUX.1 Krea, FLUX.1 dev/Kontext, Qwen-Image 2512, HiDream I1) rendered right in your terminal and gallery.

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
skips the service). Control and update any time via `agx up | down | restart | status`
and `agx upgrade` (`agx upgrade --check` just looks). Then:

```bash
agx                                  # full-screen terminal TUI
agx voice --auto                     # local Faster-Whisper + Kokoro voice loop
agx img "a neon ramen stall in the rain" -a 16:9
open http://localhost:8765           # dashboard & Command Center (#/os)
```

Optional, each adds more: [`opencode`](https://opencode.ai) (nine free models,
no key), a free [NVIDIA key](https://build.nvidia.com) (Nemotron, Qwen Coder,
FLUX), [Ollama](https://ollama.com) (private local models), or local voice models
(`./scripts/setup-voice.sh`). Keys go in through the dashboard's **Models & keys**
panel and are stored in `config.env` (mode 600).

---

## The assistant

On Auto, AGX is not just a chat model: it has **tools** and uses them.

- **Web search and reading pages**, with the sources listed under the answer:
  your own SearXNG (`agx search setup`, no key), Tavily or Brave with a free
  key, or Wikipedia with nothing set up. Untrusted page extractions (GitHub,
  Reddit, ArXiv, YouTube, Forms, Feeds) are automatically wrapped with injection
  fencing.
- **A real browser** for pages that need one: it clicks, types and takes
  screenshots, and asks before it acts on a site ([below](#a-real-browser)).
- **Outside tools over MCP**: connect any MCP server (`agx mcp add`, or paste a
  Claude Desktop `mcpServers` block into `~/.agx/mcp.json`) and its tools are
  the assistant's too, each call shown to you first unless the server marks the
  tool read-only ([docs/MCP.md](docs/MCP.md)).
- **Your files**: it lists and reads the folder you started `agx` in, PDFs too.
- **A code sandbox**: Python, JavaScript, Bash, C, C++, Java, Go and Rust run
  in bubblewrap (`--unshare-net`, no home folder access) only after you approve.
- **Computer controls (`/pc`, Computer page)**: live gauges (Battery, CPU, Memory,
  Disk, Wi-Fi, Heat), Sound cover & volume/brightness sliders, Lock, Sleep,
  Screenshot-to-chat, and Free-Up-Space cache cleaning — gated against unintended
  suffixed invocations (`launch`, `press_key`, `type_text`, `clipboard_set`).
- **Artifacts**: every code block it writes is saved; `/run 1` compiles and
  runs it, `/show 1` prints it, `/write 1 main.c` puts it in your folder.
- **Memory**: persistent SQLite `WAL` + `FTS5` memory (`agx memory`) remembers
  preferences and project notes across terminal, web, and voice sessions.
- **31 skills**, each also a command: `/plan`, `/research`, `/debug`, `/mcq`,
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
<td align="center"><sub><b>Answers &amp; sandboxed runs</b> stream at full width, showing exit code and timing before answering.</sub></td>
<td align="center"><sub><b>Inline images</b> appear inside the TUI at full resolution in kitty (colour half-blocks elsewhere).</sub></td>
</tr>
</table>

```bash
agx                                   # interactive full-screen TUI; agx -c continues last chat
agx "why does my build take so long?" # one answer, streamed
git diff | agx -m code "review this"  # piped input is attached
agx voice --auto                      # live Faster-Whisper + Kokoro voice session
agx voice health | models | warmup | unload
agx plan "audit tests and docs"       # build adaptive Supervisor DAG plan
agx supervise "fix lint failures"     # execute multi-agent crew · inspect / approve / recover
agx workflow plan "build & test"      # reusable workflows DAG · run / schedule / history
agx offline on | off · agx usage · agx audit
agx img "isometric tiny server room" --wide --dev -n 2
agx see screenshot.png "what is wrong with this layout?"
agx remix photo.jpg "make it a snowy night"
agx models · agx status · agx gallery · agx api
agx up | down | restart | upgrade
```

`agx` opens **full screen**, like a native TUI application: the conversation
scrolls smoothly inside it (mouse wheel, <kbd>PgUp</kbd>/<kbd>PgDn</kbd>), the
bordered input box and shimmer spinner stay pinned at the bottom, queued
messages wait safely while replies stream, and drag-to-copy strips gutters.
<kbd>Shift</kbd>+<kbd>Tab</kbd> cycles **ask** / **auto** / **plan** modes,
<kbd>Enter</kbd> sends, <kbd>Alt</kbd>+<kbd>Enter</kbd> adds a newline,
<kbd>Esc</kbd> cancels mid-stream, and <kbd>/</kbd> opens the live slash menu
(`/img`, `/see`, `/remix`, `/voice`, `/pc`, `/phone`, `/rc`, `/map`, `/todo`,
`/project`, `/model`, `/plan`, `/research`, `/history`, …). `agx --inline` keeps
the scrollback prompt, and dropping a picture attaches it directly. From another
machine on your tailnet: `AGX_URL=https://<host>.ts.net AGX_TOKEN=<token> agx`.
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
| `flux2-dev` — FLUX.2 dev (32B) | nothing | ~30 s | top auto detail on Black Forest Labs' Space |
| `qwen-image` — Qwen-Image 2512 (20B) | nothing | ~45 s | best with signs & text inside images |
| `z-image` — Z-Image Turbo | nothing | ~10 s | crisp fast auto leader (Tongyi Space) |
| `flux-fast` — FLUX.2 klein 4B | NVIDIA key | 2–5 s | fastest NVIDIA tier; up to 1344×768 |
| `hf-flux` — FLUX.1 schnell | nothing (HF token raises quota) | ~6 s | official Hugging Face Space |
| `sd-turbo` · `krea` · `sd35` · `hidream` | nothing | 7–50 s | SD 3.5 Large Turbo/Large, FLUX.1 Krea, HiDream I1 |
| `flux-dev` — FLUX.1 dev | NVIDIA key | 5–45 s | high-detail NVIDIA endpoint |
| `pollinations` | nothing | ~5 s | zero-key fallback |

Seven shapes (`1:1`, `16:9`, `9:16`, `4:3`, `3:4`, `3:2`, `2:3`), optional prompt
enhancement by a fast model, and **remix** (`FLUX.1 Kontext dev`, editing the
actual image cleanly before falling back to vision redraw). Every image lands
in `state/images` with its prompt, seed and engine, shared across TUI, web and API.

---

## Command Center

Open `http://localhost:8765/#/os` or control everything directly from CLI (`agx`):

- **Central AI Supervisor (`agx plan`, `agx supervise`)**: analyzes complex
  goals into adaptive DAG steps with checkpoint recovery (`agx inspect`,
  `agx approve`, `agx cancel`, `agx recover`), thread-safe timeline/artifact sharing,
  and live SSE event streaming.
- **12 Specialist Agents (`agx agents`, `agx agents create`)**: built-in scoped
  roles (`research`, `coding`, `debugging`, `code_review`, `linux_admin`,
  `cyber_learning`, `ctf_analysis`, `forensics`, `osint`, `documentation`,
  `data_analysis`, `project_management`) enforcing strict `ro` / `write` / `exec`
  boundaries across 5 dedicated workspaces (`agx workspace dev | research | cyber | personal | system`).
- **Home System Deck & Computer Control**: frosted obsidian deck (`#/` with
  optional HyDE/awww desktop wallpaper tinting), battery/CPU/memory/disk/Wi-Fi/heat
  rings, <kbd>Ctrl</kbd>+<kbd>K</kbd> command palette, cache cleaner (`agx space` /
  **Free up space**), and phone pairing (`agx whatsapp`, `agx telegram`).

## Real-Time Local Voice

Full guide and measured latency benchmarks: **[docs/VOICE.md](docs/VOICE.md)**.

```text
Mic (16 kHz WAV + DC-corrected VAD)
  ├── Partial STT stream (~850 ms chunks)
  └── POST /api/voice/stream (NDJSON)
        ├── VoiceSessionManager (11-state persisted lifecycle + recovery)
        ├── Faster-Whisper (small.en CUDA int8_float16 · CPU int8 fallback)
        ├── AGX Agent / Supervisor (unified Ask tool approval parity)
        └── Kokoro-82M INT8 (CPU ONNX Runtime · 0 MiB VRAM · Active Barge-In)
```

- **External Weight Storage (`~/.local/share/agx/models/`)**: all local speech
  weights stay cleanly outside Git (`./scripts/setup-voice.sh`,
  `.venv/bin/python scripts/install_voice_models.py --check | --offline | --uninstall`).
- **Continuous Turn & Instant Barge-In**: Web Live Voice (`#livevoice`) and CLI
  (`agx voice --auto`) support live partial user transcripts, sentence-chunked
  streaming replies, device/voice/speech-rate controls, echo-safe interruption,
  and restart/reload session recovery (`IDLE` through `CLOSED`).
- **CLI Ops**: `agx voice status | health | models | warmup | unload | config [k=v ...] | say <text>`.

## Workflows & Persistent Memory

- **Checkpointed Workflows DAG (`workflows.py`, `agx workflow`)**: convert natural
  language into inspectable multi-step graphs (`agx workflow plan`), run built-in
  templates (`dev_feature_test`, `research_digest_report`, `ctf_forensics_triage`,
  `system_health_audit`), gate execution with `requires_approval` checkpoints
  (`agx workflow approve`), enforce required-node failure propagation, and schedule
  recurring runs (`agx workflow schedule`).
- **SQLite WAL + FTS5 Memory (`memory_os.py`, `knowledge.py`)**: scoped
  project and cross-session memory with automatic secret scrubbing, `WAL` mode,
  `busy_timeout=10000`, integrity checks, and online backup/restore — plus
  hybrid document search (`knowledge_search`) and configurable proactive alerts (`agx proactive`).

## GPU VRAM Governance & Offline Mode

- **Central VRAM Governor (`providers.py`)**: tracks local speech and LLM VRAM
  allocations thread-safely, enforces reserve headroom (`gpu_reserve_mb` default
  `768 MiB` and `AGX_GPU_MAX_MB` cap), preloads PyPI CUDA `libcublas.so.12`,
  evicts idle Ollama models automatically under contention, and cleanly falls
  back to CPU `int8` instead of crashing with OOM errors.
- **Strict Offline-First Mode (`agx offline on|off`, `AGX_OFFLINE=1`)**:
  enforces local-only inference across LLM routing, Faster-Whisper STT, Kokoro
  TTS, agent tool execution, and offline-guarded voice installers (`agx usage`).

---

## The crew

AGX began as an operations console for autonomous coding agents, and that crew
is still here: Claude Code and Antigravity (`agy`) plan, build, review and commit
work across your projects on a schedule, and resume on their own after a usage
limit resets.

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

```text
   agx (Rich TUI + Voice)       dashboard (:8765 & #/os)       /v1 (OpenAI API)
            │                              │                          │
            └───────────────┬──────────────┴──────────────┬───────────┘
                            ▼                             ▼
             providers.py · router · VRAM guard     images.py · voice.py
               Ollama · Faster-Whisper · Kokoro      FLUX · SD 3.5 · Z-Image
             NVIDIA · OpenCode · Groq · OpenRouter   11-state VoiceSessionMgr
                            │                             │
                            ▼                             ▼
      supervisor DAG · 12 agents · workflows · SQLite WAL FTS5 · bwrap sandbox
```

```bash
bash add-project.sh /path/to/repo   # register a project (memory + graph auto-built)
bash meet.sh /path/to/repo          # two-agent planning meeting
bash cycle.sh                       # meet where work ran out, then both agents work
bash stop.sh                        # stop every agent
```

## Roadmap

- [x] Full-screen terminal TUI with mouse selection, checklists, and inline pictures
- [x] Assistant with web search, files, bubblewrap sandbox, memory and 31 skills
- [x] Projects, scheduled routines, watchers, Telegram & WhatsApp control
- [x] Coding agent: repo map, diff edits, syntax checks, tests, `/undo`, `agx exec`
- [x] Document/knowledge chunking & cited FTS5 retrieval (`knowledge.py`)
- [x] Compare free models side by side (`agx compare`)
- [x] Real Playwright Chromium browser with per-site ask confirmation
- [x] Remote control from phone (`agx rc`) & MCP external tool servers (`agx mcp`)
- [x] Command Center (`#/os`), Central AI Supervisor DAG & 12 scoped specialist agents
- [x] Real-time local Faster-Whisper CUDA + Kokoro-82M CPU voice with barge-in
- [x] Thread-safe GPU/VRAM governance, offline-first lock, SQLite WAL memory & workflows DAG
- [ ] Full-resolution pictures in Ghostty and WezTerm's full-screen mode

Ideas and bug reports are welcome in [issues](../../issues).

## Requirements

- Linux (Arch Linux / Hyprland primary target) with Python 3.10+; `rich`,
  `prompt_toolkit` and `pillow` for the TUI
- Optional local AI & voice: [Ollama](https://ollama.com), `.venv` with
  `faster-whisper`, `kokoro-onnx` (via `./scripts/setup-voice.sh`), CUDA 12/13 GPU
  or CPU fallback
- Optional cloud & tools: opencode, Tailscale, Chromium/Playwright (browser),
  Docker (SearXNG & Neo4j), Claude Code / Antigravity (`agy`)

## Security

The dashboard binds to `127.0.0.1` only. Every mutating and `/v1` call requires
the token in `state/token` (`mode 600`) with Host header validation to prevent
DNS rebinding; remote access is opt-in over Tailscale with a sign-in cookie. API
keys stay server-side and are scrubbed across logs, errors, and Ask cards.
Voice and Command Center execution preserve strict approval parity with text:
dangerous commands are blocked, mutating `run_command` shell invocations never
cache under `"Always allow"`, argument-suffixed desktop actions (`launch`,
`press_key`, `type_text`, `clipboard_set`, `sleep`/`reboot`/`poweroff`) require
explicit confirmation, untrusted URL content is wrapped against prompt
injection, code runs inside `bwrap --unshare-net`, and security events append to
the audit log (`agx audit`). See [SECURITY.md](SECURITY.md).

## Contributing

`.venv/bin/python -m unittest discover -s tests -v` runs the test suite; CI checks
modules, the web app, shell scripts, and changelog sync. Releases are automated
via `scripts/release.sh 3.1.1`. See [CONTRIBUTING.md](CONTRIBUTING.md). AGX is
[MIT licensed](LICENSE).

<p align="center"><sub>If AGX saves you a subscription, a ⭐ helps other people find it.</sub></p>
