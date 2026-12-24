# AGX on WhatsApp

Text your AGX from your own WhatsApp, wherever you are, like messaging a person.
AGX links to your WhatsApp as a **device** — the same "Linked devices" feature
you use for WhatsApp Web — so your machine just needs to be on and online; no
public address, port forwarding or webhook. The dashboard service answers.

Your command channel is your own **"message yourself"** chat: the chat with your
own name, labelled *You* / *(You)* in WhatsApp. AGX only ever answers that chat
(and any extra chat you pair with a code). It never touches your real
conversations with other people — those are ignored completely.

> **Unofficial, so use it lightly.** This uses the WhatsApp multi-device
> protocol through [Baileys](https://github.com/WhiskeySockets/Baileys), not an
> official API. For personal use from your own account it is fine, but it is
> against WhatsApp's terms, so keep the traffic human-sized. If you want the
> official route instead, that is the WhatsApp Business Cloud API (a Meta app and
> a public webhook) — AGX does not use it.

## Set it up (a few minutes)

On your machine:

```bash
agx whatsapp setup        # installs the small Node helper (npm install in wa/) — needs git + network
agx whatsapp pair         # prints a QR in the terminal
```

Open WhatsApp on your phone → **Settings → Linked devices → Link a device** and
scan the QR. The terminal says `✓ linked`, and the service starts answering on
its own (start it with `agx up` if it is not running).

**Or link from the web app:** open **Phone** in the sidebar and press **Link
WhatsApp**. The QR appears on the page (it refreshes by itself); scan it the same
way and the page turns green. The Phone page also has the commands and alerts
switches and shows the Telegram bot.

Open your own "message yourself" chat and text it. That chat now talks to your
AGX.

`agx whatsapp status` shows whether it is linked and whether commands are on.
`agx whatsapp logout` unlinks the device (it also disappears from Linked devices
on your phone). Your "message yourself" chat is authorised the moment you link —
no code needed.

### Pairing an extra chat (optional)

The self chat is enough for most people. If you want AGX to also answer a
*different* chat — another number that messages your WhatsApp, for instance —
generate a code and send it from that chat:

```bash
agx whatsapp code         # must be linked; prints a six-digit code, good for 10 minutes
```

Message that code from the other chat within ten minutes and AGX replies
`Paired ✓`. `agx whatsapp unpair [jid]` removes extra chats (the linked device
itself is removed with `logout`).

## Who it answers

Only your "message yourself" chat and chats you explicitly paired. Anyone else
who messages your WhatsApp gets **no reply at all** — AGX never speaks in your
normal conversations, and a message from a stranger never reaches the assistant
or your machine. A pairing code works once and expires after ten minutes.

## What it can do from WhatsApp

The assistant gets its safe tools: web search and reading pages, memory, skills,
searching your past chats, helper agents for multi-part research, its checklist,
saving new skills, and AGX's [browser](BROWSER.md) on your computer. It reads
pages freely; before it clicks or types on a site it asks you — reply *yes* /
*always* / *no* (*always*: that site, for this chat). With auto-run on (below) it
does not ask: "send ada@example.com a mail that I'm late" is your yes to pressing
Send. Only paying, handing out access, and sending or deleting something you did
not ask for still wait for your *yes*. The WhatsApp assistant does
**not** write or edit files; for that, start the work in `agx` and follow it with
[remote control](REMOTE.md).

### Running commands from WhatsApp (off until you turn it on)

To ask AGX to do things on the computer itself — "is the disk full?", "update my
packages", "put the laptop to sleep", "shut down in five minutes" — turn it on:

```bash
agx whatsapp commands on         # off again with: agx whatsapp commands off
```

Then the assistant can run commands, in your home folder, and **every command
waits for your reply** with the exact command shown first. Reply **yes** to run
it, **always** to stop being asked for that plain program in this chat, or **no**
to refuse. Anything that can do a lot is asked **every time** regardless, and
"always" never covers it: shells (`bash`, `sh`), `sudo`/`su`/`doas`,
`rm`/`dd`/`shred`/`mkfs`, `git`, `curl`/`wget`, `ssh`/`scp`/`rsync`, interpreters
(`python`, `node`…), `systemctl`, `reboot`/`shutdown`, and any command with a
pipe, redirect, `&&` or `$(…)` in it. Commands get no keyboard, so nothing
interactive runs (`sudo` cannot prompt for a password). This is off by default;
it stays off until you run the command above.

Locking and power do not go through a shell command at all: "lock my laptop",
"shut down in ten minutes" and "restart" use the computer's own controls. The
lock screen is started so that it stays when the bot moves on, and AGX says
"Locked" only after the screen really is. Shutting down, restarting and sleeping
wait for your *yes*, now or later; *cancel* takes back what was planned. AGX
cannot unlock the screen: that takes your password, at the computer. **Turning
the computer *on* from WhatsApp is not possible** — when it is off, nothing is
running to receive your message; that needs Wake-on-LAN from another always-on
device.

#### Skipping the confirmation (auto-run)

If the yes/no on every command is too much on your own machine, turn it off:

```bash
agx whatsapp autorun on          # off again with: agx whatsapp autorun off
```

or send **`/autorun on`** from the chat. With auto-run on, commands run with **no
confirmation at all** — including `rm` and the rest. Shut down, restart and
sleep are the exception: they always wait for your *yes*, auto-run or not
(WhatsApp can deliver a message again after a reboot, and a replayed "shut down"
must never run on its own). That means
anyone who can message your command chat can control your computer, so only use
it if your phone and WhatsApp are well locked down, and turn it off with
`/autorun off` the moment you want the prompts back. It is off by default, and
only matters while commands are on.

| Send | Does |
|---|---|
| any message | a reply from the assistant with its tools; commands it ran on the computer are named under the answer |
| `!uptime` / `!systemctl poweroff` | runs that shell command **directly, with no AI round-trip** — the fast path (still gated by commands on / your yes-no unless auto-run is on) |
| a **photo** (with a question as the caption) | a vision model looks at it and answers |
| `/shot` | a picture of your whole desktop (uses `grim`/`maim`/`scrot`/`spectacle`) |
| `/get ~/Downloads/report.pdf` | sends you that file from the computer (90 MB max) |
| `/img a fox in the snow, watercolour` | draws it and sends the picture |
| `/log` | what WhatsApp ran on your computer lately, and why each one was allowed (also on the web app's Phone page) |
| `/routines` | your routines and when they run next |
| `/run morning-brief` | runs a routine now and sends its report |
| `/status` | battery, load, memory, disk and temperature |
| `/alerts on` / `off` | warnings about a low battery and a full disk |
| `/commands on` / `off` | the switch for commands, from the phone; `off` stops everything that runs something |
| `/new` | starts a fresh chat (after six quiet hours one starts by itself) |
| `/stop` | stops the reply in progress (and cancels a pending *yes/no*) |
| `/help` | this list |

A desktop screenshot needs to see your display. From `agx whatsapp run` in your
graphical session that is automatic; the background service may not have
`WAYLAND_DISPLAY`/`XDG_RUNTIME_DIR`, in which case `/shot` says so.

WhatsApp chats are saved with the others (state/chats), so they show up in the
web app's sidebar, and the assistant can recall them from any device with
`search_chats`.

### Fast paths: no AI, answers in about a second

Everything else goes to a model, which takes a few seconds on free models; when
it is busy AGX waits for it rather than hand you to a much weaker one. When a
model says it did something although no tool ran, AGX sends the answer back once,
and tells you if still nothing was done. These skip the model entirely:

- **Code.** Send a program in a ``` block — or `/py`, `/java`, `/c`, `/cpp`,
  `/js`, `/go`, `/rs`, `/sh` followed by the code — and AGX compiles and runs it
  and replies with the output, e.g. `▶ Java · 0.3 s ✓`. A pasted Java, C or C++
  program runs even without the fence. Put a line `input:` after the code and
  the lines below it are what the program reads. It runs in the same sandbox as
  the assistant's `run_code` (no network, no access to your files, 20 s), so it
  needs no permission. Words around the block (*"why does this fail?"*) send it
  to the assistant instead.
- **Plain words** for common actions, when they are the whole message: *lock*,
  *vol 40*, *volume up*, *mute*, *pause*, *next*, *brightness 60*, *ip*, *wifi*,
  *battery*, *status*, and *shutdown*, *restart*, *sleep*, also with a time
  ("shutdown in 10 min"). "bro lock my pc pls" works too. Locking, sound,
  brightness and music just happen; turning the computer off, restarting it and
  sending it to sleep need commands switched on and always wait for your *yes*.
- **`!command`** runs a shell command directly.

Plain requests about the computer — *"show me my screen"*, *"turn the volume
down to 30"*, *"how's the battery"* — go to the model, which uses its
**computer** tool: the screenshot arrives as a picture. Sleep, restart and shut
down follow the commands switch and always wait for your *yes*, even with
auto-run on.

When the model has to think, AGX reacts 👀 to your message straight away and
clears it when the answer arrives, so you always know it got the message. A
message that reaches AGX more than 10 minutes after you sent it (the laptop was
asleep, or WhatsApp resent one that could not be read at first) is not acted on
late: AGX says so, and you send it again if you still want it. A message that
cannot be read at all is asked for again, up to five times; if it still does not
come, AGX tells you instead of staying silent.

## If WhatsApp unlinks AGX

WhatsApp sometimes removes a linked device (you removed it on the phone, or it
decided to). AGX then stops: it moves the dead login aside to
`state/whatsapp/auth.unlinked`, sends a desktop notification and a Telegram
message (if the bot is paired), and marks **Phone** in the web app's sidebar.
It never keeps retrying a dead login. Link again from the Phone page or with
`agx whatsapp pair`. If the helper itself keeps crashing, it is restarted with a
growing pause (3 s doubling to 5 min) instead of a tight loop.

## Running it

The dashboard service runs the gateway whenever the helper is installed
(`AGX_WHATSAPP=0` turns it off); with no link it waits quietly for a QR request. Only one gateway runs at a time (a lock file); a
second one (`agx whatsapp run` in a terminal, which answers in the foreground)
sees the lock and stops. If the connection drops it reconnects on its own. Notes
and errors from the transport go to `state/whatsapp/bridge.log`.

## How it works

`wa/bridge.js` is a small Node program (Baileys) that holds the WhatsApp
connection and speaks newline-delimited JSON over stdin/stdout. `wabot.py` is the
brain: it decides who to answer, runs the assistant, and gates every command
behind your reply — the same allow-list and approval logic as the Telegram
gateway (`tgbot.py`), which the two share so they can never drift apart. Your
device credentials live in `state/whatsapp/auth` (git-ignored, mode 600); treat
that folder like a password — it is a live login to your WhatsApp.
