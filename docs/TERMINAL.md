# AGX terminal client user guide

The `agx` program is a command-line client for AGX. It provides a full-screen chat interface with local and free-tier cloud models, terminal image generation and editing, vision-based image inspection, agent crew status and task dispatch, and dashboard service control.

<img src="assets/shots/tui-commands.webp" alt="The input box with the command list open: each command with a short explanation" width="100%">


## Installation and setup

### Running install.sh

The repository includes an installation script at `install.sh`. Run it from the repository root:

```bash
bash install.sh
```

The script performs the following setup steps:

1. Verifies that `python3` is installed and is version 3.10 or newer.
2. Looks for the terminal's packages (`rich`, `prompt_toolkit`, `pillow`). Where the system's Python lacks one, it makes `.venv` in the AGX folder and installs them there, so nothing is changed system-wide.
3. Makes `agx` and `agx.py` executable, creates `~/.local/bin` if needed, and creates a symbolic link from `agx` to `~/.local/bin/agx`.
4. Checks if `~/.local/bin` is in your `PATH` environment variable.
5. If `systemd` is running for your user, installs a user unit file at `~/.config/systemd/user/agent-dashboard.service` configured to run `dashboard.py`. It reloads the systemd user daemon and enables and starts the service.
6. Checks whether the `opencode` binary is present in `PATH` or at `~/.opencode/bin/opencode`.
7. Checks `config.env` for a provider key and says how to add one (`agx key nvidia`).

### The agx launcher

`agx` is a small Bash script. It answers `up`, `down` and `restart` itself, and starts `agx.py` for everything else, with the Python in `.venv` when there is one and the system's Python when there is not. All arguments are passed on.


## Global options and syntax

The general command syntax is:

```bash
agx [options] [subcommand] [arguments...]
```

### Options

| Flag | Description |
|---|---|
| `-m <model>`, `--model <model>` | Selects the model to use. Defaults to the `AGX_MODEL` environment variable, or `auto` if unset. |
| `-c`, `--continue` | Resumes the most recent saved chat session from disk. |
| `--remote <url>` | Connects to a remote AGX instance at the specified HTTP or HTTPS URL. |
| `--token <token>` | Specifies the authentication token for remote use. If omitted, reads `AGX_TOKEN` or `state/token`. |
| `--inline` | Uses the older inline prompt that prints into your shell scrollback instead of the full-screen interface. |
| `-h`, `--help` | Displays usage summary text and exits. Also triggered by the `help` or `--help` subcommands. |

### Model selection values

The `-m` or `--model` option accepts three formats:

1. Automatic selection:
   - `auto`: Uses the default model tier for the query (`big` for text queries, `vision` for requests with image attachments), falling back across available providers.

2. Work profiles and size tiers:
   - `code`: Prioritizes models tuned for coding, refactoring, and software tasks.
   - `reason`: Prioritizes reasoning and math models.
   - `cyber`: Prioritizes security and reverse engineering tasks, preferring local Ollama models first so target details stay local.
   - `quick`: Uses lightweight models from the `small` tier for fast responses.
   - `write`: Prioritizes models tuned for writing, summaries, and explanations.
   - `small`: Resolves to the fastest configured lightweight model.
   - `big`: Resolves to the strongest configured reasoning model.
   - `vision`: Resolves to a model capable of image comprehension.

3. Exact provider and model IDs:
   - An explicit `<provider>/<model>` identifier, such as `opencode/big-pickle`, `nvidia/nvidia/nemotron-3-ultra-550b-a55b`, or `github/openai/gpt-4.1`.


## Non-interactive usage and piping

When passed a question argument without a subcommand name, `agx` runs in one-shot mode: it submits the question, streams the reply to stdout, and exits.

```bash
agx "Explain the difference between TCP and UDP."
```

When standard input or standard output is not a terminal (for example, in a pipeline or a script), `agx` answers once and exits without entering the full-screen interface.

### One coding task from a script: `agx exec`

`agx exec` gives the assistant one task in the current folder and asks no
questions, for scripts, git hooks and CI. On its own it may read, search and
answer but changes nothing; `--auto` lets it create and edit files; `--yes` also
lets it run commands (tests, builds, git). `--plan` makes it plan without
changing anything, and `--json` prints `{"text", "model", "tools", "todo",
"error"}` instead of streaming. The task can come on stdin, and `@path` works in
it. It exits with 1 when no model could answer.

