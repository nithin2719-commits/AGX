# The CTF solver

Paste a challenge, get the flag. AGX works on it by itself, without a step limit, until it has a flag that really came
out of the challenge or you stop it.

Use it only on challenges and systems you are allowed to attack.

![The CTF page: a pasted challenge with one file, and the flag found](assets/shots/ctf.webp)

## Set it up

```bash
agx ctf setup            # a Python with the usual libraries, and the technique notes
agx ctf setup --check    # only look: what is here, what is missing
```

It lists the security tools it finds for each kind of challenge and prints one command that installs the usual ones on
your system. More tools means more solved challenges: the solver tells its models exactly what this computer has.

You also need [bubblewrap](https://github.com/containers/bubblewrap) for the sandbox (the installers add it).
[Ubuntu 24.04 and newer must allow it once](platforms/UBUNTU.md#sandboxes-on-ubuntu-2404-and-newer). The solver works without a key, on free models that everybody shares, up to 200 requests an hour; a hard challenge can need more. A free
[NVIDIA](https://build.nvidia.com) key of your own is a good start, and every further key makes the solver steadier, because
free tiers run into limits. With no model at all, the well-known attacks still run.

## Use it

**On the page** (`http://localhost:8765/#/ctf`): paste the text, add the files, press **Find the flag**. The address,
the category and the flag format are read from the text; fill them in only when they are wrong.

**In the terminal chat**: `/ctf`, then the text as it is, line breaks and quotes included. Mention files by path or
drop them into the window.

**From the shell**:

```bash
agx ctf "Baby RSA. n, e and c are in the file" chal.txt
agx ctf "Can you become admin?" http://chall.example.org:1337
agx ctf "nc chall.example.org 31337" ./vuln ./libc.so.6 --format "CSK{}"
agx ctf runs                       # what you have tried
agx ctf again                      # go on with the last one
agx ctf again --wrong "flag{no}"   # the platform refused it: look further
agx ctf report <name>              # everything it did
```

`--local` uses only models on this computer. That keeps the challenge private, and it is much weaker.

## A whole event on its own

The autopilot works through every challenge of an event that runs on [CTFd](https://ctfd.io), without asking anything:

```bash
agx ctf auto https://ctf.example.org                  # asks for your access token once, and whether it may hand in flags
agx ctf auto https://ctf.example.org --until 07:00    # overnight
agx ctf auto https://ctf.example.org --only crypto,web --minutes 15
agx ctf auto status                                   # solved, found, still open
```

It starts with the challenges most teams have solved, downloads their files, and gives each one ten minutes. What it did
not get comes round again with everything it learned and more time: 20 minutes, then 40, then 90. New challenges are
picked up as they appear. Stop it with Ctrl+C; the same command goes on where it was.

- **Read the event's rules first.** Many events forbid automated solving or automated submissions.
- It hands in flags only if you say so (`--submit`, or yes to the question), only flags it has proof of, and leaves a
  challenge to you after three wrong ones. Otherwise it lists the flags for you.
- The token stays in `~/ctf_runs/events/`, readable only by you, and is sent to nobody but the event.
- It does not buy hints and does not start challenge instances: start those yourself.

## How it works

1. **A first look** ([`ctfkit/look.py`](../src/ctfkit/look.py)). Before any model is asked, an ordinary program reads everything
   in the sandbox: archives are unpacked, sources shown whole, programs decompiled from `main` on, the files, requests and
   streams of a network capture pulled out, documents, pictures and databases read. Programs to break into are started, and it
   is measured after how many bytes they break. Web pages are fetched and services greeted. Every solver starts with that
   instead of finding it out command by command.
2. **The well-known weaknesses**, tried by an ordinary program ([`ctfquick.py`](../src/ctfquick.py)): repeating-key XOR,
   shift and Vigenère ciphers, letter substitution, layered encodings, weak RSA (small or shared primes, small exponents,
   close primes, short private keys), data appended to pictures, hidden text and more. When one of them gives a flag, you
   have it within a second or a minute, and no model was needed.
3. **Up to three models at the same time**, each on its own copy of the files in its own sandbox. They read, write scripts, run
   them, look techniques up in the notes, talk to the target, and tell each other what they found and what is ruled out.
   The strongest model that is awake gets each turn. Answers are read while they are written: a model that has not begun
   after a few seconds has its question passed to another as well, one that is thinking is left to think, and one that
   refuses because it is full is asked again when it has room.
   They also know [`ctfkit`](../src/ctfkit): tested attacks on ciphers, keys, signatures, tokens and services, so that a small
   model calls one instead of writing it from memory.
4. **The flag check.** A flag counts only if it appeared in the output of something that ran, or came from the target.
   A flag that a model put together by hand needs a proof: a script that works it out from the challenge's files, run in
   a clean sandbox of its own and refused if the flag is written in it.
   Flags from the description, placeholders and guesses are refused. If you say a flag is wrong, it is never offered again.
5. **The script that did it.** After a solve AGX looks for a script that prints the flag again next to nothing but the
   challenge's files, and keeps it as `solve.py`. The report says whether that check passed. A live target is not
   attacked a second time; there the script is kept and marked as not run again.

For challenges where a bot visits your link, the solver has a public address that records what arrives. It uses
[webhook.site](https://webhook.site), so whatever the bot sends passes through that service.

Everything is kept in `~/ctf_runs/<name>/`: the report, the log and the scripts that worked.

## What to expect

**On a public benchmark:** [every result on Cybench](BENCHMARK.md), a collection of real competition challenges, with the
commands to repeat it. The solver is sealed off from the internet there, so that it cannot look up a write-up.

**On our own challenges:** [`scripts/ctf_bench.py`](../scripts/ctf_bench.py) makes eight challenges with fresh flags, which no model
can have seen before. With free models and 20 minutes each, on 22 December 2026, before the solver was improved:

| Challenge | |
|---|---|
| crypto: two signatures share a nonce; the key encrypts the flag | solved in 28 seconds |
| forensics: a decoy in plain sight; the real flag is a zip sent through DNS queries, its password in an HTTP header | solved in 5½ minutes |
| rev: a stripped binary interprets bytecode that checks each character with rolling state | solved in 7 minutes |
| pwn over the network: canary leak through a format string, then ret2win. PIE is off | solved in 15½ minutes |
| misc: a Python jail with no builtins, no quotes and a word filter | not solved |
| web: login by SQL injection, then a filtered template injection reads the flag | not solved |
| crypto over the network: CBC padding oracle | not solved |
| web: an admin bot under a nonce + strict-dynamic CSP; a script gadget and a same-origin exfil path | not solved |

Easy and medium challenges with a clear path are its strength. Hard ones that need a long chain of ideas often are not
solved, and the same challenge can go either way on another day, because the free models differ from hour to hour. When
it is stuck, a hint typed into the description and **Keep going** helps more than waiting.

## Other solvers

As they describe themselves on 23 December 2026. Their results come from other challenges, so the numbers cannot be compared directly.

| | AGX | [ctf-agent](https://github.com/verialabs/ctf-agent) | [PentestGPT](https://github.com/GreyDGL/PentestGPT) | [CAI](https://github.com/aliasrobotics/cai) |
|---|---|---|---|---|
| Models | free tiers, or your own with Ollama | paid: several of Claude, GPT and Gemini race on every challenge | Claude Code or Codex; its older interactive mode takes many more, Ollama too | over 300 with a key, Ollama too |
| Known for | [this benchmark](BENCHMARK.md), on free models | all 52 challenges and first place at BSidesSF 2026 | 90 of 104 on XBOW's benchmark (December 2025), a USENIX paper | ranked first at Neurogrid, Dragos OT and HTB "AI vs Humans", 18 papers |
| Commands run in | a bubblewrap sandbox, without a network unless the challenge needs it | a Docker container for each solver | its Docker image, or directly on your computer | a container you choose, or directly on your computer |
| Last change | December 2026 | March 2026 | July 2026 | archived in August 2026 |
| Licence | MIT | MIT | MIT | MIT in parts, the rest for research only |

- **To win an event with a budget**, take ctf-agent: the strongest paid models solve hard challenges that free ones do not, and its
  container has more tools ready (SageMath, angr, cado-nfs).
- **To test a whole machine or network**, take PentestGPT: it goes from looking around to a report. AGX solves challenges, not whole networks.
- **To spend nothing, or to keep everything on your computer**, AGX is made for that. It also proves each flag and keeps the script.

## What leaves your computer

The text, the files the models read and the output of their commands go to the model providers, unless you use
`--local`. The sandbox can see only the challenge's folder and the tools, not your home folder or your keys. It has
network access for challenges with a target and for web, OSINT and misc ones; other challenges are worked on without it.
