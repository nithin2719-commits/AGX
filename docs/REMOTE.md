# Remote control

Start a task in your terminal, walk away, and carry on from your phone.

```bash
agx rc          # or type /rc in a running agx
```

From then on, until you type `/rc off` or leave agx:

- **You see what happens**: your messages, every tool step, the answers.
- **Its questions come to you**: *Run this command in ~/shop?*, *Apply this edit
  to shop/cart.py (+1 −1)?*, *Let AGX click the button “Sign in” on
  github.com?* arrive with **Yes / Always / No**, with the command or the diff
  to read first. The first answer wins: a key in the terminal or a tap on the
  phone, and the other side shows who answered.
- **You can steer it**: what you send from the phone is agx's next message
  (queued if it is busy), and Stop stops a reply.

It works through the dashboard service, so the phone reaches it in two ways.

## Telegram

Once your bot is [set up and paired](TELEGRAM.md), a terminal that turns on
remote control is followed by your paired chats automatically:

- one live message lists its steps as they happen (*⏳ shop* … *✓ shop*),
- answers arrive as messages, screenshots from the browser as photos,
- questions come with buttons,
- anything you type goes to agx.

| Send | Does |
|---|---|
| any text | agx's next message |
| `/stop` | stops the reply in progress |
| `/shot` | a picture of what AGX's browser shows |
| `/rc` | the agx sessions on remote control, to pick one to follow |
| `/detach` | stop following; talk to the phone assistant again |

When the session ends, the chat says so and goes back to the phone assistant.

## The web app

The **Remote** page (`http://localhost:8765/#/remote`, or over your tailnet
with `scripts/tailnet.sh link` from the phone) shows every session on remote control:
the conversation with each step, question cards with Yes / Always / No, a box
for your next message and a Stop button. It is laid out for a phone screen too.

## How it works

`rc.py` keeps a small hub inside the dashboard service (`POST /rc`, with the
dashboard token). agx opens a session there, sends what happens in small
batches and waits for the phone's messages and answers with a long poll; the
Telegram gateway and the Remote page read the same session. Sessions live in
memory: one that stops checking in for two minutes is dropped, and if the
dashboard restarts, agx opens a new one by itself.

Remote control needs the full-screen agx (not `--inline`) and a running
dashboard (`agx up`).
