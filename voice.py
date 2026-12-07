#!/usr/bin/env python3
"""Voice assistant for AGX: Mic (VAD / push-to-talk) -> Groq Whisper STT -> fast LLM -> TTS.

Works in the terminal (`agx voice`, `/voice`) and powers the web app's
`/api/voice/stt` and `/api/voice/tts` endpoints.

Zero hard external dependencies at import time:
- Recording uses PipeWire (`pw-record`), ALSA (`arecord`), or `ffmpeg`.
- STT uses Groq's `whisper-large-v3-turbo` over HTTPS (stdlib `urllib`).
- TTS prefers `edge-tts` (neural voices), with optional Groq Orpheus
  (`canopylabs/orpheus-v1-english`) and local `espeak-ng` fallback.
- Playback uses `mpv`, `ffplay`, `paplay`, or `aplay`.
"""
import asyncio
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
import wave

import providers

GROQ_STT_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
GROQ_TTS_URL = "https://api.groq.com/openai/v1/audio/speech"
DEFAULT_STT_MODEL = "whisper-large-v3-turbo"
DEFAULT_EDGE_VOICE = os.environ.get("AGX_VOICE_EDGE", "en-US-AriaNeural")
DEFAULT_GROQ_VOICE = os.environ.get("AGX_VOICE_GROQ", "autumn")

VOICE_SYSTEM = (
    "You are AGX in voice mode. Reply in concise, natural spoken sentences "
    "(1 to 3 sentences unless the user asks for detail). Do not use markdown "
    "tables, bullet symbols, or code fences unless specifically asked for code."
)


def _which(*names):
    for n in names:
        p = shutil.which(n)
        if p:
            return p
    return ""


def _has_edge_tts():
    if shutil.which("edge-tts"):
        return True
    try:
        import importlib.util
        return importlib.util.find_spec("edge_tts") is not None
    except Exception:
        return False


def status():
    """Return a dict describing available recording, STT, TTS, and playback backends."""
    rec = _which("pw-record", "arecord", "ffmpeg")
    play = _which("mpv", "ffplay", "paplay", "aplay")
    groq_key = bool(providers.key_for("groq"))
    edge = _has_edge_tts()
    espeak = bool(_which("espeak-ng", "espeak"))
    tts_chain = []
    if edge:
        tts_chain.append("edge-tts")
    if groq_key:
        tts_chain.append("groq")
    if espeak:
        tts_chain.append("espeak-ng")
    return {
        "recorder": os.path.basename(rec) if rec else "",
        "player": os.path.basename(play) if play else "",
        "stt": DEFAULT_STT_MODEL if groq_key else "",
        "groq_ready": groq_key,
        "tts": tts_chain,
        "edge_voice": DEFAULT_EDGE_VOICE,
    }