```bash
agx exec --yes "the tests fail: fix the code, not the tests, and run them until they pass"
agx exec --plan "how would you add OAuth login to this app?"
git diff | agx exec --json "review this diff for bugs" | jq -r .text
```

### Piping standard input

When `agx` detects that standard input is not a terminal, it reads stdin and appends it to the prompt inside a fenced code block:

```bash
git diff | agx "Review these changes for potential bugs"
```

If no question string is supplied on the command line, the piped input itself becomes the prompt:

```bash
cat error.log | agx
```

### One-shot image questions

To ask a question about an image non-interactively, use the `see` subcommand:

```bash
agx see screenshot.png "What does this error message mean?"
```


## Full-screen chat mode

Running `agx` with no arguments opens a full-screen application. The entire terminal window belongs to agx until you quit; your shell scrollback is left untouched.

```bash
agx
# or
agx chat
# or resume the previous session
agx -c
```

### Home screen

When agx starts, it shows the home screen:

<img src="assets/shots/tui-home.webp" alt="The terminal home: commands to start with on the left, your chats by day on the right, the input box below" width="100%">


- **Start here**: the commands most people begin with.
- **Ready**: the model providers and picture engines that can answer now.
- **Your chats**: from the terminal, the web app and your phone, by day. `/load 2` opens the second one.

### Layout sketch

```
 HOME SCREEN                         DURING A CHAT
+----------------------------------+ +------------------------------------+
| [AGX logo]                       | | x AGX   chat title   model  12:34 |
|                                  | |------------------------------------|
| Welcome to AGX                   | |                                    |
|                                  | | User: ...                          |
| +------------------------------+| | Assistant: ...                     |
| | Start here | Ready | Recent  || |   > tool step                      |
| |            |       |         || |   +-- output card --+               |
| +------------------------------+| |                                    |
|                                  | |          (scrollable area)         |
|                                  | |                                    |
|                                  | |-- 14 lines below ------------------|
|                                  | |                                    |
|  spinner / status line           | |  spinner / status line             |
| [input box                     ] | | [input box                       ] |
+----------------------------------+ +------------------------------------+
```

### Scrolling

The conversation fills the space between the top of the screen and the input box. It scrolls inside the app:

- Mouse wheel scrolls up and down.
- PgUp / PgDn pages through the conversation.
- Ctrl+Home jumps to the top.
- Ctrl+End returns to following new text.
- When you have scrolled up, a line shows how many lines are below the current view.

### Header

Once the large logo scrolls out of view, a one-line header appears at the top. It shows a small "x AGX" at the top left, the chat title, the active model, and the current time. The X in the header morphs while a reply is being generated.

### Status line

Above the input box, a status line appears while agx is working. It shows:

- A spinner (a morphing X and a verb with light running through it), the model name, and the elapsed seconds.
- The number of messages currently queued.

### Input box

The input box is pinned at the bottom of the screen.

### Streaming replies

While a reply is being generated, you can continue typing. Pressing Enter queues the message; it is sent automatically when the current reply finishes. Pressing Esc (or Ctrl+C) stops the reply in progress. Anything that was queued goes back into the input box so nothing is lost.

### Code execution approval

When the assistant wants to run code, the code appears inside the reply and the bottom line prompts for approval:

| Key | Action |
|---|---|
| `y` | Runs the code once. |
| `n` | Refuses to run the code. |
| `a` | Runs code without asking for the rest of the chat session. |

Code still runs in the sandbox (no network access, no home folder, 20-second timeout).

### Markdown rendering

Replies stream in as Markdown at the full width of the terminal window. Rendered elements include:

- Headings, lists, and tables.
- Code blocks with syntax colours behind a thin rule.
- Tool steps (searches, pages read, code runs) displayed as lines prefixed with a vertical bracket character.
- Program output displayed as a green or red card.

### Image display

Images from `/img`, `/see`, and attached pictures appear inside the app:

- **kitty**: images are drawn at full resolution through kitty's Unicode placeholders (using its `kitten` helper), inline with the text so they scroll with it.
- **Other terminals** (including Ghostty and WezTerm in full-screen mode): images are drawn with coloured half blocks. In `--inline` mode, Ghostty and WezTerm also get full-resolution pictures through the kitty graphics protocol.

### Window resizing

Resizing the terminal window, switching tabs, or switching splits causes a full redraw. Nothing is left behind from the previous layout.


