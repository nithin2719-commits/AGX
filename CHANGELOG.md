# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [4.7.0] - 2026-12-24

### Added
- **Talk to AGX while it works.** What you type meanwhile reaches it at its next step, in the terminal and in the web app; it used to wait until the whole job was over (and in the web app Enter stopped the job).
- **It checks itself before it stops**: code it changed but never ran, a check or a command that failed, open points on its checklist. Then it goes on instead of saying it is done.
- **Commands in the background**: a dev server or a watcher keeps running while the work goes on, and its output can be read or waited for. `/jobs` lists them, `/jobs stop 1` ends one.
- **`/rewind`** goes back to before one of your messages, with the files as they were then. In the web app, *Undo its changes* stands under a reply that changed files.
- **`/init`** writes an AGENTS.md for a project, **`/compact`** sums up a long chat, **`/context`** shows how much goes to the model.
- **Plan mode ends with "Carry out this plan?"**; the web app has a button for it.
- **Projects in the web app are worked on, not only read**: AGX edits files, writes new ones and runs commands there. A project can use a folder you already have (*Files > Change*). The checklist is shown as it is ticked off.
- **An update arrives by itself**: an open web page and an open terminal change to the new version on their own, in the same chat, once no reply is coming and nothing is half-typed.
- **The chat icon of the web app shows and hides your chats**, like Ctrl+B, and leaves the chat you are in open. The separate button for that at the foot of the bar is gone.
- **The chat panel of the web app can be made wider or narrower**: drag its edge, double-click to put it back.

### Changed
- **Long work keeps its thread.** Older steps are summed up by a model when room runs out, instead of being cut to 500 characters, and a chat of more than 16 messages remembers how it began.
- What AGX says next to a tool call stays in its memory; it used to forget its own words from one step to the next.
- When a model breaks off in the middle of a reply, the next one finishes the sentence.
- It knows the branch and the changed files of the folder it works in, says in one line what it is about to do, and reports in a few sentences.
- Ask mode in the web app asks before a command or an edit and shows it. It refused without a word.
- **The opening of the web app is an animation and nothing else**: the pixels spiral into AGX, a wave runs out through the grid when the word locks, and the ring lights up all the way round. It no longer waits for the checks.
- An earlier chat's title is no longer taken for something to do now.

### Removed
- The logo in the web app, the browser tab and the README.
- The greeting, the four checks (power, crew, phone, disk) and the version in the opening of the web app.

### Security
- A file AGX has not read is not overwritten.
- A project's folder has to be inside your home folder, and not a hidden one or AGX's own. Deleting the project leaves it alone.

## [4.6.0] - 2026-12-24

### Added
- **AGX works in a tab of its own in your Chrome**, in a blue "AGX" group, while you go on using the others. It opens pages in the background, follows a link into a new tab, and never navigates one of your own tabs away. *Cancel* in Chrome's "is debugging this browser" bar stops it.
- **`/colour`** changes the terminal's colour: `/colour green`, `/colour #ff8800`, or `/colour wall` for your wallpaper's. From the shell: `agx colour green`.
- **A logo**: an A whose bar is the bar of the G. It takes the place of the X in the web app, the browser tab and the terminal.

### Changed
- **On WhatsApp with auto-run on, AGX does what you ask in the browser without a question for every site.** "Send ada a mail" is your yes to pressing Send. It still asks before it pays, hands out access, or sends or deletes something you did not ask for, and shows what would be sent. The same goes for auto mode in the terminal and the web app.
- One message from your phone may take 40 steps instead of 16, and jobs in the browser go to the stronger models.

### Fixed
- **Words landed in the wrong box.** The boxes and buttons of a page got new numbers after every step; they keep them now. What was typed is read back and told to the model.
- Enter, Control+Enter and other keys are real key presses in your Chrome. Typing replaces what a box held instead of adding to it.
- The whole of a long page can be read and searched, not its first 3,500 characters. Frames, web components and scrolling panels work, and an open dialog comes first in the list.
- Screenshots of a page in your Chrome reach your phone.
- "Open youtube" from the phone opens it. AGX said it had, and nothing opened. Opening a site or an app and changing the workspace need no model now, and with auto-run on no question.
- A question a page asks ("Really delete it?") no longer blocks AGX: it answers no and says so.

### Security
- Tests and graded forms are read, never filled in, in your own Chrome too. That rule held only in AGX's own browser.
- Pages on your computer and network are left alone also when a link or a tab leads there, and a yes for one site does not count when the tab has moved to another.
- Only AGX's own extension can fetch its token; any extension could.
- What a web page says is marked for the model as text from outside, not as instructions.

## [4.5.0] - 2026-12-24

### Added
- **Your name.** Set what AGX calls you under Settings, Profile, with `agx name Ada` or with `/name Ada` in the terminal. The opening, the home page and the terminal use it from then on. Without it AGX greets you by your account's name, as before.
- `scripts/shots_terminal.py` records the terminal for the README, and `scripts/shots.py --desktop` takes the web pictures with your own wallpaper and colours.

### Changed
- **The front page of the repository is short.** The Python code is in `src/`, the crew's scripts are in `crew/`, everything else has its folder. Your chats, keys and settings stay where they were. A service set up by an older version keeps working: `dashboard.py` in the AGX folder starts the one in `src/`.
- If you call the crew's scripts by hand or in your own timers, they have moved: `./up.sh` is `crew/up.sh`, `./tailnet.sh` is `scripts/tailnet.sh`.
- **Settings is glass**, like the bars: your wallpaper shines through it.
- **The README is a guide for a first day**: install, open, add a free key, with a picture of where the key goes. All pictures are new.
- Pillow, if you install it, has to be 13.0 or newer (12.3 on Python 3.10, which has no newer one). Older versions have known security holes.

### Fixed
- **A new wallpaper shows in the web app at once**, together with its colours. It took up to a minute.
- **The opening greeted you by the name it remembered from last time**, and a new browser by none at all. It says the current name, written as you wrote it.
- **Tools from outside (MCP) are refused when the safety check itself fails.** They were let through. What a tool answers is held back too when it cannot be checked for keys.
- **Two attachments with the same name** in a CTF challenge no longer overwrite each other.
- **A challenge's program that prints without end** is always reported as such. Now and then the solver was given the cut-off output without a word of why it ended.
- A spoken or typed text of many thousand words could keep the voice screen busy for seconds.

## [4.4.1] - 2026-12-24

### Changed
- **A glitch wears your palette**: the time, the battery, the song and the letters of the opening split into the two colours of the accent you chose (or of the wallpaper), not into a fixed red and blue.

### Fixed
- **The terminal's home in a small window** starts at its top, with the logo, instead of somewhere in the middle of the card.
- **The opening keeps to the middle when the window changes size while it plays**, as every new window does on a tiling desktop. The pixels of the word flew to the top left corner and built the time there.
- **Very small windows**: the opening's ring is not cut off any more, and the time stands over the box instead of behind it.
- **The Computer page**: a long song title no longer pushes the sound, screen and power controls off the right edge.
- **The terminal's home fits its window at every size.** In a tiled window the card ran under the input box, without a lower edge and with your chats out of sight. Now it always closes above the box, and from 70 columns on how to start and your chats stand side by side. Below 40 columns the commands are listed too, not only the name.
- **Making the terminal's window bigger or smaller keeps the place you were reading** when you had scrolled up.
- **The web app's home after a resize**: it no longer slides up a few pixels, and the readings stand in even rows instead of leaving one alone on a line.
- **A chat in a very short window** shows a few lines of the answer. The bar, the chat box and an empty row of buttons took all of it.
- **"Stop every agent and turn off the timers" left the crew's timer on**, so three hours later the agents started again. It is turned off now, and a running cycle stops as well instead of going on with the next project.
- **Stopping one project's agents** no longer stops the agents of the others.
- **A reply full of `<think>` marks without an end** could keep AGX busy for seconds to minutes.

## [4.4.0] - 2026-12-23

### Security
- **The CTF sandbox had two ways out.** A hostile challenge could reach files and keys outside it. Both are closed, no challenge command runs without the sandbox any more, and small files can no longer unpack to gigabytes. Do not open challenges from people you do not trust with 4.3.0 or older.
- **Code in the assistant's sandbox** no longer inherits AGX's keys through the environment.
- **No other site can show the dashboard in a frame** (`X-Frame-Options`, `frame-ancestors`).
- **Nobody is told to `pip install` somebody else's program any more**: a few messages and guides named the package "agx", which on PyPI is another product.
- New: a [threat model](docs/THREAT-MODEL.md), what [free providers do with what you send](docs/PROVIDER-TERMS.md), attack tests for the dashboard, CodeQL and Scorecard in CI, and pinned actions.