def clean_for_speech(text):
    """Strip markdown, URLs, and code blocks so TTS reads naturally."""
    if not text:
        return ""
    s = re.sub(r"```[\s\S]*?```", " I put the code on screen. ", text)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    s = re.sub(r"!\[[^\]]*\]\([^)]+\)", "", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    s = re.sub(r"https?://\S+", "", s)
    s = re.sub(r"^#{1,6}\s+", "", s, flags=re.M)
    s = re.sub(r"[*_~>|]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def pcm_rms(pcm_bytes):
    """Root-mean-square amplitude of 16-bit signed little-endian PCM."""
    n = len(pcm_bytes) // 2
    if n <= 0:
        return 0.0
    samples = struct.unpack(f"<{n}h", pcm_bytes[: n * 2])
    return math.sqrt(sum(x * x for x in samples) / n)


def _record_cmd(out_path, rate=16000):
    if shutil.which("pw-record"):
        return ["pw-record", "--rate", str(rate), "--channels", "1", "--format", "s16", out_path]
    if shutil.which("arecord"):
        return ["arecord", "-q", "-f", "S16_LE", "-r", str(rate), "-c", "1", "-t", "wav", out_path]
    if shutil.which("ffmpeg"):
        return ["ffmpeg", "-y", "-loglevel", "error", "-f", "pulse", "-i", "default",
                "-ac", "1", "-ar", str(rate), out_path]
    raise RuntimeError("No audio recorder found (install pipewire/pw-record, alsa-utils/arecord, or ffmpeg).")


def record_push_to_talk(out_path, wait_fn=input):
    """Record 16 kHz mono WAV until wait_fn() returns."""
    cmd = _record_cmd(out_path)
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_fn()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
    return out_path


def record_vad(out_path, rate=16000, threshold=450.0, silence_sec=1.2, max_sec=20.0):
    """Record 16 kHz mono PCM from mic with simple RMS voice-activity detection."""
    if shutil.which("pw-record"):
        cmd = ["pw-record", "--rate", str(rate), "--channels", "1", "--format", "s16", "-"]
    elif shutil.which("arecord"):
        cmd = ["arecord", "-q", "-f", "S16_LE", "-r", str(rate), "-c", "1", "-t", "raw", "-"]
    else:
        raise RuntimeError("Auto-VAD requires pw-record or arecord.")

    chunk_bytes = int(rate * 0.1) * 2  # 100 ms of 16-bit mono PCM
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    frames = []
    heard_speech = False
    silent_chunks = 0
    silence_limit = max(1, int(silence_sec / 0.1))
    max_chunks = max(10, int(max_sec / 0.1))

    try:
        for _ in range(max_chunks):
            buf = proc.stdout.read(chunk_bytes)
            if not buf:
                break
            level = pcm_rms(buf)
            if level >= threshold:
                heard_speech = True
                silent_chunks = 0
                frames.append(buf)
            elif heard_speech:
                frames.append(buf)
                silent_chunks += 1
                if silent_chunks >= silence_limit:
                    break
            else:
                # Keep a short pre-roll (up to 300 ms) so word starts aren't clipped.
                frames.append(buf)
                if len(frames) > 3:
                    frames.pop(0)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()

    if not heard_speech:
        return ""

    with wave.open(out_path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(b"".join(frames))
    return out_path


def transcribe(audio_bytes, filename="audio.wav", content_type="audio/wav",
               model=DEFAULT_STT_MODEL, language=""):
    """Transcribe audio bytes using Groq Whisper (`whisper-large-v3-turbo`)."""
    key = providers.key_for("groq")
    if not key:
        raise RuntimeError("GROQ_API_KEY is not set (required for Groq Whisper STT).")
    if not audio_bytes:
        return ""

    boundary = uuid.uuid4().hex
    parts = [
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\n{model}\r\n".encode(),
    ]
    if language:
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"language\"\r\n\r\n{language}\r\n".encode()
        )
    parts.append(
        (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\n"
         f"Content-Type: {content_type}\r\n\r\n").encode()
        + audio_bytes
        + f"\r\n--{boundary}--\r\n".encode()
    )
    body = b"".join(parts)
    req = urllib.request.Request(
        GROQ_STT_URL,
        data=body,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "User-Agent": "agx/0.14",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
            return (data.get("text") or "").strip()
    except urllib.error.HTTPError as e:
        msg = e.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"Groq STT HTTP {e.code}: {msg}") from e


def transcribe_file(path, model=DEFAULT_STT_MODEL, language=""):
    """Read an audio file from disk and transcribe it."""
    with open(path, "rb") as f:
        data = f.read()
    ext = os.path.splitext(path)[1].lower().lstrip(".") or "wav"
    ctype = {"wav": "audio/wav", "mp3": "audio/mpeg", "webm": "audio/webm",
             "ogg": "audio/ogg", "m4a": "audio/mp4"}.get(ext, "audio/wav")
    return transcribe(data, filename=f"audio.{ext}", content_type=ctype,
                      model=model, language=language)


def _tts_edge_bytes(text, voice=DEFAULT_EDGE_VOICE):
    """Synthesize MP3 bytes using edge-tts (in-process or CLI)."""
    try:
        import edge_tts

        async def _run():
            comm = edge_tts.Communicate(text, voice)
            chunks = []
            async for msg in comm.stream():
                if msg.get("type") == "audio":
                    chunks.append(msg["data"])
            return b"".join(chunks)

        return asyncio.run(_run()), "audio/mpeg", "mp3"
    except ImportError:
        exe = shutil.which("edge-tts")
        if not exe:
            raise RuntimeError("edge-tts is not installed")
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tf:
            tmp = tf.name
        try:
            subprocess.run([exe, "--voice", voice, "--text", text, "--write-media", tmp],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
            with open(tmp, "rb") as f:
                return f.read(), "audio/mpeg", "mp3"
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def _tts_groq_bytes(text, voice=DEFAULT_GROQ_VOICE):
    """Synthesize WAV bytes using Groq Orpheus (`canopylabs/orpheus-v1-english`)."""
    key = providers.key_for("groq")
    if not key:
        raise RuntimeError("GROQ_API_KEY is not set")
    payload = json.dumps({
        "model": "canopylabs/orpheus-v1-english",
        "input": text[:4000],
        "voice": voice,
        "response_format": "wav",
    }).encode()
    req = urllib.request.Request(
        GROQ_TTS_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "User-Agent": "agx/0.14",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read(), "audio/wav", "wav"
    except urllib.error.HTTPError as e:
        msg = e.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"Groq TTS HTTP {e.code}: {msg}") from e


def _tts_espeak_bytes(text):
    """Synthesize WAV bytes offline using espeak-ng."""
    exe = _which("espeak-ng", "espeak")
    if not exe:
        raise RuntimeError("espeak-ng is not installed")
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
        tmp = tf.name
    try:
        subprocess.run([exe, "-s", "170", "-w", tmp, text],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
        with open(tmp, "rb") as f:
            return f.read(), "audio/wav", "wav"
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def synthesize(text, engine="auto", voice=""):
    """Synthesize speech audio. Returns (bytes, content_type, ext)."""
    spoken = clean_for_speech(text)
    if not spoken:
        return b"", "audio/wav", "wav"

    order = [engine] if engine and engine != "auto" else ["edge", "groq", "espeak"]
    errors = []
    for eng in order:
        try:
            if eng in ("edge", "edge-tts"):
                return _tts_edge_bytes(spoken, voice or DEFAULT_EDGE_VOICE)
            if eng == "groq":
                return _tts_groq_bytes(spoken, voice or DEFAULT_GROQ_VOICE)
            if eng in ("espeak", "espeak-ng"):
                return _tts_espeak_bytes(spoken)
        except Exception as e:
            errors.append(f"{eng}: {e}")
    raise RuntimeError("All TTS engines failed: " + "; ".join(errors))


def play_audio(audio_bytes, ext="mp3"):
    """Play audio bytes through the first available system audio player."""
    if not audio_bytes:
        return
    with tempfile.NamedTemporaryFile(suffix=f".{ext}", delete=False) as tf:
        tf.write(audio_bytes)
        tmp = tf.name
    try:
        if shutil.which("mpv"):
            cmd = ["mpv", "--no-video", "--really-quiet", tmp]
        elif shutil.which("ffplay"):
            cmd = ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", tmp]
        elif ext == "wav" and shutil.which("paplay"):
            cmd = ["paplay", tmp]
        elif ext == "wav" and shutil.which("aplay"):
            cmd = ["aplay", "-q", tmp]
        elif shutil.which("paplay") and shutil.which("ffmpeg"):
            wav_tmp = tmp + ".wav"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", tmp, wav_tmp], check=True)
            try:
                subprocess.run(["paplay", wav_tmp], check=True)
            finally:
                os.unlink(wav_tmp)
            return
        else:
            raise RuntimeError("No audio player found (install mpv, ffmpeg, or pulseaudio-utils).")
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def speak(text, engine="auto", voice=""):
    """Synthesize and play text aloud."""
    data, _, ext = synthesize(text, engine=engine, voice=voice)
    if data:
        play_audio(data, ext=ext)


def ask_fast(history, text, use_tools=True):
    """Send a turn to the fastest available AGX model (Groq first, then fast fallback)."""
    msgs = list(history) + [{"role": "user", "content": text}]
    # Prefer Groq's ultra-fast models for voice latency, with full provider fallback.
    fast_order = ["groq", "cerebras", "nvidia", "openrouter", "gemini", "opencode", "ollama"]
    if use_tools:
        try:
            import agent
            reply, used_prov, used_model = agent.run(
                msgs,
                system=VOICE_SYSTEM,
                tier="small",
                prefer=fast_order,
                max_steps=8,
            )
            return reply, used_prov, used_model
        except Exception:
            pass

    for prov in fast_order:
        if not providers.ready(prov) or providers.cooling(prov):
            continue
        for tier in ("big", "small"):
            for m in providers.candidates(prov, tier):
                try:
                    reply = providers.call(
                        prov, m,
                        [{"role": "system", "content": VOICE_SYSTEM}] + msgs,
                        0.3,
                    )
                    return reply, prov, m
                except Exception:
                    continue
    raise RuntimeError("No voice LLM provider is available right now.")


def run_loop(auto_vad=False, tts_engine="auto", voice="", once=False, quiet=False):
    """Interactive terminal voice assistant loop."""
    st = status()
    if not st["recorder"]:
        raise RuntimeError("No audio recorder found (pw-record, arecord, or ffmpeg).")
    if not st["groq_ready"]:
        raise RuntimeError("GROQ_API_KEY is not set; Groq Whisper STT needs it.")

    print(f"AGX Voice  |  STT: {st['stt']}  |  TTS: {', '.join(st['tts']) or 'none'}  |  Rec: {st['recorder']}")
    print("Say 'exit', 'quit', or 'stop voice' (or press Ctrl+C) to end.\n")

    history = []
    while True:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
            wav_path = tf.name
        try:
            if auto_vad:
                print("Listening (speak now)...", flush=True)
                got = record_vad(wav_path)
                if not got:
                    print("  (silence)", flush=True)
                    if once:
                        break
                    continue
            else:
                ans = input("Press Enter to talk (or type a message / 'q' to quit): ").strip()
                if ans.lower() in ("q", "quit", "exit"):
                    break
                if ans:
                    user_text = ans
                    wav_path_used = False
                else:
                    print("  Recording... press Enter when done.", end="", flush=True)
                    record_push_to_talk(wav_path, wait_fn=lambda: input(""))
                    wav_path_used = True
            if auto_vad or wav_path_used:
                t0 = time.monotonic()
                user_text = transcribe_file(wav_path)
                dt = time.monotonic() - t0
                if not user_text:
                    print("  (didn't catch that)", flush=True)
                    if once:
                        break
                    continue
                print(f"You ({dt:.1f}s): {user_text}", flush=True)
        finally:
            try:
                os.unlink(wav_path)
            except OSError:
                pass

        if user_text.lower().strip(".,!? ") in ("exit", "quit", "bye", "stop voice"):
            if not quiet and st["tts"]:
                speak("Goodbye.", engine=tts_engine, voice=voice)
            break

        t1 = time.monotonic()
        reply, prov, model = ask_fast(history, user_text, use_tools=False)
        dt_llm = time.monotonic() - t1
        print(f"AGX ({model} via {prov}, {dt_llm:.1f}s): {reply}\n", flush=True)

        history.append({"role": "user", "content": user_text})
        history.append({"role": "assistant", "content": reply})
        if len(history) > 16:
            history = history[-16:]

        if not quiet and st["tts"]:
            try:
                speak(reply, engine=tts_engine, voice=voice)
            except Exception as e:
                print(f"  [tts warning: {e}]", file=sys.stderr)

        if once:
            break