## Key bindings

| Key | Action |
|---|---|
| Enter | Sends the current message. If the completion menu is open, applies the highlighted completion. |
| Alt+Enter | Inserts a newline (multiline editing). |
| Ctrl+J | Inserts a newline. |
| `/` | Opens the slash-command and skill menu when typed at the start of a line. Tab or Enter completes the selection. |
| Up / Down | Walks backward and forward through prompt history. |
| Tab | Triggers or cycles through completion items. |
| Ctrl+C | Clears the input box. Pressing Ctrl+C twice on an empty box quits. While a reply is streaming, stops the reply. |
| Ctrl+D | Quits when the input box is empty. |
| Esc | Stops a reply in progress. |
| Shift+Tab | Switches how much the assistant may do alone: **ask** (asks before each edit and command), **auto** (makes edits without asking and shows each diff; still asks before commands), **plan** (reads and plans, changes nothing). The mode shows on the input box. |
| `@` | Completes a file path; `@path` in a message pulls that file into it (up to six files, 40 000 characters each, only inside the working folder). |
| Mouse wheel | Scrolls the conversation. |
| PgUp / PgDn | Pages through the conversation. |
| Ctrl+Home | Jumps to the top of the conversation. |
| Ctrl+End | Returns to following new text at the bottom. |
| Drag | Selects text in the conversation and copies it to the clipboard when you let go. |
| Double-click / triple-click | Selects and copies a word / a whole line. |
| Click | Clears the selection (so does Esc). |
| Shift+drag (kitty) | kitty's own selection, which ignores the app. |

`/copy` copies the last assistant answer to the clipboard.

### Selecting and copying

agx uses the mouse for the wheel, so the terminal cannot select text by itself; agx
does it instead. Drag across the conversation to select (dragging past the top or
bottom scrolls), and the text is copied when you let go, with a "✓ copied" note
above the input box. Double-click selects a word, triple-click a line. Copied text
leaves out the reply's ● and indent and the rule beside code, so code pastes as it
is. The clipboard is written with wl-copy (Wayland), xclip (X11) or pbcopy (macOS),
or through the terminal (OSC 52) when none of them is installed.


## Colour and animation

- True colour (24-bit) is used where the terminal supports it. This is detected via `COLORTERM=truecolor` or by terminal identity (kitty, Ghostty, WezTerm, Alacritty, foot).
- `AGX_NO_ANIM=1` disables all animations (the logo sequence, spinners, morphing glyphs).


## Inline mode

The older inline prompt, which prints into your shell scrollback instead of taking over the screen, is still available:

```bash
agx --inline
# or
AGX_INLINE=1 agx
```

When standard input or standard output is not a terminal, agx behaves as one-shot mode regardless of this setting.


## Subcommands

### chat

```bash
agx chat [-m <model>] [-c]
```

Opens the full-screen chat interface. If invoked with no arguments and standard input is a terminal, `agx` defaults to `chat`.

- `-c` or `--continue`: Loads the most recent chat session from `state/cli-chats`.
- `-m <model>`: Overrides the model for the session.

### compare

```bash
agx compare "<prompt>"
```

Runs the same prompt on a mix of several free models at once and prints their
answers one after another, each under its model with its timing. It picks
different responsive models automatically; a column that fails shows a short
reason. The web app's **Compare models** page does the same with live
side-by-side columns and lets you choose the models by name.

### img

```bash
agx img "<prompt>" [options]
```

Generates one or more images from a text prompt. Aliases for `img` are `image`, `draw`, and `imagine`.

#### Aspect ratio options

| Option | Aspect ratio | Dimensions |
|---|---|---|
| `--square` | 1:1 | 1024x1024 |
| `--wide` | 16:9 | 1344x768 |
| `--tall` | 9:16 | 768x1344 |
| `--photo` | 4:3 | 1152x896 |
| `--portrait` | 2:3 | 832x1216 |
| `--landscape` | 3:2 | 1216x832 |
| `--<w>:<h>`, `-<w>:<h>` | Custom ratio (e.g., `--16:9`, `-16:9`) | Mapped to closest dimensions |
| `-a <ratio>`, `--aspect <ratio>` | Explicit ratio name or ratio fraction (e.g., `-a 16:9`, `-a wide`) |

#### Engine options