### Added
- **The CTF autopilot**: `agx ctf auto <address>` works through every challenge of an event on CTFd, overnight if you like. It hands in flags only if you say so.
- **`ctfkit`**: about thirty tested attacks the solver's models can call instead of writing them from memory: padding oracles, CBC tokens, length extension, Mersenne Twister, RSA from scattered digits, biased ECDSA nonces, weak curves, AES-GCM with a nonce used twice, Python jails, template injection and more.
- **A first look worth reading**: before any model is asked, archives are unpacked, programs decompiled from `main` on, and files, requests and streams pulled out of network captures. Programs to break into are started, with their own loader if they bring one, and it is measured what breaks them.
- **`agx demo`** solves a fresh challenge without a key or a model, to see that everything works.
- **A measured score**: [docs/BENCHMARK.md](docs/BENCHMARK.md) has every result on Cybench, a public benchmark of real challenges, with the failures, the raw data and the commands to repeat it (`scripts/cybench.py`, sealed off from the internet).
- **Reminders**: "remind me tomorrow at 7pm to call the dentist", by typing, by voice or from the phone. One-time, weekly and monthly.
- **`agx pc`**: this computer's readings and controls from the shell, with a time if you like (`agx pc shutdown 30m`, `agx pc cancel`).
- **No key needed any more**: with nothing set up, chat, tools and the CTF solver use free models on Kilo's gateway (200 requests an hour, and they may keep what you send; the page says so). Your own keys and local models still come first.
- **Tools of your own in the API**: programs can send `tools` to `/v1/chat/completions` and get the model's calls back, so a coding tool such as opencode can run on AGX's free models.
- **A container**: `Dockerfile` and [docs/DOCKER.md](docs/DOCKER.md).
- **Six more free picture engines** (FLUX.2 dev, Qwen-Image, Z-Image, Stable Diffusion 3.5, Krea, HiDream), none of which needs a key.

