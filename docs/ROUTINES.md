# Routines

A routine is work AGX's assistant does on its own, on a schedule: you write
what to do once, in plain words, and it runs every morning, every Friday or
every two hours, with the assistant's tools, while you do something else.

```bash
agx routine add morning-brief "every day at 8am" \
  "Search the web for today's three biggest AI stories and write them, with links, into brief.md"
agx routine add standup "weekdays at 9:30" -p lab-records \
  "Read the project notes and files and list what is done, what is next and what is blocked"
agx routines                       # what is scheduled, when it last ran and how it went
agx routine run morning-brief      # run one now and watch it work
agx routine log morning-brief      # the last report
agx routine off morning-brief      # pause it (on resumes, delete removes it)
```

Inside `agx` the same commands work as `/routines` and `/routine run …`; add one
with `/routine add name | every day at 8am | what to do`.

In the web app (`localhost:8765`) they are on the **Routines** page: each one
with an on/off switch, its schedule, when it runs next and how the last run
went, **Run now**, its **Reports** (newest first, rendered) and edit and delete.
**New routine** opens a form that reads the schedule as you type and shows the
first run, or says what is wrong with it. A project's page lists its routines
and has an **Add routine** button.

## Schedules

Write them the way you would say them:

| You write | It runs |
|---|---|
| `every day at 8am`, `daily at 18:30`, `daily` | every day at that time (09:00 if none) |
| `every morning` · `every evening` · `every night` | at 08:00 · 18:00 · 21:00 |
| `weekdays at 9:30` · `weekends at 10` | Monday to Friday · Saturday and Sunday |
| `every friday at 17:00` · `mon, wed and fri at 7pm` | on those days |
| `every 2 hours` · `hourly` · `every 45 minutes` | on an interval (15 minutes at least: the free tiers are shared) |
| `on the 1st at 10am` · `monthly` · `the last day of every month` | every month (in a shorter month, the 31st is its last day) |
| `tomorrow at 7pm` · `in 2 hours` · `next friday at 5pm` · `on 25 december at 9am` | once, then it switches itself off and keeps its report |
| `manual` | only when you run it |

`friday at 5pm` means every Friday; write `next friday` or `once friday` for a single one.

## Reminders

Ask the assistant, by typing or by voice, on any surface: "remind me tomorrow at 7pm to call the dentist",
"remind me every friday to submit the report", "what reminders do I have?", "cancel the dentist one".

A reminder only says its text, so no model is asked. It comes up on the desktop and stays until you dismiss it, and
goes to your phone if WhatsApp or Telegram is connected. In a reminder `friday at 5pm` is the next Friday, and a bare
hour is the next one people are up at (`at 5` is 17:00). A one-time reminder is gone once it has been said; one that
came due while the computer was off is said when it is back, with the time it was due. They are listed with the
routines, where you can change or delete them.

## How a run works

The dashboard service is always running, so it starts routines when they are
due; if the machine was off at that time, a missed routine runs once when it is
back. `agx routine run` starts one now in your terminal.

The assistant gets its usual tools: web search, reading pages and files, the
code sandbox, memory and skills. Nobody is there to say yes, so:

- files are written **only in the routine's own folder** (`state/routines/<name>/files`)
  or, for a routine tied to a project with `-p`, in **the project's folder**;
- code runs **only in the sandbox** (no network, no access to your files);
- one routine never runs twice at the same time, and runs are at most every
  15 minutes.

Each run is saved as a Markdown report in `state/routines/<name>/runs/` (the
last 60 are kept) with the time, model, the tool steps and the result. A
routine tied to a project adds a note to it, so the project's next session
knows, and a desktop notification (`notify-send`) says it is done.

Routines that need today's news work best with a web search key
(`agx key tavily <key>`; Tavily and Brave have free tiers). Without one, the
assistant searches Wikipedia.

## Watchers

Routines run on a schedule; **watchers** run when files appear or change in a
folder (`watchers.py`). The dashboard service checks each watched folder every
20 seconds.

```bash
agx watch add <name> <folder> "what to do" [--new | --change | --any] [--glob '*.pdf']
agx watchers                    # list them, with what happened last
agx watch on|off|delete|log <name>
```

- `--new` (the default) fires for files that appear, `--change` for files that
  were already there and changed, `--any` for both; `--glob` limits which files
  count (`'*.pdf'`, `'**/*.md'`).
- It starts from what is in the folder when you add it (and again when you turn
  it back on), so old files never fire.
- A file must sit unchanged for a few seconds first, and `.part` / `.crdownload`
  files are skipped, so half-downloaded files don't fire.
- One watcher runs at most every 45 seconds; up to 12 changed files go into one
  run.
- It is read-only: the assistant reads the changed files, the web and your past
  chats, and uses skills, but never writes files or runs commands. Only folders
  inside your home directory (not the whole home) can be watched.
- Each run is a report in `state/watchers/<name>/runs/` and a desktop
  notification with the key point first; a watcher tied to a project
  (`-p name`) adds a note to it. `AGX_WATCHERS=0` turns them all off.

## Ideas

- **Morning brief:** "every day at 8am" · the news you care about, in five bullets, into `brief.md`.
- **Study plan:** "every evening" `-p exams` · read the project notes and write tomorrow's revision plan.
- **Project standup:** "weekdays at 9:30" `-p my-app` · what changed, what is next, what is blocked.
- **Weekly review:** "every friday at 17:00" · summarise the week's notes into `week.md`.
- **Watch a page:** "every 6 hours" · read a page and note anything new since the last report.