| Option | Engine | Description |
|---|---|---|
| `--fast` | `flux-fast` | FLUX.2 klein on NVIDIA NIM (2 to 5 seconds, requires `NVIDIA_API_KEY`). |
| `--dev`, `--hq` | `flux2-dev` | FLUX.2 dev, a 32B model on its maker's free Hugging Face Space (the most detail, about 40 seconds, no key). |
| `--turbo` | `sd-turbo` | Stable Diffusion 3.5 Large Turbo (about 7 seconds, no key). |
| `--krea`, `--real` | `krea` | FLUX.1 Krea (photographic look, about 25 seconds, no key). |
| `--sd` | `sd35` | Stable Diffusion 3.5 Large (good with text, about 25 seconds, no key). |
| `--hidream`, `--detail` | `hidream` | HiDream I1 (very detailed, about 50 seconds, no key). |
| `--free`, `--poll` | `pollinations` | Pollinations engine (no API key required). |
| `--hf` | `hf-flux` | FLUX.1 schnell on the official Hugging Face Space (no key; `HF_TOKEN` raises the daily quota). |
| `-e <engine>`, `--engine <engine>` | Any of them | By name, also `z-image` and `qwen-image` (best with words in the picture). |

Without an engine flag, `auto` tries them in this order: `flux2-dev`, `qwen-image`, `z-image`, `flux-fast`, `hf-flux`, `sd-turbo`, `krea`, `sd35`, `hidream`, `pollinations`. One that is slow does not hold things up: the next starts beside it, and the first picture counts.

#### Image count, seeds, enhancement, and output flags

- `-n <count>`, `--n <count>`: Number of images to generate (clamped between 1 and 4). When generating multiple images with a seed, each subsequent image increments the seed by 1.
- `--seed <number>`, `--seed=<number>`: Sets the numeric generation seed.
- `--enhance`, `--better`, `-E`: Requests prompt enhancement via an LLM prior to generation. If the prompt was modified, the enhanced prompt is printed below the image.
- `-o <path>`, `--out <path>`: Copies generated images to the target file path. If multiple images are generated (`-n > 1`), `-1`, `-2`, etc. are inserted before the file extension.

When run inside the full-screen interface or a terminal, `agx img` displays the generated images inline and prints generation metadata (engine, dimensions, elapsed time, and seed). When stdout is not a terminal, it suppresses graphics and prints the path to each image file.

```bash
agx img "a lighthouse on a stormy cliff" --wide --dev -n 2 --enhance -o lighthouse.png
```

### remix

```bash
agx remix <picture> "<what to change>"
```

Redraws an existing picture with modifications. An alias for `remix` is `edit`.

Because free endpoints do not offer direct image-to-image pixel transformations, AGX sends the source image to a vision model with instructions to describe the scene incorporating the requested modification, then generates a new image from that description.

```bash
agx remix photo.jpg "change the sky to sunset and add snow"
```

### see

```bash
agx see <picture> ["<question>"]
```

Inspects an image with a vision model in one-shot mode. If the question argument is omitted, it defaults to `"Describe this picture in detail."`.

```bash
agx see diagram.png "Explain the architecture in this diagram"
```

### models

```bash
agx models [filter]
```

Lists models available to the client. An optional `filter` argument performs a case-insensitive substring match on model identifiers.

Output includes:
- Built-in AGX model aliases (`agx/auto`, work profiles, and size tiers).
- Provider-specific models grouped by provider, along with the tiers they belong to.
- Image generation engines, indicating whether each engine is ready or missing credentials.

```bash
agx models nemotron
```

### status

```bash
agx status
```

Reports system readiness:
- Target backend location (`this machine` or remote URL).
- Provider status: lists ready providers and providers lacking API keys.
- Active tier mappings: shows which provider and model resolve for `small`, `big`, and `vision`.
- Image engines: lists each engine in green if ready, or dimmed if unconfigured.
- Dashboard status: checks if the dashboard web server responds at `http://127.0.0.1:<port>/login`.
- OpenCode status: checks if the `opencode` executable is installed.

### gallery

```bash
agx gallery [-n <count>]
```

Displays recently generated images directly in the terminal (thumbnail width defaults to 36 columns). The `-n` flag controls how many items to display (default is 8).

Each entry shows the prompt text, creation timestamp, generation metadata, and file path.

```bash
agx gallery -n 4
```

### crew

```bash
agx crew
```

Queries the AGX dashboard at `/api` and prints a summary table of projects and autonomous agents:

- `project`: Project name.
- `status`: Project status (`working`, `stalled`, `paused`).
- `waiting`: Count of pending backlog tasks.
- `done`: Count of completed tasks.
- `claude`: State of the Claude Code worker (`working` or idle state).
- `agy`: State of the Antigravity (`agy`) worker (`working` or idle state).
- `next`: Text of the next task in the project queue.

### task

```bash
agx task <project> "<what to do>"
```

Adds a task to a project backlog by posting an `add_task` request to the dashboard `/action` endpoint.

```bash
agx task my-project "Write unit tests for the auth router"
```

### run

```bash
agx run <project> [claude|agy|both]
```

Triggers autonomous agent execution on a project via the dashboard `/action` endpoint.

- `claude`: Starts only the Claude Code worker (`action: run_claude`).
- `agy`: Starts only the Antigravity worker (`action: run_agy`).
- `both`: Starts both workers (default if omitted; `action: run_both`).

```bash
agx run my-project claude
```

### code

```bash
agx code [dir]
```

Launches the `opencode` coding agent CLI configured with AGX's environment:

- Resolves the `opencode` binary using `providers.opencode_bin()`.
- Generates configuration via `providers.opencode_config()`.
- Picks the best available model via `providers.opencode_pick()`.
- Replaces the current process (`os.execvpe`) with `opencode -m <model> [dir]`, setting the `OPENCODE_CONFIG` environment variable.

```bash
agx code ./backend
```

### pc

How this computer is doing, and its controls. The same as `/pc` in the chat and the Computer page of the web app.

```bash
agx pc                    # load, memory, disk, temperature, battery, what is planned
agx pc lock
agx pc vol 40             # also: bright 60, mute, unmute, play, next, prev, shot
agx pc sleep 30m          # lock, sleep, reboot and shutdown take a time: 30m, 2h
agx pc shutdown now       # turning it off needs a time or the word "now"
agx pc cancel             # takes back what was planned
```

### api

```bash
agx api [--show-token]
```

Displays API connection details for external OpenAI-compatible clients:

- Base URL: `http://127.0.0.1:<port>/v1` (or the Tailscale remote URL from `state/tailnet-host` if present).
- API token: Masked by default (`tok...ken`); pass `--show-token` to print the full token.
- Supported model aliases and image engine names.
- Copy-pasteable integration examples using `curl` and the Python `openai` SDK.

### web, up, and down

```bash
agx web
agx up
agx down
agx restart
```

- `agx web`: Opens the dashboard URL in the default browser using `xdg-open`.
- `agx up` (or `agx start`): Starts all of AGX - every enabled `agent-*` systemd user unit: the dashboard (which also runs Telegram, WhatsApp, routines and watchers) and the agent timers - waits for the dashboard to answer and prints what is running, with addresses and the next agent run.
- `agx down` (or `agx stop`): Stops all of them, timers first so nothing new starts, and any agent that is mid-run.
- `agx restart`: Restarts the services (to pick up new code or keys) and leaves the timers on.

The launcher answers these three itself, without starting Python, so they return in a fraction of a second.


## Slash commands and aliases

All slash commands can be typed directly into the input box. Typing `/` at the start of a line opens a menu of commands and skills; Tab or Enter completes the selection.

