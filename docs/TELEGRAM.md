# AGX on Telegram

Text your AGX from your phone, wherever you are, like messaging a person. The
dashboard service answers, so your machine just needs to be on and online; no
public address, port forwarding or webhook (it long-polls Telegram).

## Set it up (two minutes)

1. In Telegram, open **@BotFather**, send `/newbot`, pick a name and a
   username, and copy the token it gives you (`123456789:AA…`).
2. On your machine:

   ```bash
   agx telegram setup 123456789:AA…     # checks the token with Telegram, saves it to config.env (mode 600)
   agx restart                          # restart the dashboard service so it starts answering
   agx telegram pair                    # prints a six-digit code, good for 10 minutes
   ```

3. Open your bot in Telegram and send it the code. It answers "Paired ✓".

That chat now talks to your AGX. Pair more chats (a second phone, a group) the
same way. `agx telegram status` shows the bot and the paired chats;
`agx telegram unpair` removes them all (or `unpair <chat id>` one).

## Who it answers

Only paired chats. Anyone else who finds the bot gets one line saying it is
private (at most once every ten minutes), and nothing they send reaches the
assistant or your machine. A pairing code works once and expires after ten
minutes.

## What it can do from the phone

The assistant gets its safe tools: web search and reading pages, memory,
skills, searching your past chats, helper agents for research with several
parts, its checklist, saving new skills, and AGX's [browser](BROWSER.md) on
your computer. It reads pages freely; before it clicks or types on a site it
asks you with **Yes / Always / No** buttons (Always: that site, for this chat).
The phone assistant does **not** write or edit files; for that, start the work
in `agx` and follow it from here with [remote control](REMOTE.md), where you
approve each step with a tap.

### Running commands from the phone (off until you turn it on)

If you want to ask AGX to do things on the computer itself from your phone — "is
the disk full?", "update my packages", "put the laptop to sleep" — turn it on:

```bash
agx telegram commands on        # off again with: agx telegram commands off
```

Then the phone assistant can run commands, in your home folder, and **every
command waits for your tap** (Yes / Always / No) with the exact command shown
first. "Always" remembers a plain program so you are not asked for it again in
that chat — but anything that can do a lot is asked **every time** regardless:
shells (`bash`, `sh`), `sudo`/`su`/`doas`, `rm`/`dd`/`shred`/`mkfs`, `git`,
`curl`/`wget`, `ssh`/`scp`/`rsync`, interpreters (`python`, `node`…),
`systemctl`, `reboot`/`shutdown`, and any command with a pipe, redirect, `&&`
or `$(…)` in it. Commands get no keyboard, so nothing interactive runs (`sudo`
cannot prompt for a password). This is off by default; it stays off until you
run the command above.

| Send | Does |
|---|---|
| any message | a reply from the assistant with its tools; commands it ran on the computer are named under the answer |
| *lock*, *vol 40*, *mute*, *pause*, *battery*, *wifi*, *ip*, *shutdown in 10 min* | done at once, without a model. Turning the computer off needs commands switched on and waits for your tap |
| a photo (with a question as the caption) | a vision model looks at it |
| `/img a fox in the snow, watercolour` | draws it and sends the picture |
| `/shot` | a picture of what AGX's browser shows right now |
| `/rc` | agx terminals on [remote control](REMOTE.md): tap one to follow and steer it |
| `/detach` | stop following a terminal; talk to the phone assistant again |
| `/routines` | your routines and when they run next |
| `/run morning-brief` | runs a routine now and sends its report |
| `/new` | starts a fresh chat (after six quiet hours one starts by itself) |
| `/stop` | stops the reply in progress |
| `/help` | this list |

Phone chats are saved with the others (state/chats), so they show up in the
web app's sidebar with a paper-plane icon, and the assistant can recall them
from any device with `search_chats`.

Routines that want to click or type in the browser ask the first paired chat
the same way, with the routine's name on the question.

## Running it

The dashboard service runs the gateway whenever a token is set
(`AGX_TELEGRAM=0` turns it off). Only one gateway runs at a time: a second one
(say `agx telegram run` in a terminal, which answers in the foreground) sees
the lock and stops. Replies are sent as Telegram HTML (tgformat.py turns the
Markdown into it and splits long answers), and as plain text if Telegram
refuses the markup.
