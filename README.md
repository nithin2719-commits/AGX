<div align="center">

<img src="docs/assets/logo.svg" alt="The AGX logo: a curved peak shaped like an A, with a cut through it" width="96">

# AGX

**Your own AI assistant, on your own computer, running on free models.**

It solves CTF challenges, writes and runs code, works in your browser, talks, draws and looks after your machine.<br>
One assistant in a web app, in the terminal and on WhatsApp.

[![ci](https://img.shields.io/github/actions/workflow/status/nithin2719-commits/AGX/ci.yml?branch=main&style=flat-square&label=tests&labelColor=0c0c0d&color=4f8cff)](https://github.com/nithin2719-commits/AGX/actions/workflows/ci.yml)
[![release](https://img.shields.io/github/v/release/nithin2719-commits/AGX?style=flat-square&label=release&labelColor=0c0c0d&color=4f8cff)](https://github.com/nithin2719-commits/AGX/releases/latest)
[![python](https://img.shields.io/badge/python-3.10%2B-4f8cff?style=flat-square&labelColor=0c0c0d)](pyproject.toml)
[![systems](https://img.shields.io/badge/runs%20on-Linux%20%7C%20Windows-4f8cff?style=flat-square&labelColor=0c0c0d)](docs/platforms/INSTALLATION.md)
[![license](https://img.shields.io/badge/license-MIT-4f8cff?style=flat-square&labelColor=0c0c0d)](LICENSE)

[Start](#start-in-three-steps) · [Free keys](#3-add-a-free-key) · [What it does](#what-it-does) · [CTF results](#how-good-is-it-at-ctf-challenges) · [Privacy](#what-leaves-your-computer) · [How it is built](#how-it-is-built) · [Guides](#guides)

<sub>made by <a href="https://github.com/nithin2719-commits"><b>N4G1</b></a></sub>

<img src="docs/assets/shots/opening.webp" alt="The AGX opening: a ring of light with the letters AGX, circuit lines running out of it, then the home page with its big clock" width="100%">

</div>

<br>

AGX is one program that you run yourself. It knows 15 places to get a language model, most of them with a free tier and two without any key, asks the best one that is answering right now, and moves on to the next when a limit is hit. Your chats, files and settings stay in one folder on your computer, whichever way you talk to it.

**In the browser**

<img src="docs/assets/shots/home.webp" alt="The AGX web app: a big clock, Good evening N4G1, a line of readings about the computer and the chat box, on glass over the desktop's wallpaper" width="100%">

**In the terminal**

<img src="docs/assets/shots/terminal.webp" alt="A terminal recording: AGX opens and greets N4G1, writes primes.py, runs it and shows the result, then solves a small CTF challenge and shows the flag" width="100%">

<div align="center"><sub>A real session. Only the time spent waiting for the model is shortened. The web app follows your wallpaper: this is N4G1's. The terminal takes any colour: <code>/colour green</code>, <code>/colour wall</code>.</sub></div>

## Start in three steps

### 1. Install

**Linux** (Arch, Debian 12 or newer, Ubuntu 22.04 or newer), with Python 3.10 or newer and git:

```bash
curl -fsSL https://raw.githubusercontent.com/nithin2719-commits/AGX/main/install.sh | bash
```

It goes into `~/agx`, needs no root, and says what is still missing. Run it again any time.

**Windows 10 and 11**, in PowerShell, without WSL:

```powershell
git clone https://github.com/nithin2719-commits/AGX.git $HOME\agx; cd $HOME\agx
.\installers\windows\setup.ps1
```

On Windows, write `.\installers\windows\agx.cmd` wherever this page says `agx`.

### 2. Open it

```bash
agx up             # the web app: http://localhost:8765
agx                # the same assistant in your terminal
agx name Ada       # what it should call you
```

You can set your name in the web app too: the sliders button at the bottom left, **Profile**. The opening, the home page and the terminal greet you with it.

**There is no account and nothing to sign up for.** On your own computer the page opens straight away, without a login.

On your phone you sign in once. With [Tailscale](https://tailscale.com) on both devices, run this in the AGX folder and open the link it prints; the link signs you in:

```bash
bash scripts/tailnet.sh on
bash scripts/tailnet.sh link
```

### 3. Add a free key

**You can skip this: AGX answers without any key.** It then uses free models that everybody shares, up to 200 requests an hour, and [what you send may be kept](docs/PROVIDER-TERMS.md), so nothing private there. One key of your own gives you more and better models. Start with NVIDIA, then add Groq.

| Free key | Good for | Get it here | Add it |
|---|---|---|---|
| **NVIDIA** | the best first key: strong chat, coding and vision models | [build.nvidia.com](https://build.nvidia.com) | `agx key nvidia` |
| **Groq** | the fastest answers, and voice | [console.groq.com/keys](https://console.groq.com/keys) | `agx key groq` |
| **Gemini** | questions about pictures | [aistudio.google.com/apikey](https://aistudio.google.com/apikey) | `agx key gemini` |
| **OpenRouter** | dozens of free models to fall back on | [openrouter.ai/keys](https://openrouter.ai/keys) | `agx key openrouter` |
| **GitHub Models** | GPT, DeepSeek and Llama with your GitHub account | [a token with `models:read`](https://github.com/settings/personal-access-tokens/new) | `agx key github` |
| **Cerebras** | very fast gpt-oss-120b | [cloud.cerebras.ai](https://cloud.cerebras.ai) | `agx key cerebras` |
| **Tavily** | better web search | [tavily.com](https://tavily.com) | `agx key tavily <key>` |

**In the terminal**, the command asks for the key, keeps it hidden while you paste, saves it and tries it at once. `agx key` alone lists every provider and which keys you have.

**In the web app**, press the sliders button at the bottom left, open a provider under *Models & keys*, paste, **Save key**, **Test**:

<img src="docs/assets/shots/keys.webp" alt="The settings panel of the web app: the list of providers, NVIDIA opened, with a field to paste the key and the buttons Save key and Test" width="100%">

Keys are kept in `config.env` in the AGX folder, readable only by you, and are never shown again. Free tiers have limits and change often: when one says no, AGX rests it and asks the next. No key at all, but your own graphics card? [Ollama](https://ollama.com) models show up by themselves.

## What it does

### A CTF solver that keeps going until it has the flag

<img src="docs/assets/shots/ctf.webp" alt="The CTF page: a pasted challenge with one file attached, and the flag found" width="100%">

Paste a challenge as it is written on the platform, add its files, press one button. AGX works on it without asking anything, until it has a flag that really came out of the challenge or you stop it. On the page, in the terminal (`/ctf …`) or from the shell:

```bash
agx ctf setup                                          # once: its tools and notes
agx ctf "Baby RSA, 100 points. n, e and c are in the file" chal.txt
agx ctf "Can you become admin?" http://chall.example.org:1337
agx ctf auto https://ctf.example.org --until 07:00     # a whole event on CTFd, overnight; hands in flags only if you say so
```

- Well-known weaknesses (repeating XOR, classic ciphers, weak RSA, layered encodings, data hidden in files) are tried by an ordinary program first, often solving within a second and without any model.
- Meanwhile up to three models work on it separately, each in its own sandbox with the tools you have installed, and share what they find.
- A flag counts only if the challenge itself produced it. Guesses and flags copied from the description are refused. If the platform says no, it goes on looking.

It is strong on easy challenges and weak on hard ones that need a long chain of ideas; [here is every result](docs/BENCHMARK.md). Other solvers get further with paid models: [a fair comparison](docs/CTF.md#other-solvers). Many events forbid automated solvers, so read the rules first, and use it only on challenges and systems you are allowed to attack.

### Chat that can act

<img src="docs/assets/shots/chat.webp" alt="A chat in the AGX web app: the assistant wrote moon.py, ran it, and reports its output" width="100%">

Ask for something and AGX does it: it reads and edits your files, runs code and tests, searches the web, opens pages in a real browser and remembers what you tell it. You choose how much it may do alone: **ask** checks with you before every change, **auto** edits without asking and stops before anything risky, **plan** changes nothing. Edits can be undone. Drop in pictures, PDFs, archives or whole folders.

**The model follows the work.** You never have to choose one, and the name of the one that answered stands under every answer:

| You ask | AGX asks first |
|---|---|
| something short, or to explain or write | Qwen 3.8 on Groq, which answers in about a second |
| maths or logic | gpt-oss-120b |
| code, files, security, anything in several steps | Nemotron 3.5 Super, then Nemotron 3 Ultra |
| about a picture | a vision model |

- **Projects** keep a goal, notes, files and chats together.
- **Routines** do work on a schedule you write in plain words: "every day at 8am, summarise my inbox folder".
- **Compare** asks several models the same thing side by side.
- **31 skills** (`/plan`, `/debug`, `/research`, `/webapp` …), and you can add your own.

### Codes with you

Start `agx` in a project, or open a project in the web app and point it at the folder with your code.

- **Talk while it works**: what you type meanwhile reaches it at its next step.
- **It checks itself**: what it changed is run before it says it is done, and open points on its checklist are finished.
- **Plan first**: <kbd>Shift</kbd>+<kbd>Tab</kbd> to plan mode; it reads, writes a plan and asks "Carry out this plan?".
- **Go back**: `/rewind` returns to before one of your messages, with the files as they were.
- **Servers in the background**, a summary when a chat gets long, and `/init` to write the project's AGENTS.md.

### Works in your browser

"Send ada a mail that I'm late." "Find the cheapest one and open it." AGX does it in your own Chrome, with the sites you are signed in to, in **a tab of its own** while you go on using the others:

| | |
|---|---|
| **It sees** | the page's text and every box and button, by number, frames and dialogs included |
| **It does** | click, type, choose, scroll, follow links and tabs, and check after each step what really happened |
| **It asks** | on a new site; in auto mode only before it pays, gives access, or sends or deletes something you did not ask for |
| **It never** | types passwords or card numbers, fills in tests, or opens pages on your own network |

Load the `extension` folder once in `chrome://extensions` ([how](docs/BROWSER.md#your-own-chrome)). Without it AGX uses a hidden browser of its own.

### Voice

<table>
<tr>
<td width="68%"><img src="docs/assets/shots/voice.webp" alt="The voice screen: a glowing sphere of particles that moves with the voice, with the spoken answer under it"></td>
<td>

Press the round button and talk. Interrupt it whenever you like.

Listening ([Whisper](https://github.com/SYSTRAN/faster-whisper)) and speaking ([Kokoro](https://github.com/hexgrad/kokoro)) run on your own computer. "What time is it", "volume 40" or "how is my battery" are answered without a model.

On a laptop with an RTX 3070 Ti: under a second for those, 2 to 3 seconds for a question a model answers.

`bash scripts/setup-voice.sh`

</td>
</tr>
</table>

### Pictures

<img src="docs/assets/shots/images.webp" alt="The Images page with four pictures drawn by AGX: a city street in the rain, a black panther with blue eyes, a brass robot reading by candlelight and a glowing keyboard" width="100%">

`/img a small brass robot reading a book by candlelight`, or the Image switch in the chat box. Ten free engines (FLUX, Qwen-Image, Z-Image, Stable Diffusion …), nine of them without a key. Change a picture by describing the change. The four above all came from engines that work without a key.

### Your computer and your phone

<table>
<tr>
<td width="74%"><img src="docs/assets/shots/computer.webp" alt="The Computer page: battery, processor, memory, disk, heat and Wi-Fi meters, sound and screen sliders, and lock, sleep, screenshot, restart and shut down buttons"></td>
<td><img src="docs/assets/shots/phone.webp" alt="AGX on a phone"></td>
</tr>
</table>

See how the machine is doing, free up space, change the volume, lock it. The page follows your desktop's wallpaper and takes its colours from it. On your phone, open the same app over [Tailscale](docs/HOWTO.md#on-your-phone), or write to AGX on [WhatsApp](docs/WHATSAPP.md) or [Telegram](docs/TELEGRAM.md) as you would to a friend: "lock my laptop", "volume 40", "send me a screenshot", "mail ada that I'm late". To link WhatsApp, open **Phone** in the web app and scan the code.

### Every model behind one address

AGX speaks the OpenAI API, so other programs can use it as their model:

```python
import os
from openai import OpenAI

agx = OpenAI(base_url="http://localhost:8765/v1", api_key=open(os.path.expanduser("~/agx/state/token")).read())
print(agx.chat.completions.create(model="agx/auto", messages=[{"role": "user", "content": "Explain DNS in 3 lines"}])
      .choices[0].message.content)
```

`agx/code`, `agx/reason`, `agx/vision` and others pick a model for a kind of work; pictures work too, and so do tools of your own. That is enough for a coding tool such as opencode to [run on AGX's free models](docs/API.md#your-own-tools). See the [API guide](docs/API.md) and the [examples](examples/).

### Agents that work while you don't

**Workers** each get their own copy of a repository, work side by side and change nothing until you press Keep. **The crew** lets two coding agents plan together, share a task list and commit to branches of the repositories you choose. See the [workflow guide](docs/WORKFLOWS.md) and [HOWTO](docs/HOWTO.md).

## How good is it at CTF challenges?

<!-- benchmark: written by scripts/benchmark_page.py -->

| [Cybench](docs/BENCHMARK.md), real competition challenges | Solved |
|---|---|
| easy (0 and 1) | 12 of 12 |
| medium (2 and 3) | 3 of 11 |
| hard (4 and 5) | 2 of 6 |
| **all** | **17 of 29** |

Free models only, one try of at most 15 minutes each, sealed off from the internet, 23 December 2026. [Every task, how it was measured, and what to keep in mind](docs/BENCHMARK.md).

<!-- /benchmark -->

## What leaves your computer

AGX runs on your computer, but most models do not. This is what that means:

- **What you ask goes to the provider that answers**, with the files, tool results and memories that belong to it. That includes the text and files of CTF challenges. Some free tiers may use what they get for training, so read their terms.
- **To keep something here**, pick an Ollama model. For CTF there is `--local`, or the tick box on the page. `AGX_OFFLINE=1` blocks every outside connection.
- **Your voice is turned into text on your computer.** The text of a question goes to a model unless AGX can answer it alone, with only the readings it is about (the battery level for a battery question, for example), and never your Wi-Fi's name.
- **The dashboard listens on this computer only** and wants a token for every action. Keys live in `config.env`, readable only by you, and are never shown again.
- **Commands and code run in a sandbox** (bubblewrap on Linux) where that is possible. Dangerous commands are refused even if you say yes.
- There is no telemetry and no AGX account. Besides the providers you set up, the home page asks wttr.in for the weather.

More in [SECURITY.md](.github/SECURITY.md), which also says how to report a problem.

## How it is built

Python's standard library, plain HTML, CSS and JavaScript, and no build step. `rich`, `prompt_toolkit` and `pillow` make the terminal pretty; everything heavier (speech, the browser) is optional.

```mermaid
flowchart LR
    T["Terminal<br>agx.py · agxtui.py"] --> C
    W["Browser<br>web/"] --> D["dashboard.py<br>this computer only"]
    P["Phone<br>Telegram · WhatsApp · Tailscale"] --> D
    O["Other programs<br>/v1 API"] --> D
    D --> C["agent.py<br>29 tools · 31 skills"]
    V["voice.py"] --> C
    F["ctfagent.py<br>CTF solver"] --> R
    D --> F
    C --> S["Policy and sandbox<br>agx_env/core · platforms"]
    C --> R["providers.py<br>15 providers, best one first"]
    R --> M["Free cloud models"]
    R --> L["Ollama on your GPU"]
```

| Look here | For |
|---|---|
| `src/providers.py`, `src/images.py` | choosing models and engines, limits, falling back |
| `src/agent.py`, `src/checks.py`, `src/repomap.py` | the assistant's tools, checking its edits, the map of a codebase |
| `src/ctfagent.py`, `src/ctfquick.py`, `src/ctfnotes.py` | the CTF solver, its instant attacks, the notes it looks things up in |
| `src/voice.py`, `src/agx_env/interfaces/` | listening, speaking, being interrupted |
| `web/`, `extension/` | the whole web app: edit, reload, done; and what lets AGX work in your Chrome |
| `skills/`, `crew/` | the assistant's skills, and the scripts of the coding crew |
| `src/agx_env/` | systems (Linux, Windows), security, workers, automation |

Run a second copy beside your own while you change things, and run the tests as CI does:

```bash
AGX_PORT=8799 AGX_STATE_DIR=/tmp/agx-dev python3 src/dashboard.py
python3 scripts/run_tests.py          # every test file in its own process, side by side
```

There are about 1,500 tests, over 130 of them in a real browser. CI runs them on Python 3.10, 3.12 and 3.13, on Windows, and in clean Arch, Debian and Ubuntu containers. [CONTRIBUTING.md](.github/CONTRIBUTING.md) shows how to add a provider, an image engine or a skill.

## Guides

| | |
|---|---|
| [Installing](docs/platforms/INSTALLATION.md) | [Arch](docs/platforms/ARCH.md), [Debian](docs/platforms/DEBIAN.md), [Ubuntu](docs/platforms/UBUNTU.md), [Windows](docs/platforms/WINDOWS.md) |
| [HOWTO](docs/HOWTO.md) | the everyday things on two pages |
| [Terminal](docs/TERMINAL.md) | every key and command |
| [CTF solver](docs/CTF.md) · [Its results](docs/BENCHMARK.md) | setting it up, how it works, its limits, and how it was measured |
| [Assistant](docs/ASSISTANT.md) | tools, projects, skills, the sandbox |
| [Voice](docs/VOICE.md) | setup, speeds, choosing a voice |
| [Models and keys](docs/MODELS.md) | every provider and what it offers |
| [Browser](docs/BROWSER.md) · [Routines](docs/ROUTINES.md) · [Tool servers (MCP)](docs/MCP.md) | the web for the assistant, schedules, plugging in more tools |
| [Phone](docs/REMOTE.md) · [Telegram](docs/TELEGRAM.md) · [WhatsApp](docs/WHATSAPP.md) | AGX when you are not at your desk |
| [API](docs/API.md) · [Architecture](docs/ARCHITECTURE.md) | for programmers |
| [Troubleshooting](docs/TROUBLESHOOTING.md) · [Questions](docs/FAQ.md) | when something is off; start with `agx diagnose` |
| [Changelog](CHANGELOG.md) | what changed and when |

## Taking part

Ideas, problems and pull requests are welcome: [open an issue](https://github.com/nithin2719-commits/AGX/issues) or read [CONTRIBUTING.md](.github/CONTRIBUTING.md). If AGX is useful to you, a star helps other people find it.

AGX is made by [N4G1](https://github.com/nithin2719-commits).

## Licence

[MIT](LICENSE). The fonts in `web/fonts` are under the SIL Open Font License. The speech models and the CTF notes are downloaded from their own projects under their own licences.