| Command | Aliases | Description |
|---|---|---|
| `/img <prompt>` | `/imagine`, `/draw`, `/image` | Generates an image. Accepts aspect, engine, count, seed, and enhancement flags. |
| `/remix [file\|last] <prompt>` | `/edit` | Redraws an image with specified changes. Uses `last` to reference the last drawn image, a specified file path, or the current attachment. |
| `/see <file> [prompt]` | *(none)* | Inspects an image. If no prompt is provided, attaches the image for the next message. |
| `/attach <file>` | *(none)* | Attaches an image file to the next user message and displays a terminal preview. |
| `/drop` | *(none)* | Clears any currently attached image. |
| `/model [name]` | `/m` | Displays the current model, or switches to a new model (e.g., `/model code`, `/model opencode/big-pickle`). |
| `/models [filter]` | *(none)* | Lists available models and image engines with an optional search filter. |
| `/system [prompt]` | *(none)* | Sets system instructions for the active chat session. Omitting the prompt clears instructions. |
| `/new` | `/clear` | Clears conversation state, starting a new session (in the open project, if any). |
| `/project [name]` | *(none)* | Opens or starts a project (`name: goal` sets its goal), shows the open one, `close` leaves it. |
| `/projects` | *(none)* | Lists projects with their goals. |
| `/routines` | *(none)* | Lists routines: schedule, next run, last result. |
| `/routine add name \| when \| what` | *(none)* | Adds a routine; `/routine run`, `log`, `on`, `off`, `delete name` manage it ([ROUTINES.md](ROUTINES.md)). |
| `/mode [ask\|auto\|plan]` | *(none)* | Shows or sets the mode; with no name it moves to the next one, like Shift+Tab. |
| `/colour [name]` | `/color`, `/theme` | Changes the terminal's colour and keeps it: `blue`, `cyan`, `teal`, `green`, `lime`, `yellow`, `orange`, `red`, `pink`, `purple`, `white`, any `#hex`, or `wall` for your wallpaper's. With no name it shows them. |
| `/todo [clear]` | *(none)* | Shows the assistant's checklist for this chat, or clears it. |
| `/rewind [number]` | *(none)* | Lists your last messages; with a number, goes back to before that one: the chat, and the files the assistant changed since (it asks first). `/undo` reverses it. What commands changed stays changed. |
| `/init [more]` | *(none)* | Looks at the project in the working folder and writes `AGENTS.md`, which the assistant follows from then on. |
| `/compact` | *(none)* | Sums up the chat's older messages for the assistant; you still see them. Long chats do it by themselves. |
| `/context` | *(none)* | Shows how much goes to the model with your next message. |
| `/jobs [stop number]` | *(none)* | Lists the commands that run in the background, such as a dev server, or stops one. They end with AGX. |
| `/map [part of a path]` | *(none)* | Shows the map of the code in the working folder: each source file with its classes and functions. |
| `/goal [text]` | *(none)* | Sets or shows the open project's goal. |
| `/note [text]` | *(none)* | Adds a note to the open project, or lists its notes. |
| `/retry` | *(none)* | Retries the previous user prompt, discarding the previous assistant response. |
| `/copy [img]` | *(none)* | Copies the last assistant text reply to the system clipboard (`wl-copy`, `xclip`, or `pbcopy`). `/copy img` copies the file path of the last generated image. |
| `/save [file.md]` | *(none)* | Exports the current chat history to a Markdown file. Defaults to `agx-chat-<id>.md` if no filename is specified. |
| `/history` | *(none)* | Lists recent chat sessions stored in `state/cli-chats`. |
| `/load <number>` | *(none)* | Reopens a past chat session by its index from `/history`. Displays recent turns. |
| `/gallery [n]` | *(none)* | Displays recent generated images (defaults to 6 images). |
| `/status` | *(none)* | Displays system health, providers, tier mappings, and dashboard state. |
| `/crew` | *(none)* | Queries and displays current agent team projects, task counts, and agent states. |
| `/web` | *(none)* | Launches the AGX web dashboard in the default browser. |
| `/code` | *(none)* | Launches the `opencode` coding agent in the current terminal session. |
| `/help` | `/h`, `/?` | Displays the command list and usage hints. |
| `/exit` | `/quit`, `/q` | Leaves the chat session. |


## Attaching images

Images can be attached to messages using multiple methods:

1. Drag-and-drop into the terminal:
   - Dropping an image file path (or a `file://` URI generated by terminals such as Kitty) onto the input box sets the file as the active attachment.
   - If dropped as the only text on the line, the file is staged: `attached <name> - ask about it`. The next message submitted includes the image.
   - If dropped followed by text (e.g., `~/shot.png what is wrong here?`), the message is submitted immediately with the image attached.
   - Supported file extensions are `.png`, `.jpg`, `.jpeg`, `.webp`, and `.gif`.
2. `/attach <path>`:
   - Validates the image path, displays a terminal preview thumbnail, and stages the attachment for the next prompt.
3. `/see <path> <question>`:
   - Immediately submits the question with the image attached.
4. `/drop`:
   - Removes the staged image attachment without sending a message.

When an image is attached, the input box border shows the filename next to the model. Messages with attached images automatically route to the `vision` tier unless an explicit model is specified.


## Image rendering in the terminal

The `agx` client renders graphics directly inside the full-screen interface using two strategies:

### Kitty graphics protocol

