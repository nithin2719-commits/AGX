# HOWTO

The everyday things. Everything here works the same in the browser (`http://localhost:8765`), in the terminal (`agx`)
and mostly on your phone.

- [Start and stop](#start-and-stop)
- [Ask, code, draw](#ask-code-draw)
- [Projects, routines, watchers](#projects-routines-watchers)
- [On your phone](#on-your-phone)
- [Workers: agents in their own copy of a repository](#workers)
- [The crew: two agents that keep going](#the-crew)
- [Updating, and when something is off](#updating-and-when-something-is-off)

## Start and stop

```bash
agx up          # start the dashboard, and whatever else is set up
agx down        # stop everything, running agents included
agx restart
agx status      # which providers, models and picture engines are ready
```

With systemd the dashboard starts by itself when you log in; the installer sets that up.

## Ask, code, draw

```bash
agx                                      # chat in the terminal
agx -c                                   # carry on the last chat
agx "why does this fail?" < error.log    # one question, with a file
git diff | agx "review this"
agx exec --auto "add tests for cart.py"  # one coding job without questions
agx img "a fox in snow" -a 16:9
agx see shot.png "what is wrong here?"
```

Inside a chat:

| | |
|---|---|
| `/` | every command, with a short explanation |
| Shift+Tab | how much AGX may do alone: **ask**, **auto** or **plan** |
| `@file` | attach a file; dropping it into the window works too |
| `!command` | run a command yourself, with your own rights |
| `/undo` | take back AGX's last change to a file |
| `/model code` | pick a kind of work, a size or an exact model |
| `/rewind` | back to before one of your messages, files too |
| `/init` | write AGENTS.md for the project you are in |
| `/colour green` | the terminal's colour: a name, `#ff8800`, or `wall` for your wallpaper's |
| Esc | stop an answer |
| Ctrl+O | show everything a folded card holds |

Every chat is saved, wherever you started it. In the browser they are in the sidebar; in the terminal `/history` lists
them and `/load 2` opens one.

## Projects, routines, watchers

A **project** keeps a goal, notes, files and chats together:

```bash
agx project thesis "Finish chapter 3 by March"
```

A **routine** does something on a schedule, a **watcher** when files appear or change in a folder. The dashboard has to
be running for both.

```bash
agx routine add news "weekdays at 8am" "What changed in Python this week? Five lines."
agx watch add invoices ~/Downloads "Name the sender, the amount and the due date" --new --glob '*.pdf'
agx routines
agx watchers
```

More in [ROUTINES.md](ROUTINES.md).

## On your phone

**The whole app, over Tailscale.** The dashboard listens on your computer only. Tailscale brings it to your own devices
over HTTPS and nowhere else:

```bash
sudo tailscale up              # once, if Tailscale is not connected yet
bash scripts/tailnet.sh on     # in the AGX folder: serve https://<computer>.<tailnet>.ts.net
bash scripts/tailnet.sh link   # the address, the token, and a link that signs you in with one tap
bash scripts/tailnet.sh off
```

The sign-in link contains the token, so open it only on your own devices. If `scripts/tailnet.sh on` says access denied, run
`sudo tailscale set --operator=$USER` once. To sign out every device, delete `state/token` and restart AGX.

**Telegram or WhatsApp.** Write to AGX like to a friend: [Telegram](TELEGRAM.md) takes two minutes,
[WhatsApp](WHATSAPP.md) links like WhatsApp Web. Only chats you have paired get an answer. Running commands on your
computer from there is off until you turn it on, and then every command waits for your yes.

**Carry on a terminal session.** `/rc` in a running `agx` lets you follow it and answer its questions from the phone:
[REMOTE.md](REMOTE.md).

## Workers

A worker is an agent with one task and its own copy (a git worktree) of a repository. Several can work at the same
time, and nothing changes in your files until you press **Keep**.

```bash
agx workers run "add a dark mode" "write tests for the cart" --repo ~/code/shop
agx workers list
agx workers diff <branch>       # what it changed
git merge <branch>              # keep it, or:
agx workers remove <branch>
```

The **Workers** page in the browser shows the same with live progress. Other command-line agents can be workers too,
for example `claude -p {task}`.

## The crew

The crew is for repositories you want to move forward while you do something else. Two coding agents (the `claude` and
`agy` command-line tools, with your own subscriptions) meet to plan, share a task list, and commit small pieces of work.

```bash
bash crew/add-project.sh ~/code/shop # it has to be a git repository
nano ~/code/shop/.agent-team/PLAN.md # what you want from them
```

Then use the **Crew** page: **Meeting** lets them agree on the next tasks, **Run** does one task each, **Auto cycle**
does both. Put the repository on a branch of its own first (`git checkout -b agent-work`), and read what they commit.

What they may do:

- **Claude** runs with a fixed list of allowed tools ([`crew/permissions.sh`](../crew/permissions.sh)): read and edit files in the
  project, `git status`, `diff`, `add`, `commit` and `log`, and the project's test command. Everything else is refused.
- **agy** has no such list and runs without permission checks. Point it only at a branch you can throw away.
- The test command is guessed from the project. To set it, write one line into `.agent-team/test-command`.

To let them work on a schedule, install the timers (from the AGX folder):

```bash
mkdir -p ~/.config/systemd/user
for u in crew/systemd/agent-{claude,agy,cycle}.*; do sed "s|%h/agent-team|$PWD|" "$u" > ~/.config/systemd/user/"${u##*/}"; done
systemctl --user daemon-reload
systemctl --user enable --now agent-cycle.timer
```

## Updating, and when something is off

```bash
agx upgrade            # the newest version, then a restart; --check only looks
agx diagnose           # what works here and what is missing
bash crew/health.sh    # what is running
```

- **No model answers**: `agx key` shows which keys are set, `agx status` what is ready. Free tiers have limits; another
  key helps most.
- **The page does not open**: `agx restart`, then `journalctl --user -u agent-dashboard -n 30`.
- More in [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