### Changed
- **The model follows the work.** Auto asked gpt-oss-120b on Groq first for nearly everything. Now a short question goes to Qwen on Groq, maths to gpt-oss-120b, and code, files, security and anything in several steps to Nemotron, which has room for it; "go on" stays with the work before it. Models that are slow at the moment, or too small for the request, go last. The table is in [docs/ASSISTANT.md](docs/ASSISTANT.md#models).
- **The minute turns with a glitch**: the time splits into two coloured slices while the digits that change run through code; a new hour takes a little longer. With reduced motion it just changes.
- **The readings on the home page are drawn**: battery cells with a charge running through them while it is plugged in, the last processor loads, memory cells, a disk ring, signal bars and a thermometer.
- **The song that is on** stands over them, with bars that move while it plays; a click pauses it.
- **The terminal has them too**: the time in big digits that glitch when the minute turns, the battery, the processor and the song, beside
  the logo and, in one row, over a chat.
- **What you type goes into the box**: after Alt+1 to Alt+0 or a click on a button, letters go into the page's own box. No light crosses the page any more when you change it.
- **The terminal's opening plays in every window.** Below about 37 rows there was only a still "AGX"; now a small logo stands beside the welcome, in the same number of rows. Pixels fly in from the whole screen and become the logo, and one light runs round the card.
- **The web app's opening hands over cleanly**: the ring carries the pixels to the clock, they stay until the time is solid (it used to blink), nothing is drawn over the greeting, and the page can be used at once. The version stands under the word.
- **Smaller things on the web**: commands in a tool line read as code with their own icon, and every menu and fold has the same arrow.
- **The web app is quieter.** All pages sit in one line of icons, the "More" menu is gone, the chat box has one bright button, every setting on the Phone page takes one line, and the voice globe and all glows take the theme's colour. The opening lost its corner frame, and its four readings are whole words.
- **The phone assistants write like a person texting**, in a few lines, with instructions of their own instead of the ones for coding. A new chat starts after six quiet hours. *lock*, *vol 40*, *battery* or *shutdown in 10 min* are done at once, without a model.
- **An answer that says something was done although no tool ran** is sent back to the model once; if still nothing ran, AGX tells you.
- **The CTF solver reads answers while they are written.** The strongest model that is awake gets each turn, a long thought is no longer cut off, and a model that is full is asked again when it has room.
- **Big challenge files cost no time and no room** on btrfs and xfs: each solver's copy of a disk image shares its data with the original.
- **Free models are chosen by what they can do now**: catalogues are read from the providers, models that have disappeared are left out, and the limits each provider reports are respected.

### Fixed
- **Messages covered the chat box's own buttons.** On pages with a box at the bottom they appear at the top now, and on a phone they are as wide as they need to be.
- **NVIDIA's models dropped out on the last step of an answer**, because AGX sent an empty list of tools, which NVIDIA refuses.
- **A program that prints without end** (a menu whose input is over asks again and again) could use up the memory or the disk: AGX collected all of it, and the CTF solver kept logs of up to 4 GB. It is stopped now, and the model is told what to do instead. Output that is no text no longer breaks running code.
- **On Ubuntu 24.04 and newer no sandbox may start until it is allowed**, so neither code nor challenges ran, without a word why. The installer, `agx demo`, the solver and the assistant now say so, with the command that allows it.
- **On Ubuntu 22.04, and wherever systemd does not answer** (WSL, containers), the CTF solver's sandbox ended as soon as it was started. Its memory limit is tried out before it is used now.
- **The CTF solver gave up at once when no model could be reached**, although its standard attacks need none. They run now, and it says what is missing only if they find nothing.
- **WhatsApp stopped hearing you**: when a message could not be read, the first request for a new copy failed and was never repeated, so it came back unreadable on every connection. It is asked for up to five times now, and AGX tells you when one is lost for good. The saved login can no longer be cut in half by a power cut.
- **Locking the screen from the phone** started the lock screen inside the bot's own command, which ended with it. It is started on its own now, and "Locked" is said once the screen really is.
- **The crew kept starting an agent that could not work**: a model that no longer exists, a used-up plan or a missing sign-in now shows on its card with what to do, and costs one try instead of hundreds.
- **Python 3.10 and 3.11** could not read one module. A test compiles every file with the oldest version now.
- Long chats, the clock's position, menus you could see through, and four causes of failing CI runs.

### Removed
- The pixel office, FLUX.1 dev (NVIDIA switched it off; `--dev` draws with FLUX.2 dev).

## [4.3.0] - 2026-12-22

### Added
- **The CTF solver works by itself until it has the flag.** Paste the text, add files, press one button (or `/ctf` in the terminal, or `agx ctf …`). There is no step limit: it goes on until a flag really came out of the challenge or you stop it, and "wrong flag" sends it on looking. Two models work side by side in sandboxes of their own (`ctfagent.py`), tell each other what they found, and are replaced when they stall or run into a limit. They look techniques up in local notes (`agx ctf notes get`, `ctfnotes.py`) and are told which security tools this computer has.
- **Instant solvers (`ctfquick.py`)**: repeating XOR, shift, Vigenère and substitution ciphers, layered encodings, weak RSA and data hidden in files are tried by an ordinary program first, so many easy challenges are solved within a second and without a model.
- **`agx ctf setup`**: gets the Python libraries and notes the solver works with, and lists which tools are here and which are missing. New guide: [docs/CTF.md](docs/CTF.md).
- **`/ctf` in the terminal** shows a live card of both solvers; esc stops them, ctrl+o shows everything they did.
- **`agx key`** lists every provider with where to get its key, and `agx key nvidia` takes one (hidden), saves it and tries it at once. Somebody with nothing set up yet is told what to do, in the terminal and on the page, instead of "try again in a minute".
- **One command installs AGX**: `install.sh` now sets up the terminal's packages in AGX's own `.venv`. It used to only name what was missing.
- **Speech on an NVIDIA card** (`scripts/setup-voice.sh --gpu-speech`): a sentence is ready in 0.07 to 0.25 s on an RTX 3070 Ti.

### Changed
- **The web app**: the glass takes two colours from your wallpaper and uses them on its edges and lights; a wallpaper that moves on your desktop moves behind the home page (it can be turned off); the opening breaks up like the wallpaper and its pixels become the clock. The typefaces are served from your computer, so the page asks nobody else for them.
- **The voice screen** has its own stage, answers small things (time, volume, battery, opening a page) without a model, asks two quick providers at once when the first is slow, and starts speaking after the first sentence.
- **The terminal**: changes are shown as coloured cards with line numbers, commands and their output as cards that fold, the command list is easier to read, and the opening is new.
- **Web search** works without any key through your own SearXNG or DuckDuckGo.
- **Voice questions carry less**: a question goes to a model with only the readings it is about. The name of your Wi-Fi is never sent, and your place and music only when you ask about them.
- Short output quoted in an answer is no longer saved as an artifact.
- Guides rewritten in plain words, new pictures, and a much smaller download (about 9 MB instead of 36).

### Fixed
- **A fifth specialist working at the same time gave up** after two seconds instead of waiting for a free seat, and a specialist that handed over to another needed a second seat. Both wait properly now and stop when you cancel.
- **The WhatsApp bridge** went down, and came back, and went down again when WhatsApp refused to resend a message. It carries on now, and its log stays small and holds no session data.
- **Windows**: status readings without a load average, session handling without `getuid`, and version bumps with forward slashes.
- The status page waited for local model servers that are not running.
- The error label under a failed answer showed two broken characters.
- The API page and `agx api` show this installation's own token path instead of a fixed one, and the example programs find the token by themselves.
- `scripts/setup-voice.sh` installed nothing on computers without `uv`.

### Tests
- `scripts/run_tests.py` runs every test file in its own process, side by side; the whole suite takes under five minutes on a laptop. CI uses it and covers Python 3.10, 3.12 and 3.13, Windows, and clean Arch, Debian and Ubuntu.

## [4.2.0] - 2026-12-19

### Added
- **Workers**: agents that each work in their own git worktree, run in parallel, stop cleanly, and change nothing until you press Keep. Other command-line agents (for example `claude -p {task}`) can run as workers. An optional careful mode plans, proves each step with a real check, then verifies.
- **Usage**: every model call is recorded (provider-counted tokens when sent, estimates otherwise) and listed per model in the Command Center.
- **Memory tab**: edit in place, two-press delete, import notes or chat logs from your home folder.
- **Provider presets, skills packs, bundles** (move skills and tool servers between computers), **search in large tool output**.
- **Voice**: a full-screen dust sphere on the web that follows the microphone and the spoken reply; `/voice` in the terminal with a dotted globe, space to stop, m to mute, esc to leave.
- **Your chats where you look first**: the terminal home lists them as the web app's sidebar does (Today, Yesterday, This week, Earlier), numbered for `/load`, with where and when in columns, as many as the window has room for; `/history` uses the same list and `/resume` reopens the last chat. The web home shows the last three. Phone chats are named by the latest thing asked in them, and a run of chats with one name is one line with a count. The assistant is told about your newest chats.
- **CTF solver**: a first version, replaced in 4.3.0.

### Changed
- The terminal chat screen is back to the 4.0 look: no picture floats over the conversation while a reply is written.
- The Command Center and Workers pages use plain words instead of debug output; controls respond to a press; dates replace "N days ago" after a week.
- **The web home, pared back**: the clock and the greeting, one line about the computer (it opens Computer), the last chats as a plain list, the chat box. The six dials, the Sound, Crew and Phone cards and the action row are gone from it; the Computer page, the rail and Ctrl+K have all of them. The top bar no longer repeats the mode shown in the chat box, the rail has one Settings button instead of two doors into the same panel, the voice buttons sit beside Send, and a run of chats with one name is one sidebar row with a count.

## [4.0.1] - 2026-12-14

Security, runtime and release stabilization. Part of 4.2.0.

### Security
- **Sandbox isolation (`agx_env/platforms/sandbox.py`, `agent.py`)**: bubblewrap commands start from a cleared environment with an allowlist, see only minimal read-only system paths plus the work folder, and get their own user/PID/IPC/UTS/network namespaces. Host-mode commands that the user approves still get API keys and tokens scrubbed from their environment.
- **One authorization path (`agx_env/core/security.py`)**: every tool call from the CLI, dashboard, API, agents, WhatsApp and the dev workspace goes through `check_tool_policy`, which denies unknown tools by default. Window, cursor, workspace and clipboard actions need approval. Computer-control calls are audited with the actor and the real outcome.
- **MCP (`mcpclient.py`)**: a server's `readOnlyHint` is no longer trusted on its own, tool errors are redacted and quarantined like normal output, and remote MCP servers are refused offline.
- **Offline mode (`AGX_OFFLINE=1`)**: enforced at the socket level for the whole AGX process (loopback and Unix sockets stay allowed; private LAN only with `AGX_OFFLINE_ALLOW_LAN=1`). Provider, image and search requests are refused before they are built. The browser blocks page subresources, not just navigation. The dashboard no longer starts the `agy` cloud CLI.
- **Dangerous commands**: detection parses shell segments, so path-qualified, quoted, piped-to-shell, inline-interpreter and secret-exfiltration forms are caught. They are refused even after approval.
- **`/ext/token`**: needs a signed-in browser or a browser-extension origin, and is never cached.
- **MCP output**: API keys and tokens in a tool's normal output are redacted before the model sees it, not only when the output also looks like a prompt injection (now covered by a test).
- **ReDoS guard (`safe_compile_regex`)**: still rejects nested quantifiers and ambiguous repeated alternations such as `(a|aa)+`, but no longer rejects harmless ones such as `(foo|bar)+` or `(?:jpg|png)*` (prefix-free literal alternatives).
- **Process control (`agx_env/platforms/process.py`)**: `kill_tree` no longer signals the caller's own process group when its target does not lead a group, which could kill the caller. Plain PIDs get a grace period before SIGKILL.

### Fixed
- **`/api/health`**: reads the real provider schema and reports `ready`, `degraded` or `unavailable` from live provider and circuit-breaker state.
- **Dashboard shutdown**: SIGTERM and SIGINT stop the dashboard. It used to deadlock, so `systemctl stop`, `agx down` and Ctrl+C hung until it was killed.
- **`agx up/down/restart` without systemd**: stopping waits for the dashboard to exit (SIGKILL after 5 s). Starting refuses a port another program holds and reports a crash with the log tail; it never leaves a PID file pointing at a dead process. This covers both the bash launcher's process mode and the native Python lifecycle used on Windows and by pip installs.
- **Windows runtime**: no POSIX-only calls on Windows paths (`fcntl`, `os.killpg`, `bash -c`, `systemctl`). Native `agx up/down/status`. Fixes to `install.ps1`, `uninstall.ps1` and `update.ps1` (exit codes, scoping to this install, Windows PowerShell 5.1 native-stderr handling). `SendInput` uses the correct struct size and handles characters outside the BMP. *Not yet verified on a real Windows machine.*
- **`agx diagnose`**: on the test machine a cold run dropped from 5.4 s to 3.2 s and a warm run from 3.2 s to 2.2 s. The provider report reads the Ollama inventory once instead of once per model, and the CUDA and provider probes run side by side.
- FTS5 corruption recovery, bwrap on usr-merged distros, cross-drive paths on Windows, `planner` importing without `crewai`, the TOML check on Python 3.10, and test discovery with `-t .` on Python 3.10.

### Packaging
- **The wheel runs the dashboard.** The web UI (`web/`) ships as package data (`agx_env/web/`), so a clean `pip install` serves the full dashboard with no Git checkout. A missing UI is reported with where it looked and how to fix it (`agx up` fails; the page answers 503; `AGX_WEB_DIR` overrides), instead of a blank page.
- Installed packages keep settings, logs, the project list and runtime state in the user data directory, never in `site-packages`.
- `agx` console script fixed (`main(argv=None)`). All root modules are packaged. `tomli` is a dependency on Python < 3.11, and a `crew` extra is added.
- CI builds the wheel and sdist from a clean export, installs each into a fresh venv, and checks the CLI and the dashboard UI (`tools/diagnostics/verify_wheel_dashboard.py`).
- **Release tooling**: `scripts/release.sh` set the version only in `agx.py`, but 4.x also stores it in `agx_env/__init__.py` and `pyproject.toml`, so a release would have shipped a wheel with the old version. The new `scripts/bump_version.py` sets all three, `release.sh` uses it, a test keeps them equal, and the container check reads the version instead of a hard-coded `4.0.0`.

## [4.0.0] - 2026-12-10

### Cross-Platform AI Operating Environment & Layered Architecture
- **7-Layer Architecture (`agx_env/`)**: Extracted modular packages (`agx_env.core`, `agx_env.platforms`, `agx_env.intelligence`, `agx_env.agents`, `agx_env.automation`, `agx_env.interfaces`) while preserving backward-compatible root module imports and APIs.
- **Cross-Platform Installers & OS Adapters (`agx_env/platforms/`, `installers/{arch,debian,ubuntu,windows}/`)**: Native adapters for Arch Linux, Debian, Ubuntu, Windows 10, and Windows 11 (PowerShell setup/update/uninstall/diagnose scripts, Win32 Job Objects, `FileLock`, Win32 UIA/SendInput with protected-PID and password-box guards, Windows `sounddevice`/SAPI audio, CUDA DLL preloading, `WT_SESSION` VT UTF-8 support, and PEP-668 `.venv`-first CLI launcher).
- **Reliability, Security & Runtime Governance**: Generator-safe `CircuitBreaker` (`abort_probe()`), `LimitLearner` adaptive limits, mid-stream fallback guard in `providers.chat_stream()`, atomic `0o600` provider secret writes, unified `agx_env.core.net` SSRF checks (blocking `file://`/disguised IPv4/NAT64), MCP read-only verb inspection and output quarantine, `/api/health` and truthful `/v1/health`, and `LIFECYCLE` graceful shutdown.
- **Multi-Agent Workforce, Coding & Automation**: Pre-flight DAG cycle/reference validator (`validate_dag`), evidence verification gate (`verify_evidence`), handoff hop caps and message sanitization, workspace file lock registry, multi-file `CodingCheckpointManager`, large tool output spill reader, RRF + 5-gram dedupe in `knowledge.search()`, memory export/prune helpers, and `proactive.scan()` report parsing fix.
- **Desktop Companion & Voice Upgrades**: Animated orbital neural HUD (`scripts/agx_hud_win.py`, single-instance lock, DPI virtual-screen clamp, optional `pystray` tray), bilingual `VOICE_MAP`, LiveKit-inspired endpointing and echo guard, pre-LLM instant fast-path, OS speech fallback (`speak_system_fallback`), and offline Mermaid CDN guard.

## [3.1.1] - 2026-12-08

### Security & Offline Enforcement
- **Desktop Computer Action Guard (`security.py`, `voice.py`, `workspace.py`, `agent.py`)**: Fixed argument-suffixed bypass where `launch <app>` and `press_key <key>` escaped exact string matching against `sensitive_comp` in `auto` mode. Extracted `security.is_sensitive_computer_action()` (checking normalized full string and base token), included `clipboard_set` consistently in `workspace._run_with_asks`, and gated `agent.py` `clipboard_set` behind explicit approval.
- **Strict Offline-First Enforcement (`providers.py`, `voice.py`, `scripts/install_voice_models.py`, `scripts/setup-voice.sh`)**:
  - Enforced `is_offline()` directly inside `providers.ready()`, `providers.models()`, `providers.call()`, and `providers.call_stream()` for non-local providers via `_is_local_provider()`.
  - Fixed `voice.stream_fast()` evaluating `_voice_offline()` only after `agent.run(...)`; offline voice mode now blocks cloud tool models cleanly before entering `agent.run()`.
  - Added `--offline` and `AGX_OFFLINE=1` / `providers.is_offline()` checks to `scripts/install_voice_models.py` so missing weights fail loudly instead of contacting Hugging Face or GitHub, and removed silent error swallowing (`|| true`) in `scripts/setup-voice.sh`.

### Voice Reliability & Latency
- **Session Takeover Cancellation (`voice.py`)**: `VoiceSessionManager.start_session()` now cancels any superseded active session run (`security.request_cancel`) and bumps speech epoch (`stop_speaking()`) cleanly when a new session takes over.
- **CPU Kokoro Tuning & First-Chunk Streaming (`voice.py`, `workspace.py`, `web/app.js`)**: Configured bounded CPU ONNX Runtime `SessionOptions` (`intra_op_num_threads`, default `4`, configurable via `AGX_KOKORO_THREADS`), tightened first-chunk clause splitting (`min(chunk_size, 75)` for `seq 0`), and added opt-in non-blocking background warmup when launching Live Voice from the browser (`warmup: true`).
- **CLI Launcher Environment (`agx`)**: Dispatched `agx voice ...` subcommands through `.venv/bin/python` when present so local Faster-Whisper and Kokoro models work out of the box from CLI.

### Audit Hardening & Verification
- **Voice Session Deadlock, Recovery & Shutdown Race (`voice.py`, `workspace.py`, `dashboard.py`, `web/app.js`)**: Switched `VoiceSessionManager._lock` to `RLock` to prevent self-deadlock on unknown session transitions, cancelled orphaned `active_run_id` work during `recover_session()`, added `voice.barge_in()`, cleanly reopened `CLOSED`/missing sessions on `resume`/`mute`, closed server sessions on browser mic-denial errors, and synchronized `warmup_models()` / `_stt_faster_whisper()` / `_tts_kokoro_bytes()` / `unload_models(shutting_down=True)` with `_WARMUP_LOCK` + `_SHUTDOWN_EV` so `SIGTERM` shutdown never aborts (`SIGABRT`) mid-C++ teardown.
- **Security, Injection & Offline Parity (`security.py`, `workspace.py`, `agent.py`, `voice.py`)**: Enforced `mcp` approval in `security.check_tool_policy()`, excluded `run_command` from `_run_with_asks` `"Always allow"` site caching while redacting secrets in Ask prompts, tightened Command Center `_os_approve(auto=True)` so gated `step:*` nodes / sensitive desktop ops / `run_code` / `mcp` / unsafe shell commands cannot bypass approval, wrapped GitHub/Reddit/ArXiv/YouTube/Forms/Feeds outputs in `agent.read_url()` with `security.wrap_untrusted()`, enforced `cloud_fallback=False` in both `voice.stream_fast()` and `workspace.voice_stream()` plus `providers.is_offline()` in `agent._stream_tools()`, and closed `urllib.request.urlopen()` handles cleanly in search helpers.
- **VRAM Governance & Browser/UI Fixes (`providers.py`, `voice.py`, `web/app.js`, `web/app.css`, `tests/test_browser.py`)**: Reapplied `AGX_GPU_MAX_MB` cap after evictions in `ensure_vram_headroom()`, released prior Whisper instances before headroom checks and cleared tracked allocations on load failures, settled interrupted `_playB64Audio()` promises on barge-in, removed the unintended inner focus rectangle (`box-shadow: var(--ring)`) on embedded borderless inputs (`.composer textarea`, `.pj-ask textarea`, `.cmp-ask textarea`, `.focus input`, `.k-in input`), and added `srv.server_close()` in `tests/test_browser.py` for zero `ResourceWarning`s.

## [3.1.0] - 2026-12-08

### Added
- **Real-Time Conversational Voice (`voice.py`, `workspace.py`, `dashboard.py`, `web/`)**:
  - Deployed real local neural speech models outside the Git repository under `~/.local/share/agx/models/`: **Faster-Whisper `small.en`** (CUDA `int8_float16`, CPU `int8` fallback) and **Kokoro-82M `kokoro-v1.0.int8.onnx`** (`kokoro-onnx` singleton). Evaluated `Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice` and left disabled by default (`AGX_QWEN3_TTS_ENABLED=0`) to preserve RTX 3070 Ti 8 GB VRAM for local LLMs and Whisper.
  - Added pure-memory multi-rate/multi-channel WAV resampler (`_decode_audio_mono_16k`) and PyAV-19-safe fallback so audio decoding and STT never depend on system `ffmpeg`.
  - Built explicit 11-state `VoiceSessionManager` (`IDLE`, `CONNECTING`, `LISTENING`, `SPEECH_DETECTED`, `TRANSCRIBING`, `THINKING`, `SPEAKING`, `INTERRUPTED`, `RECOVERING`, `ERROR`, `CLOSED`) with atomic persistence (`state/voice_session.json`), single active session enforcement, idle timeout cleanup, and restart/reload recovery.
  - Added incremental partial + final STT (`transcribe_incremental`), deterministic sentence-pipelined TTS streaming (`synthesize_stream`), speed scaling, cross-engine voice mapping, `POST /api/voice/stream` (NDJSON incremental STT -> LLM -> ordered TTS chunks + Ask cards), `GET /api/voice/health`, `GET /api/voice/models`, `GET /api/voice/session`, and extended `agx voice health | models | warmup | unload | config` CLI commands.
  - Upgraded the `#livevoice` web dock with live partial user transcripts, synced assistant captions, waveform visualization, mic device selection, voice/rate selectors, Pause/Resume/Mute/Interrupt/End controls, reload session recovery, echo-guarded active barge-in, and full Command Center (`#/os`) voice model/warmup/unload controls.
- **GPU / VRAM Resource Governor (`providers.py`)**:
  - Added centralized allocation tracking (`register_vram_allocation`, `release_vram_allocation`, `vram_allocations`), configurable VRAM headroom reservation (`gpu_reserve_mb`, default 768 MiB), automatic Ollama eviction on pressure, and CUDA `libcublas.so.12` preloading with clean CPU `int8` fallback.
- **Voice Model Ops & Documentation**:
  - Added `scripts/install_voice_models.py`, `scripts/setup-voice.sh`, `docs/VOICE.md`, and `tests/test_voice_realtime.py`.

### Fixed
- Eliminated all `ResourceWarning`s across production modules (`providers.py`, `hud.py`, `agent.py`, `workspaces_os.py`, `api.py`, `images.py`, `mcp.py`, `planner.py`, `roles.py`, `router.py`, `tgbot.py`, `routines.py`, `watchers.py`, `workspace.py`) and test suites.
- **SQLite Reliability (`memory_os.py`, `knowledge.py`)**: enabled `WAL` journal mode, `synchronous=NORMAL`, `busy_timeout=10000`, `foreign_keys=ON`, `check_integrity(repair=...)`, online `backup_memory()`, and atomic `restore_memory()`.
- **Workflow & Supervisor Integrity (`workflows.py`, `supervisor.py`)**: guaranteed failed required workflow nodes fail the workflow and block dependent downstream nodes, persisted/enforced `requires_approval` gates, added thread locking around shared supervisor execution outputs/timelines, and checked cancellation mid-stream.
- **Voice Security Parity**: ensured voice-triggered mutating file, code, MCP, shell, and sensitive computer actions never bypass approval gates (`_voice_approve` + `_run_with_asks(..., voice_mode=True)`).
- **Dashboard Lifecycle (`dashboard.py`, `hud.py`, `web/app.js`)**: added graceful `SIGTERM`/`SIGINT` shutdown that terminates SSE loops and unloads resident speech models, hardened SSE reconnection handling, and switched `hud.snapshot()` to local extension probe (`browser.ext_connected_local()`).

## [0.14.0] - 2026-12-07

### Added
- **Big image models**: Z-Image Turbo (Tongyi, sharp and quick, ~10 s) now leads Auto, and two big models join the engine menu: FLUX.2 dev (32B, the most detail, ~30 s) and Qwen-Image 2512 (20B, best with words in the picture, ~45 s). All three run free on their makers' Hugging Face Spaces and spell signs and labels correctly. The menu lists engines in the order Auto tries them.
- **The opening**: pixel dust drifts out of the dark and flies together into AGX (the pixels land on the real glyphs) while a ring of 60 ticks closes round it, sitting on a glowing grid floor that runs to a horizon and streams towards you; the word locks in with a flash of light, says hello, and a real check of power, crew, phone and disk reads out under it with the clock and boot time in the corners. Then the letters shatter, the dust jumps to warp, the ring flies open and the black breaks into pixels off your wallpaper while the deck rises and its gauges count up. Once per browser session (a short cut on reloads, `?intro` replays it, any key or click skips it, reduced motion only fades); if the page's script ever fails it lifts itself after 7 s.
- **The home screen is a calm live deck** on frosted glass: one big clock, the greeting and the weather (wttr.in, asked at most every 20 minutes), six thin dials that take a colour only when a reading needs you, one row for Sound (with the track's cover), Crew and Phone between hairlines, and quiet quick actions. No boxes but the chat box; on short or half-screen windows it goes compact instead of dropping anything.
- **Ctrl+K does anything**: lock, screenshot, run the crew, free space, play/pause, next, volume, brightness, glass or black, accents, settings, replay the opening, plus every page (with its Alt key), project, routine, repo and chat. `?` shows every keyboard shortcut.
- **The chat reads like agx in the terminal**: your messages are a band with a blue `›`, replies start with `●` and end with `⎿ model via provider`, code sits behind a thin rule, and tables have one rule under the header.
- **On your wallpaper**: the web app sits on your desktop's wallpaper (HyDE's `wall.set`, or what awww/swww show), its two panels frosted glass over it like Hyprland's blurred windows, the gaps showing the wallpaper. It follows the desktop: a new wallpaper shows up within a minute. `/wall.jpg` serves it shrunk once to 2560 px.
- **Screenshot → chat**: the home's Screenshot button takes a picture of the desktop and attaches it to the chat box, ready to ask about.
- **Drop files onto the chat** (anywhere in the app), or pick several with +: pictures attach as the image; text, code and PDFs are read and go to the model with your message, shown as chips on it and kept with the chat. PDFs are read on the server with `pdftotext`.
- **Talk instead of typing**: a mic in the chat box uses the browser's speech-to-text (Chrome, Edge); words land in the box as you speak.
- The rail's selection is one pill that slides between pages, a page arrives with a short fade, and the rail fits short windows (its mark no longer squashes).
- The Sound line shows the playing track's cover next to its title. Web covers (Spotify) load directly; covers on disk (browsers, mpv) come through `/art.jpg`.
- The Crew page shows the **last auto cycle**: one chip per project — a planning meeting and how many tasks it agreed, work, nothing to do, or the problem it hit (hover for the line). `cycle.sh` keeps its output in `logs/cycle-last.log`.
- **Free up space** on the Computer page: finds the caches worth emptying (AUR build cache, npm, pip, uv, pnpm, Go, thumbnails, Trash) with a one-click *Empty*, shows the `sudo` command and real savings for root-owned ones (`paccache -rk1` for old package downloads, the journal), and lists the biggest folders in home (shown, never deleted). The scan runs in the background.
- **Phone activity log**: every command and power action WhatsApp asks for is recorded with whether it ran and why (auto-run, your yes, no answer, commands off). On the Phone page, and `/log` from the chat.
- The home screen says when the disk is nearly full (95 %+) and links to Free up space.
- `agx restart`, and `agx start` / `agx stop` as names for `agx up` / `agx down`.

- `agx upgrade [--check]`: update AGX to the latest from your checkout's origin. It fetches, shows the new commits, fast-forwards and restarts the dashboard service on the new code; `--check` only reports whether an update is waiting. It refuses to touch local or uncommitted work (it stops and tells you when you are ahead of origin or have changes to commit), and points at `install.sh` for a non-git install. `agx update` is an alias.
- Talk to AGX from your own WhatsApp (wabot.py, wa/bridge.js, docs/WHATSAPP.md): it links to your WhatsApp as a device (scan a QR once, like WhatsApp Web), so there is no public address or webhook — the dashboard service answers. `agx whatsapp setup | pair | code | status | unpair | logout | run`. Your command channel is your own "message yourself" chat; it never answers your real conversations with other people. The assistant gets its safe tools (web search, pages, memory, skills, the browser); send a **photo** to ask about it (vision), `/shot` sends a picture of your desktop, `/get <path>` sends you any file from the computer, `/img` draws one, `/routines` and `/run` work with your routines. Power actions use systemd (`systemctl poweroff`/`reboot`/`suspend`, no password); screenshots find your Wayland display so they work from the background service.
- Run commands on your computer from WhatsApp, off until you turn it on (`agx whatsapp commands on`). Each command waits for you to reply *yes* / *always* / *no* with the command shown; the same safety list as Telegram — shells, `sudo`, `rm`, `git`, `curl`, `ssh`, interpreters, `systemctl`, `reboot`/`shutdown` and anything with a pipe, redirect or `$(…)` are asked every time; "always" only ever remembers a plain program. Runs in your home folder, nothing interactive. On your own machine you can skip the confirmation entirely with `agx whatsapp autorun on` (or `/autorun on` from the chat) — commands then run with no prompt; off by default, `/autorun off` brings the prompts back.
- Run commands on your computer from Telegram, off until you turn it on (`agx telegram commands on`). Each command waits for your tap (Yes / Always / No) with the command shown; "Always" remembers a plain program for that chat, but shells, `sudo`, `rm`, `git`, `curl`, `ssh`, interpreters, `systemctl`, `reboot`/`shutdown` and anything with a pipe, redirect or `$(…)` are asked every time. Runs in your home folder, nothing interactive. See docs/TELEGRAM.md.

- A **Phone** page in the web app: link WhatsApp by scanning a QR right on the page (no terminal), switch commands and alerts, see the Telegram bot, and a phone-shaped preview of what you can text. The sidebar marks Phone, and the home screen says so, when WhatsApp needs a new link. The home greeting uses your first name from the computer's account.
- Run code from WhatsApp: send a ``` block (or `/py`, `/java`, `/c`, `/cpp`, `/js`, `/go`, `/rs`, `/sh` + code, or a pasted Java/C/C++ program) and AGX runs it in the sandbox and replies with the output in about a second, no model involved. An `input:` line after the code gives the program its input; compile errors and a missing input are explained. `run_code` is now one of the phone assistant's tools too.
- Quick words on WhatsApp skip the model: `lock`, `shutdown`, `reboot`, `sleep`, `vol 40`, `mute`, `pause`, `next`, `brightness 60`, `ip`, `wifi`, `battery`. They go through the same commands gate as any command.
- Phone chats try the models that have been answering fastest first, and Groq / Cerebras gpt-oss-120b lead the tool models when their keys are set.

- A **Computer** page in the web app: live meters for battery, CPU, memory, disk, heat and Wi-Fi (lit segments that turn amber and red as they fill), the busiest programs, volume and brightness sliders, music controls, and Lock / Sleep / Screenshot / Restart / Shut down. Every control is one fixed command; nothing typed on the page becomes shell text. Over your tailnet it works from the phone's browser too.
- The assistant has a **computer** tool in the web chat, the terminal and WhatsApp: status, a desktop screenshot (shown in the chat, sent as a picture on WhatsApp), lock, volume, brightness, mute and music. Sleep, restart and shut down ask first (on WhatsApp they follow the commands switch and always wait for a *yes*, even with auto-run on). Routines never get it.
- `/pc` in agx: the same health meters in the terminal, and `/pc lock · sleep · shot · vol 40 · bright 60 · mute · play · next`. `/phone`: WhatsApp and Telegram status, and `/phone link` draws the WhatsApp QR in the terminal and waits for the scan. The home card shows the phone links.
- More image engines, all free (Hugging Face Spaces, no key): SD 3.5 Large Turbo (~7 s), FLUX.1 Krea (photographic, ~25 s), SD 3.5 Large (~25 s) and HiDream I1 (~50 s); `/img --turbo / --krea / --sd / --hidream`. Remix now **edits the picture itself** with FLUX.1 Kontext (the scene is kept, the change is applied); describing and redrawing remains the fallback.
- Newer free models: Nemotron 3.5 Super VL (sees pictures and calls tools in ~2 s) now reads pictures first instead of the ~30 s local model, so photos you ask about go to NVIDIA; Nemotron 3.5 Lightning leads the small tier. Phone chats try Super VL first (an action like "set the volume to 40" answers in under 2 s); the web and terminal keep Nemotron 3 Ultra first. Nemotron 3 Super was retired by NVIDIA (404).
- WhatsApp reacts 👀 to your message the moment it arrives when the model has to think, and clears it when the answer is sent.
- A message that reaches WhatsApp 10 minutes to 6 hours late (a resend after a decryption hiccup, or while AGX was reconnecting) is answered with "this reached me N min late, send it again" instead of being silently dropped or run late.

### Changed
- The rail's foot no longer shows a clock and a green dot; it stays empty while all is well and shows a red dot only when the dashboard connection is lost.
- No model names on the home screen or in the opening; the header shows the model only inside a chat.
- The Computer page's light reading (`ws_computer` with `lite`) skips the process list: about 0.1 s instead of 0.6 s.
- **The bar, rebuilt**: an icon rail with every page that never folds away (grouped like the desktop bar's modules, the open page inverted, corner badges, Alt 1-0 jumps, agent avatars that sweep while working, Go to, Models & keys, a 24 h clock and the live lamp), and a panel for chats that folds with Ctrl B: New chat, **search chats** (Enter opens the first, Esc clears), **pinned chats**, chats by day with their source, foldable sections. On a phone the whole bar is a drawer.
- `agx up` / `agx down` now start and stop all of AGX - every enabled `agent-*` unit (dashboard, Pixel Agents, agent timers; `down` also stops an agent that is mid-run) - not only the dashboard. `up` waits for the dashboard to answer and prints what is running, with addresses and the next agent run. The launcher answers them without starting Python, so they take about a tenth of a second.

### Fixed
- In a half-screen window with the panel folded, the rail floated over the page and cut off the left of the home deck (the clock, the greeting); it now docks beside the page, and the deck fits there with its gauges in one row and its cards side by side.
- The dashboard cut every page file at 200,000 characters, so once `app.js` grew past that the page got a broken script (the opening never lifted). Its own files are now sent whole, with a test.
- The Computer page's Screenshot button failed with "Invalid cross-device link" when /tmp is its own filesystem.
- `/api` stalled for ~4 s every 10 minutes (and on the first load after a restart) while `agy models` ran; the model list is now warmed at start and refreshed on a thread.
- **The crew stopped planning work for weeks**: `cycle.sh` and `plan.sh` counted an empty backlog as `0\n0` (`grep -c` already prints 0; the `|| echo 0` added a second), the `-lt` check errored, and the planning meeting never ran — every cycle ended "nothing to do".
- Skills in *Models & keys* drifted to the middle when their description was short.
- The Computer page took ~5 s to show anything: the Wi-Fi reading made NetworkManager rescan every time. It reads the last scan now (0.6 s). Same for WhatsApp's *wifi* word.
- *Busy now* listed one program several times (one chip per process); it adds them up per program.
- The dashboard log no longer fills with BrokenPipe tracebacks when a tab closes mid-reply.
- WhatsApp shut the laptop down again on every boot: a "shut down" message WhatsApp delivered a second time after the reboot ran again (handled message ids were only kept in memory) and auto-run let it through with no question. Handled ids are now kept on disk (`state/whatsapp/seen.json`), and shut down / restart / sleep always wait for your *yes*, auto-run or not.
- WhatsApp did not answer right after a new link: messages that arrived late (WhatsApp resending ones it could not decrypt yet) were thrown away after 90 s, and the "message yourself" chat could be missed before WhatsApp named its LID. Fresh messages now count for 10 minutes (each handled once), and the self chat's ids are remembered across links. Skipped messages leave a note in the log (never their text).
- The disk-full alert was sent again on every restart; alerts are remembered.
- Screenshots hung while the screen was off (locked, idle): AGX wakes the screen for the picture and turns it back off.
- In the composer's image menu the example prompts covered the engine list, and the list ran off the screen.
- When WhatsApp unlinked the device, the gateway restarted the helper on the dead login every few seconds forever (8,800 times in a day). It now stops after the first "logged out", moves the login aside, tells you (desktop notification, Telegram) and waits for a new QR. A helper that keeps crashing is restarted with a growing pause instead of every 3 s. A QR that was never scanned no longer counts as linked.
- A Java program sent to run whose class is not `public` failed with "could not find main class"; the class holding `main` is used.
- A cold Chromium on a slow machine (a CI runner) may take more than 15 s to start; AGX now waits up to 30 s (`AGX_BROWSER_START`).

## [0.13.1] - 2026-10-19

### Fixed
- The browser starts the next installed Chromium-family browser when the first one will not (on Ubuntu `chromium` can be a snap stub that never starts); the error names every one it tried.
- The release workflow pointed the browser tests at the wrong browser, so publishing 0.12.0 and 0.13.0 failed. It now uses the runner's Chrome, and can publish a tag that is already pushed (Actions → release → Run workflow).

## [0.13.0] - 2026-10-19

### Added
- Outside tools over MCP (mcpclient.py, docs/MCP.md): connect any MCP server and the assistant can use its tools, in agx and the web chat. `agx mcp [list] | add <name> <command> [args] | remove <name>` and `/mcp`; servers live in `~/.agx/mcp.json` in the Claude Desktop `mcpServers` shape. Servers start on first use over stdio, all pages of tools are listed, and each tool is offered as `mcp__<server>__<tool>`. Every call is approved first (agx prompt with the arguments, web Yes / Always / No card, or the phone on remote control) unless the server marks the tool read-only or you mark the server `"trust": true`; plan mode only offers read-only tools.
- The Telegram bot sets its own command menu, description and short description (`agx telegram setup`, and whenever it starts).
- tests/test_mcp.py (a real stdio server written in the test).

### Fixed
- Remote control on Telegram could drop the final answer: Telegram's rate limit (429) was treated as a failure. Bot API calls now wait as long as Telegram asks and try again, a failed event no longer stops the chat's follower, and problems are written to state/telegram/telegram.log.
- Questions on the phone show commands and diffs as code blocks (underscores and indentation were lost as plain text).
- From agy's review of remote control: a batch of events that failed to send (the dashboard restarting) was lost, it now goes back to the front and is retried; after a dashboard restart the terminal could open two new sessions from two threads and lose the phone's messages, it now opens exactly one; closing remote control could open a leftover session; a reply that was not a JSON object stopped the terminal from hearing the phone; a slow Telegram call held up every session's updates; two threads could give one chat two followers.

## [0.12.0] - 2026-10-18

### Added
- A real browser for the assistant (browser.py, docs/BROWSER.md): Chromium driven through Playwright. It opens pages (JavaScript apps too), reads them, clicks, types, picks from lists, ticks boxes, presses keys, scrolls, goes back, uses tabs and takes screenshots. Each step returns the page's text and a numbered list of what can be clicked or typed into, with what is on screen first; after an action it waits until the page stops changing. One shared Chromium with its own profile in `~/.agx/browser` serves the terminal, the web app, Telegram and routines.
- Browser safety: reading needs no OK, the first click or typing on a site asks (once, always for that site in the chat, or no) in the terminal, the web chat (a Yes / Always / No card) and Telegram (buttons); it never types passwords (sign in yourself with `agx browser show`); it stays off localhost, the LAN, the tailnet and AGX's own dashboard (`AGX_BROWSER_LOCAL=1` allows local pages for testing a web app); the assistant is told to ask before spending money or posting; tests, quizzes and graded forms are read-only.
- `agx browser [status] | show | hide | open <url> | shot [--full] | close` and `/browser` in agx.
- Remote control (rc.py, docs/REMOTE.md): `agx rc` or `/rc` hands a running terminal session to your phone. Every step, answer and question goes to Telegram and the web app's new **Remote** page; questions (commands, edits, browser steps) come with Yes / Always / No and the first answer, terminal or phone, wins; what you send from the phone is agx's next message; Stop stops a reply.
- Telegram: follows sessions on remote control in one live progress message, with question buttons; `/rc`, `/detach`, `/shot`; the phone assistant can use the browser and asks with buttons before acting.
- Routines ask your phone (Telegram buttons) before clicking or typing in the browser; without Telegram they only read.
- Your own search engine: `agx search setup` runs SearXNG in Docker on 127.0.0.1:8888 and uses it for web search, so search works with no key (no longer Wikipedia only). `agx search status`, `/search setup`.
- Release automation: `scripts/release.sh X.Y.Z` (checks the changelog, sets the version, runs the tests, tags), a release workflow that publishes a GitHub release from the changelog when a tag is pushed, Dependabot for GitHub Actions, and a CI check that the changelog covers the current version. CI runs the browser tests on the runner's Chrome.
- tests/test_browser.py (including a real Chromium run against a local page), tests/test_rc.py, tests/test_tgbot_rc.py, tests/test_release.py.

### Changed
- The web chat runs the assistant on a thread so a browser step can wait for your answer, and allows 24 tool steps per message (was 8).

### Fixed
- When a model wrote a tool call as text on its last allowed step, the raw markup was shown as the answer; it now says it stopped at the step limit.
- Numbered lists with blank lines between the items showed as 1. 1. 1. in the web app.

## [0.11.0] - 2026-10-17

### Added
- Watchers (watchers.py): the assistant acts when files appear or change in a folder you choose, e.g. "say what each new PDF in ~/Downloads is". `agx watch add <name> <folder> "task" [--new|--change|--any] [--glob]`, `agx watchers`, `agx watch on|off|delete|log`. The dashboard service polls; only later changes fire, half-downloaded files wait, one run per 45 s at most. Read-only (no file writes, no commands), home folders only; each run is a report and a desktop notification.
- tests/test_watchers.py.

### Fixed
- The crew project page was squeezed into a narrow column with an empty area beside it: the new Projects page reused the class names `pgrid` and `pcard`, and its rules overrode the crew page's. The Projects page now has its own names.
- Searching code (`search_files`) gave ripgrep no path when searching the whole folder, so whenever stdin was not a terminal (the dashboard service, a pipe, a test runner) it searched stdin instead: nothing found, or a 60-second hang. It now always gets the path and no stdin. This was the "occasional" slow test failure.

## [0.10.0] - 2026-10-17

### Added
- Compare models: ask several free models the same prompt at once and read the answers side by side. A **Compare models** page in the web app (auto-picks a mix of different responsive models, or pick up to four by name; each column streams on its own), and `agx compare "prompt"` in the terminal.
- Each compare column falls through to another of its provider's models if the first hangs and reports which model actually answered; failures show a short reason (out of credits, rate limited, timed out) instead of a raw error.
- tests/test_compare.py.

## [0.9.0] - 2026-10-16

### Added
- Telegram (tgbot.py, docs/TELEGRAM.md): text your AGX from your phone. `agx telegram setup <token>`, `pair` (a one-time six-digit code), `status`, `unpair`, `run`. The dashboard service answers paired chats only, by long polling; strangers get one line that the bot is private. From a phone the assistant has its safe tools (web, pages, memory, skills, past chats, helpers, checklist) and never writes files or runs commands. `/img`, photos with a question, `/routines`, `/run`, `/new`, `/stop`. Replies are Telegram HTML (tgformat.py), split to fit.
- `search_chats`: the assistant searches your earlier chats (terminal, web, phone) to recall what was said or decided.
- `delegate`: up to three helper agents work on separate parts of a task in parallel, each with a fresh context and read-only tools, and report back.
- `make_skill`: the assistant saves a method it worked out as a new skill in `~/.agx/skills` (never over a built-in one), usable as `/name` next time.
- The web chat gets search_chats, delegate, make_skill and the checklist too; phone chats show with their own icon in the sidebar.
- tests/test_agents.py and tests/test_tgformat.py.

## [0.8.0] - 2026-10-16

### Added
- Modes for the coding agent: Shift+Tab (or `/mode`) switches ask (asks before each edit and command), auto (edits without asking and shows each diff, still asks before commands) and plan (read-only tools, ends with a numbered plan). The mode shows on the input box.
- A checklist tool (`todo`): the assistant writes one for tasks with three or more steps and ticks items off; the terminal shows a single live copy, `/todo` shows it, and it is saved with the chat.
- A repo map (`repomap.py`, the `repo_map` tool and `/map`): each source file with its classes, functions and methods, for 20+ languages, respecting .gitignore.
- Checks after every write and edit (`checks.py`): Python, JSON, TOML, YAML, HTML, shell and JavaScript syntax; a failed check is sent back to the assistant and shown in amber.
- `@path` in a message pulls that file in (with completion), only from inside the working folder.
- `agx exec "task"` for scripts and CI: read-only by default, `--auto` edits files, `--yes` also runs commands, `--plan`, `--json`, the task can come on stdin.
- tests/test_coding_agent.py (the loop with a scripted model), tests/test_checks.py and tests/test_repomap.py.

### Changed
- The terminal assistant may take up to 40 tool steps per message (`AGX_STEPS`), was 8; on the last step it reports what is done and what is left instead of stopping with an error.
- Each message tells the assistant which tools it used earlier in the chat, so it no longer forgets what it read, changed and ran.
- On long runs the oldest tool output is shortened first so the conversation fits the model (`AGX_CONTEXT_CHARS`).
- An edit whose quoted text is off only by indentation or spaces at line ends still applies when it matches exactly one place, re-indented to fit.
- `agx -c` carries on in the last chat's project, with its checklist.

## [0.7.0] - 2026-10-16

### Added
- Projects in the web app: a Projects page of cards (goal, chats, notes, files) and a page for each project with its goal (editable), an "ask about this project" box, its chats, a notes timeline you can add to, its files (open one to read it) and its routines. The same projects `agx project` opens.
- Chats inside a project from the web: the assistant gets the project's goal, notes and file list, can read and search the project's own folder, and keeps its notes. The chat is tagged with the project in the sidebar and on the project page.
- Routines in the web app: each routine with an on/off switch, its schedule, next and last run, Run now, its reports (rendered, newest first), edit and delete; a form that reads the schedule as you type ("Mon, Thu at 19:00 · first run Mon 19 Oct 19:00") or says what is wrong with it; starter ideas when there are none.
- Ctrl+K in the web app (or the search button in the sidebar) jumps to any page, project, routine, crew repo or chat as you type.
- The terminal home card lists /project and /routine, and your projects.
- tests/test_workspace_web.py: the web app's project and routine actions, and project chats.

### Changed
- The sidebar's crew list is now "Crew repos", so the crew's git repos and your projects are not confused.
- `/projects` and `/routines` in the terminal are aligned tables that never wrap; the project card shows how long ago each note was written.

### Fixed
- The terminal status bar no longer runs into the key hints when a project is open in a narrow window; hints drop off from the end instead.
- The terminal header and status bar show the project's name instead of its folder name.
- An open dialog in the web app closes when you go to another page.

## [0.6.0] - 2026-10-16

### Added
- The assistant is now a coding agent: search_files (ripgrep, with a pure-Python fallback) and find_files to search the codebase; read_file by line range; edit_file for small changes shown as a diff you approve; run_command to run tests, builds and git (each approved); and it reads a project's AGENTS.md / AGX.md / CLAUDE.md.
- /undo takes back the assistant's last file change (/undo list shows recent ones); every change is backed up first.
- Approving a command with "a" allows that one program for the rest of the chat.

### Changed
- Routines never run shell commands (nobody is there to approve), only the other tools.

## [0.5.0] - 2026-10-15

### Added
- Routines (routines.py): work the assistant does on its own on a schedule written in plain words ("every day at 8am", "weekdays at 9:30", "every 2 hours", "manual"). The dashboard service runs them, catching up once on a run missed while the machine was off; each run is saved as a Markdown report, adds a note to its project and sends a desktop notification. `agx routine add | run | log | on | off | delete`, `agx routines`, `/routines`, `/routine`.
- Reading public Google Forms: a form link becomes numbered questions with lettered options, so `/mcq <link>` works through them.
- `install.sh` runs straight from a URL (`curl … | bash`), with `AGX_HOME`, `AGX_REPO` and `AGX_NO_SERVICE`.
- docs/ROUTINES.md; a Why AGX section and a roadmap in the README.

### Fixed
- On its last step the assistant no longer runs a tool call it wrote as text; it answers instead.

## [0.4.0] - 2026-10-15

### Added
- agx opens full screen (agxtui.py): the conversation scrolls inside the app with the mouse wheel, PgUp/PgDn, ctrl+home and ctrl+end; the input box is pinned at the bottom with the spinner above it; resizing or switching tabs redraws the whole screen.
- A home screen with the AGX logo at the top left that jumps in and bobs in a wave, repeating every six seconds while the screen is empty, and a full-width card with commands, ready providers and recent chats.
- A one-line header that keeps ✕ AGX at the top left once the logo scrolls away.
- Messages typed while a reply is coming are queued; Esc stops a reply and puts queued messages back in the input box.
- y/n/a approval for code the assistant wants to run, inside the app, with the code shown in its reply.
- Full-resolution pictures inside the app in kitty (Unicode placeholders), half blocks elsewhere.
- `agx --inline` (or AGX_INLINE=1) for the older inline prompt, and `agx --version`.
- The assistant can create files and folders (write_file, make_dir) inside the working folder, after you approve each one; paths that lead outside are refused.
- Projects: a goal, notes, a folder of files and chats kept together; opening one carries on its latest chat and tells the assistant where things stand (`agx project <name>`, `agx projects`, `/project`, `/goal`, `/note`, `-p`).
- The mcq skill (multiple-choice questions with reasoning and an answer key) and the project skill.
- Mouse selection in the full-screen app: drag to select and copy, double-click for a word, triple-click for a line; copied text leaves out the reply and code gutters.
- Tests for the full-screen app (tests/test_agxtui.py).

### Changed
- Replies render at the full width of the window; code blocks have no background box, so nothing turns into stripes when a window narrows.
- In the inline prompt, finished paragraphs, code lines and list items go into the scrollback as they complete and only the unfinished part is redrawn, in synchronized frames.
- True colour where the terminal supports it (prompt_toolkit assumed 256 colours).

### Fixed
- The spinner was cut off and text jumped while long replies streamed, and the whole reply was printed again at the end.
- The logo animation never played in full screen.
- Tool calls that a model writes as text (`<tool_call> <function=…>`) are run instead of shown.
- Races between the worker thread and the screen (captured output, /new and /load, a pending question when the app closes).

## [0.3.0] - 2026-10-15

### Added
- An assistant with tools on Auto (agent.py): web search (Tavily, Brave, SearXNG, or Wikipedia's open API with no key), reading public pages, listing and reading files in the working folder (PDFs via pdftotext), long-term memory and skills.
- A code sandbox built on bubblewrap (no network, no home folder, read-only system, a throwaway folder, 60 s compile and 20 s run limits) for Python, JavaScript, Bash, C, C++, Java, Go and Rust.
- Artifacts: every code block in an answer is saved; /artifacts, /run, /show and /write in agx, and a Run button in the web app.
- 26 skills in skills/, each loadable by the assistant and usable as a slash command in agx and the web app; your own in ~/.agx/skills.
- Long-term memory with /memory, /remember and /forget, and a Memory list in the web app.
- Conversations saved in state/chats and shared by agx and the web app.
- Tool steps and sources shown under web answers; Mermaid blocks drawn as diagrams; a / menu of skills.
- The agx/agent model in the API, and the shell commands agx search, agx sandbox, agx key, agx memory and agx skills.
- docs/ASSISTANT.md, docs/MODELS.md, docs/FAQ.md, a code of conduct, issue forms and a pull request template.

### Changed
- agx asks before running code (Y/n/always) and shows the program's output under the tool line.

### Fixed
- Bracketed URL citations from some models now become links, and links keep parentheses in their address.
- A late repaint no longer replaces a finished answer's diagram with its code.

## [0.2.0] - 2026-10-15

### Added
- OpenCode Zen free model provider integration via the opencode CLI with no API key required.
- Module images.py supporting FLUX.2 klein on NVIDIA NIM, Pollinations, and Hugging Face FLUX.1 schnell with automatic fallback.
- In-dashboard image generation and remixing through images.py.
- Module api.py providing an OpenAI-compatible HTTP API for chat completions, image generation, image remixing, and model listings.
- API endpoints served under /v1 and generated gallery images served under /media.
- Terminal client agx.py supporting interactive chat, inline images, vision inspection, and crew commands.
- Shell launcher script agx to run agx.py using the system Python.
- Dedicated Images and API views, Chat/Image mode switch, and image lightbox modal in the web dashboard.
- In-chat image rendering, persistent media gallery grid, image lightbox viewer, and API reference documentation page.
- Terminal UI library agxui.py providing an animated ASCII logo, shimmer spinner, and bordered input box.
- Web dashboard boot screen animation, blue X branding indicator, and jump-to-newest message scroll button.
- Stop generation, retry response, and prompt edit controls, thinking status line, and fuller Markdown rendering in the web chat.
- Installation script install.sh to link agx to ~/.local/bin and configure the dashboard as a systemd user service.
- Offline test suite covering model routing, the /v1 API, image generation, and the terminal client.
- Continuous integration running the tests and syntax checks on Python 3.10, 3.12 and 3.13.
- Tests for the fixes from a code review with Antigravity.
- Documentation: an API reference, a terminal guide, an architecture guide, SECURITY.md and CONTRIBUTING.md.
- Runnable API examples in Python, Node and curl under examples/.
- A README rewritten around the terminal, the web app and the API, with a banner, a terminal GIF and screenshots.
- The MIT license.

### Changed
- Route chat requests to models that begin answering quickly with lower time-to-first-token.
- Update agx terminal client to use the new welcome card, streaming live replies, and bordered input box.
- Brighten keyboard shortcuts in the agx hint bar and add AGX_ANIM_SPEED to allow slow intro recording.
- Show quick-pick model selections for Small, Big, and Vision tiers in the dashboard.
- Refine interface styling for image mode, the image gallery, lightbox modal, and the API documentation page.
- Update visual styles for the boot screen, thinking indicator line, stop button, and Markdown tables.
- Display 'Install opencode' and 'About it' guidance for providers requiring no API key.
- Update default system prompt to request models to fence code blocks with explicit language tags.
- Update HOWTO.md to document the agx terminal client, image generation mode, and the /v1 API page.

### Fixed
- Stop agx from leaving a second input box behind when the terminal window resizes.
- Keep the agx input box at full terminal width while the slash command menu is open.
- Prevent Markdown table cells from breaking words apart during line wrapping.
- Render Markdown escape sequences like \* as plain literal characters.
- Keep gallery captions compact on touch screens so image thumbnails remain visible.
- Close image gallery metadata sidecar files after reading them to avoid descriptor leaks.
- Close state files after reading them to avoid descriptor leaks.

### Security
- Fetch image URLs only from public addresses, checking every redirect hop, and decode and check data: images (server-side request forgery).
- Run each opencode chat reply in its own empty folder with shell, edit and web tools denied, and kill its whole process group on a timeout.

## [0.1.0] - 2026-10-11

### Added
- Autonomous agent coordination running Claude Code and Antigravity (agy) workers on systemd timers.
- Three-round planning meetings where agents propose, challenge using real code, and agree on task lists.
- Per-project memory scoped in .agent-team/ with PLAN.md, PROGRESS.md, and persistent Neo4j graph memory.
- Graphify AST code graphs mapping call dependencies, hub functions, and codebase communities.
- Chat-first web dashboard providing project controls, worker feeds, and private free-model chat.
- Models and keys configuration panel supporting local Ollama and free cloud providers.
- Remote access over Tailscale HTTPS via tailnet.sh with token authentication and host header validation.