When available, `agx` uses the Kitty Graphics Protocol with Unicode placeholders to display images at full resolution, drawn inline with the text so they scroll with the conversation:

- Detection criteria: Standard output must be a TTY, `AGX_NO_IMAGES` must not be set, `TMUX` must not be set, and the terminal must be Kitty, Ghostty, or WezTerm (checked via `KITTY_WINDOW_ID`, `TERM`, or `TERM_PROGRAM`).
- Image processing: The image is converted to PNG format, scaled down to a maximum bounding box of 1400x1400 pixels using Pillow (or `magick`/`convert` if Pillow is unavailable), and base64 encoded.
- Transmission: Chunks of up to 4096 bytes are transmitted via terminal escape sequences:
  `\x1b_Ga=T,f=100,q=2,c=<cols>,m=<more>;<chunk>\x1b\`
- Quiet mode (`q=2`) is enabled to suppress terminal acknowledgment responses.

### Half-block fallback

If the Kitty graphics protocol is not supported, `agx` falls back to 24-bit true-colour half-block characters:

- Requires the Python `Pillow` (`PIL`) library.
- The image is scaled to fit within the terminal width (up to 100 columns), with height scaled to an even number of rows.
- Two vertical pixels `(x, y)` and `(x, y + 1)` are mapped to a single character cell using the upper half block `U+2580`.
- The upper pixel colour is assigned to the ANSI 24-bit foreground and the lower pixel colour is assigned to the ANSI 24-bit background.

If standard output is not a terminal, if `AGX_NO_IMAGES` is set, or if neither protocol nor Pillow is available, graphic rendering is disabled and file paths are printed instead.


## Remote operation

`agx` can operate as a client against a remote AGX server (such as an AGX host reachable over a local network or a Tailscale tailnet).

### Configuration

Remote mode is triggered when a URL is supplied via either the `--remote` command-line flag or the `AGX_URL` environment variable:

```bash
# Using environment variables
export AGX_URL="https://my-workstation.tailnet-name.ts.net"
export AGX_TOKEN="your-agx-token"
agx

# Using command-line flags
agx --remote "https://my-workstation.tailnet-name.ts.net" --token "your-agx-token"
```

To find the authentication token on the host machine, run:

```bash
agx api --show-token
```

### Remote backend behavior

When connected to a remote instance, `agx` switches from the direct Python module backend (`Local`) to the HTTP client backend (`Remote`):

- Chat completions are sent to `POST /v1/chat/completions` with streaming Server-Sent Events (SSE).
- Image generation calls `POST /v1/images/generations`. Returned base64 images are written to a local cache directory at `~/.cache/agx/images/` and rendered in the terminal.
- Image remix calls `POST /v1/images/edits`.
- Image gallery queries `GET /v1/images` and downloads image files on demand to `~/.cache/agx/images/`.
- Model availability is queried from `GET /v1/models`.
- System status queries `GET /v1/health`.
- Crew and task actions (`agx crew`, `agx task`, `agx run`) send requests to the remote dashboard at `/api` and `/action` authenticated via the `X-AGX-Token` HTTP header.


## Environment variables

| Variable | Description | Default |
|---|---|---|
| `AGX_MODEL` | Default model used when `-m` or `--model` is omitted. | `auto` |
| `AGX_INLINE` | When set to `1`, uses the older inline prompt that prints into your shell scrollback instead of the full-screen interface. | Unset |
| `AGX_NO_ANIM` | When set to any non-empty value, disables all terminal animations, including the animated logo, spinners, and morphing glyphs. | Unset |
| `AGX_NO_IMAGES` | When set to any non-empty value, disables image rendering in the terminal (both Kitty protocol and half blocks). | Unset |
| `AGX_SIMPLE` | When set to any non-empty value, disables the bordered input box and falls back to a basic prompt. | Unset |
| `AGX_DASH` | Base URL used to connect to the AGX dashboard for web and crew actions. | `http://127.0.0.1:<AGX_PORT>` |
| `AGX_PORT` | Port number used to construct the default dashboard URL when `AGX_DASH` is not explicitly set. | `8765` |
| `AGX_URL` | Base URL of a remote AGX server. When set, enables remote mode. | Unset |
| `AGX_TOKEN` | Authentication bearer token used when connecting to a remote AGX server. | Unset |
| `AGX_ANIM_SPEED` | Multiplier for intro animation playback speed (e.g., `0.5` for half speed, `2` for double speed). | `1` |
