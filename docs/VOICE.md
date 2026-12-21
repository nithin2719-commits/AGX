# Voice

Press the round button beside the chat box, or type `/voice` in the terminal, and talk. You can interrupt AGX at any
time: start talking, tap the sphere, or press space in the terminal.

![The voice screen: a sphere of particles that moves with the voice](assets/shots/voice.webp)

## Set it up

```bash
bash scripts/setup-voice.sh                 # listening and speaking, on your computer
bash scripts/setup-voice.sh --gpu-speech    # speaking on an NVIDIA card as well: much quicker
bash scripts/setup-voice.sh --check         # what is here and what is missing
agx restart
```

The models are kept in `~/.local/share/agx/models`, outside the AGX folder.

| | Model | Size | Runs on | Licence |
|---|---|---|---|---|
| Listening | [faster-whisper](https://github.com/SYSTRAN/faster-whisper) `small.en` | 464 MB | NVIDIA card, or the processor | MIT |
| Speaking | [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) | 325 MB | NVIDIA card, or the processor | Apache 2.0 |

`--whisper medium.en` or `--whisper large-v3` (through `scripts/install_voice_models.py`) fetches a bigger listener, for
other languages for example. `--kokoro kokoro-v1.0.int8` is a smaller voice (88 MB) that is several times slower.

Without these models AGX uses what is left: Groq for listening (needs a key), Microsoft Edge's online voices or
`espeak-ng` for speaking. The text then leaves your computer.

## What happens when you talk

1. The page records you and notices when you stop. Whisper turns it into text on your computer.
2. Small things are answered or done at once, without a model: the time and date, battery, volume, brightness, music,
   locking the screen, opening a page of AGX.
3. Everything else goes to a quick model. If the first one has not begun to answer after a moment, a second one is asked
   as well and the quicker answer wins, so a question may reach two providers.
4. The first sentence is spoken as soon as it is complete, while the rest is still being written.

A question carries only the readings it is about: the battery level when you ask about the battery, the free space when
you ask about the disk. The name of your Wi-Fi is never sent, and your place and music only when you ask about them.

## How quick it is

Measured on a laptop with an RTX 3070 Ti (8 GB), 22 December 2026:

| | |
|---|---|
| Things answered without a model | 0.3 s until the answer is ready, 0.8 s until you hear it |
| Questions a model answers | 1.8 to 2.9 s until you hear it |
| Speaking, per sentence, on the graphics card | 0.07 to 0.25 s |

The two models use about 1.6 GB of the card while they are loaded. When a language model needs the room, AGX makes space and
falls back to the processor by itself.

## Settings

On the voice screen (the sliders at the top right), or with `agx voice config key=value`:

| Key | Default | |
|---|---|---|
| `voice` | `af_heart` | any Kokoro voice, such as `am_michael` or `bf_emma` |
| `speech_rate` | `1.0` | from 0.6 to 1.8 |
| `verbosity` | `concise` | `balanced` and `detailed` give longer answers |
| `stt_language` | `en` | other languages need a listener without `.en` in its name |
| `cloud_fallback` | `true` | `false` keeps listening and speaking on this computer, or says that it cannot |
| `offline_mode` | `false` | `true` also keeps the questions on this computer |
| `session_timeout_s` | `300` | how long a silent conversation stays open |

`agx voice status` shows what is loaded, `agx voice unload` frees the memory, and
`.venv/bin/python scripts/install_voice_models.py --uninstall --yes` removes the models.

## What it may do

Talking gives no extra rights. In **plan** nothing is changed; in **ask** every change waits for your yes on the screen;
in **auto** ordinary things go ahead. Writing files, running code, sleeping, restarting, shutting down and typing into other
programs always ask first. Dangerous commands are refused.

## When something is off

- **It does not hear you**: allow the microphone for `localhost:8765` in the browser, and pick the right one on the voice
  screen. A silent microphone is reported there.
- **"No speech model"**: run `bash scripts/setup-voice.sh --check`.
- **It speaks slowly**: without an NVIDIA card a sentence takes a second or more. Keep `verbosity` on `concise`.
- **It stops itself**: loudspeakers close to the microphone can sound like you. Headphones help.
