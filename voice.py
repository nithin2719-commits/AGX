#!/usr/bin/env python3
"""Duplex voice assistant pipeline for AGX 2.0.

Pipeline stages:
  Mic / AudioFrame -> Silero/RMS VAD + Wake Word -> STT -> AGX Agent / Supervisor ->
  Sentence Chunker -> StreamingSpeaker TTS (with barge-in) -> Live HUD state.

Zero hard external dependencies at import time:
- Recording: PipeWire (`pw-record`), ALSA (`arecord`), or `ffmpeg`.
- VAD & Wake Word: optional `silero_vad` / `openwakeword`, with DC-removed RMS & phrase fallback.
- STT: optional `faster-whisper` / `whisper-cli` / LocalAI / Wyoming, plus Groq `whisper-large-v3-turbo`.
- TTS: optional `kokoro` / `piper` / LocalAI / `edge-tts` / Groq Orpheus / `espeak-ng`.
- Playback: interruptible `mpv`, `ffplay`, `paplay`, or `aplay`.
"""
import asyncio
from dataclasses import dataclass, field
import importlib.util
import io
import json
import math
import os
import queue
import re
import shutil
import socket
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
DEFAULT_STT_MODEL = os.environ.get("AGX_STT_MODEL", "whisper-large-v3")
DEFAULT_STT_FALLBACK_MODEL = "whisper-large-v3-turbo"
DEFAULT_STT_LANGUAGE = os.environ.get("AGX_STT_LANG", "en")
DEFAULT_STT_PROMPT = (
    "AGX personal AI assistant voice conversation. Terms: AGX, Hyprland, Ollama, "
    "VRAM, RTX 3070 Ti, Groq, Git, Python, TypeScript, Arch Linux, Command Center."
)
DEFAULT_EDGE_VOICE = os.environ.get("AGX_VOICE_EDGE", "en-US-AriaNeural")
DEFAULT_GROQ_VOICE = os.environ.get("AGX_VOICE_GROQ", "autumn")
DEFAULT_PIPER_VOICE = os.environ.get("AGX_VOICE_PIPER", "")
DEFAULT_KOKORO_VOICE = os.environ.get("AGX_VOICE_KOKORO", "af_heart")
WAKE_WORDS = tuple(w.strip().lower() for w in os.environ.get("AGX_WAKE_WORDS", "agx,hey agx,computer").split(",") if w.strip())
ACTIVATION_MODES = ("push_to_talk", "wake_word", "continuous", "text_fallback")

VOICE_SYSTEM = (
    "You are AGX in live voice mode. Reply in concise, natural spoken sentences "
    "(1 to 3 sentences unless the user asks for detail). Do not use markdown "
    "tables, bullet symbols, or code fences unless specifically asked for code."
)


def _voice_cfg_path():
    return os.path.join(providers.STATE, "voice_config.json")


def voice_config():
    cfg = {
        "activation_mode": "push_to_talk",
        "voice": DEFAULT_EDGE_VOICE,
        "tts_engine": "auto",
        "stt_model": DEFAULT_STT_MODEL,
        "stt_language": DEFAULT_STT_LANGUAGE,
        "spoken_notifications": False,
        "offline_fallback": True,
    }
    try:
        with open(_voice_cfg_path(), encoding="utf-8") as fh:
            loaded = json.load(fh)
        if isinstance(loaded, dict):
            cfg.update(loaded)
    except (OSError, ValueError):
        pass
    return cfg


def set_voice_config(updates):
    cfg = voice_config()
    if "activation_mode" in updates and updates["activation_mode"] in ACTIVATION_MODES:
        cfg["activation_mode"] = updates["activation_mode"]
    for k in ("voice", "tts_engine", "stt_model", "stt_language", "spoken_notifications", "offline_fallback"):
        if k in updates:
            cfg[k] = updates[k]
    os.makedirs(providers.STATE, exist_ok=True)
    with open(_voice_cfg_path(), "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
    return cfg


def available_voices():
    return {
        "edge-tts": ["en-US-AriaNeural", "en-US-GuyNeural", "en-GB-SoniaNeural", "en-IN-NeerjaNeural"],
        "groq": ["autumn", "diana", "hannah", "austin", "daniel", "troy"],
        "kokoro": ["af_heart", "af_bella", "am_adam", "bf_emma"],
        "offline": ["espeak-ng"] if _which("espeak-ng", "espeak") else [],
        "stt_models": ["whisper-large-v3", "whisper-large-v3-turbo", "faster-whisper"],
        "languages": ["en", "auto"],
    }


# ------------------------------------------------------------------ Pipecat-style duplex frames
@dataclass
class Frame:
    ts: float = field(default_factory=time.time)


@dataclass
class AudioFrame(Frame):
    pcm: bytes = b""
    sample_rate: int = 16000
    channels: int = 1


@dataclass
class VADFrame(Frame):
    speaking: bool = False
    rms: float = 0.0
    prob: float = 0.0


@dataclass
class TranscriptionFrame(Frame):
    text: str = ""
    engine: str = ""
    final: bool = True


@dataclass
class TextFrame(Frame):
    text: str = ""


@dataclass
class SentenceFrame(Frame):
    sentence: str = ""
    index: int = 0


@dataclass
class TTSAudioFrame(Frame):
    audio: bytes = b""
    content_type: str = "audio/wav"
    ext: str = "wav"
    epoch: int = 0


@dataclass
class InterruptionFrame(Frame):
    reason: str = "barge-in"


class VoicePipeline:
    """Composable synchronous/threaded frame processor chain (Pipecat-inspired)."""

    def __init__(self, processors=()):
        self.processors = list(processors)

    def push(self, frame):
        cur = [frame]
        for proc in self.processors:
            nxt = []
            for f in cur:
                res = proc(f)
                if res is None:
                    continue
                if isinstance(res, list):
                    nxt.extend(res)
                else:
                    nxt.append(res)
            cur = nxt
            if not cur:
                break
        return cur


# ------------------------------------------------------------------ runtime capability probes
def _which(*names):
    for n in names:
        p = shutil.which(n)
        if p:
            return p
    return ""


def _has_pkg(name):
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:
        return False


def _has_edge_tts():
    return bool(shutil.which("edge-tts")) or _has_pkg("edge_tts")


def _has_faster_whisper():
    return _has_pkg("faster_whisper")


def _whisper_cli_bin():
    return _which("whisper-cli", "whisper-cpp", "main")


def _piper_ready():
    return bool(DEFAULT_PIPER_VOICE and (shutil.which("piper") or _has_pkg("piper")))


def _kokoro_ready():
    return bool(os.environ.get("AGX_KOKORO_MODEL") and (_has_pkg("kokoro") or _has_pkg("kokoro_onnx")))


def _has_silero_vad():
    return _has_pkg("silero_vad")


def _has_openwakeword():
    return _has_pkg("openwakeword")


def _wyoming_url(kind="stt"):
    env = "AGX_WYOMING_STT" if kind == "stt" else "AGX_WYOMING_TTS"
    return (os.environ.get(env) or "").strip()


def status():
    """Return a dict describing available recording, VAD, wake-word, STT, TTS, and playback backends."""
    rec = _which("pw-record", "arecord", "ffmpeg")
    play = _which("mpv", "ffplay", "paplay", "aplay")
    groq_key = bool(providers.key_for("groq"))
    edge = _has_edge_tts()
    espeak = bool(_which("espeak-ng", "espeak"))
    localai_ids = providers.localai_models(include_audio=True) if providers.localai_up() else []
    has_lai_stt = any(re.search(r"whisper|stt|transcri", m, re.I) for m in localai_ids)
    has_lai_tts = any(re.search(r"tts|piper|kokoro|bark|xtts", m, re.I) for m in localai_ids)

    stt_chain = []
    if _has_faster_whisper():
        stt_chain.append("faster-whisper")
    if _whisper_cli_bin():
        stt_chain.append("whisper.cpp")
    if has_lai_stt:
        stt_chain.append("localai")
    if _wyoming_url("stt"):
        stt_chain.append("wyoming")
    if groq_key:
        stt_chain.append(DEFAULT_STT_MODEL)

    tts_chain = []
    if _kokoro_ready():
        tts_chain.append("kokoro")
    if _piper_ready():
        tts_chain.append("piper")
    if _wyoming_url("tts"):
        tts_chain.append("wyoming")
    if has_lai_tts:
        tts_chain.append("localai")
    if edge:
        tts_chain.append("edge-tts")
    if groq_key:
        tts_chain.append("groq")
    if espeak:
        tts_chain.append("espeak-ng")

    hud_st = {}
    try:
        import hud
        hud_st = hud.get_voice_state()
    except Exception:
        pass

    return {
        "recorder": os.path.basename(rec) if rec else "",
        "player": os.path.basename(play) if play else "",
        "stt": stt_chain[0] if stt_chain else "",
        "stt_engines": stt_chain,
        "groq_ready": groq_key,
        "tts": tts_chain,
        "edge_voice": DEFAULT_EDGE_VOICE,
        "vad": "silero-vad" if _has_silero_vad() else "dc-rms",
        "wake_word": "openwakeword" if _has_openwakeword() else "phrase",
        "wake_words": list(WAKE_WORDS),
        "hud_state": hud_st.get("state") or "idle",
    }


def match_wake_word(text, words=WAKE_WORDS):
    """If `text` starts with a wake word, return (matched_word, remaining_query); else ('', text)."""
    raw = (text or "").strip()
    if not raw:
        return "", ""
    low = raw.lower()
    for w in sorted((x.strip().lower() for x in words if x.strip()), key=len, reverse=True):
        m = re.match(rf"^{re.escape(w)}(?:[\s,:;.!?-]+(.*))?$", low, re.I)
        if m:
            rest_len = len(m.group(1) or "")
            tail = raw[-rest_len:].strip() if rest_len else ""
            return w, tail
    return "", raw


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
    """DC-offset-corrected root-mean-square amplitude of 16-bit signed LE PCM."""
    n = len(pcm_bytes) // 2
    if n <= 0:
        return 0.0
    samples = struct.unpack(f"<{n}h", pcm_bytes[: n * 2])
    mean = sum(samples) / n
    return math.sqrt(sum((x - mean) ** 2 for x in samples) / n)


_SILERO_MODEL = None
_SILERO_LOCK = threading.Lock()


def _silero_vad_prob(pcm_bytes, rate=16000):
    """Run Silero VAD probability when silero_vad + torch are installed; else None."""
    global _SILERO_MODEL
    if not _has_silero_vad() or len(pcm_bytes) < 512:
        return None
    try:
        import torch  # type: ignore
        with _SILERO_LOCK:
            if _SILERO_MODEL is None:
                from silero_vad import load_silero_vad  # type: ignore
                _SILERO_MODEL = load_silero_vad(onnx=True)
        n = len(pcm_bytes) // 2
        floats = [x / 32768.0 for x in struct.unpack(f"<{n}h", pcm_bytes[: n * 2])]
        win = 512 if rate >= 16000 else 256
        tensor = torch.tensor(floats[-win:], dtype=torch.float32)
        return float(_SILERO_MODEL(tensor, rate).item())
    except Exception:
        return None


def detect_vad(pcm_bytes, rate=16000, threshold=450.0):
    """Return VADFrame(speaking, rms, prob) using Silero VAD when available or DC-removed RMS."""
    rms = pcm_rms(pcm_bytes)
    prob = _silero_vad_prob(pcm_bytes, rate=rate)
    if prob is not None:
        return VADFrame(speaking=(prob >= 0.5), rms=rms, prob=prob)
    prob = min(1.0, rms / max(threshold * 2.0, 1.0))
    return VADFrame(speaking=(rms >= threshold), rms=rms, prob=prob)


class OpenWakeWordDetector:
    """Wrapper around openwakeword.model.Model with graceful fallback if unavailable."""

    def __init__(self, threshold=0.5):
        self.threshold = float(threshold)
        self._model = None

    def available(self):
        return _has_openwakeword()

    def predict(self, pcm_bytes):
        """Return (wake_name, score) for a 16kHz s16le PCM chunk, or ('', 0.0)."""
        if not self.available() or len(pcm_bytes) < 1280:
            return "", 0.0
        try:
            import numpy as np  # type: ignore
            if self._model is None:
                from openwakeword.model import Model  # type: ignore
                self._model = Model()
            arr = np.frombuffer(pcm_bytes, dtype=np.int16)
            scores = self._model.predict(arr) or {}
            best_k, best_v = "", 0.0
            for k, v in scores.items():
                val = float(v)
                if val > best_v:
                    best_k, best_v = str(k), val
            if best_v >= self.threshold:
                return best_k, best_v
        except Exception:
            pass
        return "", 0.0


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


def record_vad(out_path, rate=16000, threshold=260.0, silence_sec=1.0, max_sec=20.0):
    """Record 16 kHz mono raw s16le PCM from mic with adaptive RMS voice-activity detection."""
    if shutil.which("pw-record"):
        cmd = ["pw-record", "--rate", str(rate), "--channels", "1", "--format", "s16", "--container", "raw", "-"]
    elif shutil.which("arecord"):
        cmd = ["arecord", "-q", "-f", "S16_LE", "-r", str(rate), "-c", "1", "-t", "raw", "-"]
    else:
        raise RuntimeError("Auto-VAD requires pw-record or arecord.")

    chunk_bytes = int(rate * 0.1) * 2  # 100 ms of 16-bit mono s16le PCM
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    frames = []
    heard_speech = False
    silent_chunks = 0
    noise_samples = []
    eff_threshold = float(threshold or 260.0)
    silence_limit = max(1, int(silence_sec / 0.1))
    max_chunks = max(10, int(max_sec / 0.1))

    try:
        for idx in range(max_chunks):
            buf = proc.stdout.read(chunk_bytes)
            if not buf:
                break
            level = pcm_rms(buf)
            if idx < 3 and not heard_speech:
                noise_samples.append(level)
                eff_threshold = max(min(float(threshold or 260.0), 220.0), (sum(noise_samples) / len(noise_samples)) * 2.4)
            if level >= eff_threshold:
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


_WHISPER_MODEL = None
_WHISPER_LOCK = threading.Lock()


def _stt_faster_whisper(audio_bytes, language="", filename="audio.wav"):
    global _WHISPER_MODEL
    with _WHISPER_LOCK:
        if _WHISPER_MODEL is None:
            from faster_whisper import WhisperModel  # type: ignore
            model_name = os.environ.get("AGX_WHISPER_MODEL", "base.en")
            _WHISPER_MODEL = WhisperModel(model_name, device="cpu", compute_type="int8")
    ext = os.path.splitext(filename)[1] or ".wav"
    with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tf:
        tf.write(audio_bytes)
        tmp = tf.name
    try:
        segs, _ = _WHISPER_MODEL.transcribe(tmp, language=language or None, beam_size=3, vad_filter=True)
        return " ".join((s.text or "").strip() for s in segs).strip()
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def _stt_whisper_cli(audio_bytes, language="", filename="audio.wav"):
    exe = _whisper_cli_bin()
    model_path = os.environ.get("AGX_WHISPER_CPP_MODEL", "")
    if not exe or not model_path or not os.path.isfile(model_path):
        raise RuntimeError("whisper.cpp model missing")
    ext = os.path.splitext(filename)[1] or ".wav"
    with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tf:
        tf.write(audio_bytes)
        tmp = tf.name
    try:
        cmd = [exe, "-m", model_path, "-f", tmp, "-nt"]
        if language:
            cmd += ["-l", language]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=True)
        return re.sub(r"\s+", " ", r.stdout or "").strip()
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def _multipart_audio_stt(url, api_key, model, audio_bytes, filename, content_type, language="", prompt=""):
    boundary = uuid.uuid4().hex
    parts = [
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\n{model}\r\n".encode(),
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"temperature\"\r\n\r\n0\r\n".encode(),
    ]
    if language:
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"language\"\r\n\r\n{language}\r\n".encode()
        )
    if prompt:
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"prompt\"\r\n\r\n{prompt}\r\n".encode()
        )
    parts.append(
        (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\n"
         f"Content-Type: {content_type}\r\n\r\n").encode()
        + audio_bytes
        + f"\r\n--{boundary}--\r\n".encode()
    )
    headers = {"Content-Type": f"multipart/form-data; boundary={boundary}", "User-Agent": "agx/0.14"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(url, data=b"".join(parts), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
            return (data.get("text") or "").strip()
    except urllib.error.HTTPError as e:
        msg = e.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"STT HTTP {e.code}: {msg}") from e


def _parse_host_port(spec, default_port=10300):
    s = re.sub(r"^(?:tcp|wyoming)://", "", (spec or "").strip())
    if ":" in s:
        h, _, p = s.rpartition(":")
        return h or "127.0.0.1", int(p)
    return s or "127.0.0.1", default_port


def _wyoming_send(sock, ev_type, data=None, payload=b""):
    header = {"type": ev_type}
    if data:
        header["data"] = data
    if payload:
        header["payload_length"] = len(payload)
    line = (json.dumps(header, ensure_ascii=False) + "\n").encode("utf-8")
    sock.sendall(line + payload)


def _wyoming_recv(sock, buf=None):
    if buf is None:
        buf = bytearray()
    while b"\n" not in buf:
        chunk = sock.recv(4096)
        if not chunk:
            return None
        buf.extend(chunk)
    nl = buf.index(b"\n")
    hdr = json.loads(bytes(buf[:nl]).decode("utf-8", "replace"))
    dlen = int(hdr.get("data_length") or 0)
    plen = int(hdr.get("payload_length") or 0)
    need = dlen + plen
    head_end = nl + 1
    while len(buf) - head_end < need:
        chunk = sock.recv(max(4096, need - (len(buf) - head_end)))
        if not chunk:
            break
        buf.extend(chunk)
    rest = bytes(buf[head_end:head_end + need])
    del buf[:head_end + len(rest)]
    if dlen and not hdr.get("data"):
        try:
            hdr["data"] = json.loads(rest[:dlen].decode("utf-8", "replace"))
        except ValueError:
            pass
    hdr["payload"] = rest[dlen:dlen + plen] if plen else b""
    return hdr


def _stt_wyoming(audio_bytes, language=""):
    addr = _wyoming_url("stt")
    if not addr:
        raise RuntimeError("AGX_WYOMING_STT is not set")
    pcm, rate, width, chans = audio_bytes, 16000, 2, 1
    if audio_bytes.startswith(b"RIFF"):
        with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
            rate, width, chans = wf.getframerate(), wf.getsampwidth(), wf.getnchannels()
            pcm = wf.readframes(wf.getnframes())
    host, port = _parse_host_port(addr, 10300)
    rx = bytearray()
    with socket.create_connection((host, port), timeout=15) as sock:
        _wyoming_send(sock, "transcribe", {"language": language} if language else {})
        _wyoming_send(sock, "audio-start", {"rate": rate, "width": width, "channels": chans})
        for off in range(0, len(pcm), 4096):
            _wyoming_send(sock, "audio-chunk", {"rate": rate, "width": width, "channels": chans}, pcm[off:off + 4096])
        _wyoming_send(sock, "audio-stop")
        while True:
            ev = _wyoming_recv(sock, rx)
            if not ev:
                break
            if ev.get("type") == "transcript":
                return ((ev.get("data") or {}).get("text") or "").strip()
            if ev.get("type") == "error":
                raise RuntimeError((ev.get("data") or {}).get("text") or "Wyoming STT error")
    return ""


def _stt_localai(audio_bytes, filename="audio.wav", content_type="audio/wav", language=""):
    m = next((mid for mid in providers.localai_models(include_audio=True)
              if re.search(r"whisper|stt|transcri", mid, re.I)), "whisper-1")
    return _multipart_audio_stt(providers.LOCALAI + "/v1/audio/transcriptions",
                                providers.key_for("localai"), m, audio_bytes, filename, content_type, language)


_STT_PHANTOMS = {
    "thanks for watching", "thanks for watching!", "thank you for watching",
    "thank you for watching.", "subtitles by the amara.org community",
}


def _clean_stt_text(text):
    t = re.sub(r"\s+", " ", (text or "").strip())
    if not t or not re.search(r"[A-Za-z0-9]", t):
        return ""
    if t.lower().rstrip(".!? ") in _STT_PHANTOMS:
        return ""
    return t


def _is_silent_wav(audio_bytes):
    if len(audio_bytes) <= 4096 or audio_bytes[:4] != b"RIFF" or audio_bytes[8:12] != b"WAVE":
        return False
    idx = audio_bytes.find(b"data")
    if idx < 0 or idx + 8 >= len(audio_bytes):
        return False
    pcm = audio_bytes[idx + 8:]
    if len(pcm) < 3200:
        return False
    return pcm_rms(pcm) < 12.0


def transcribe(audio_bytes, filename="audio.wav", content_type="audio/wav",
               model=None, language=None, engine="auto", prompt=DEFAULT_STT_PROMPT):
    """Transcribe audio via local Whisper/LocalAI/Wyoming or Groq Whisper (`whisper-large-v3` -> `whisper-large-v3-turbo`)."""
    if not audio_bytes or _is_silent_wav(audio_bytes):
        return ""
    cfg = voice_config()
    stt_mod = str(model or cfg.get("stt_model") or DEFAULT_STT_MODEL)
    raw_lang = cfg.get("stt_language", DEFAULT_STT_LANGUAGE) if language is None else language
    lang = "" if str(raw_lang or "").strip().lower() in ("", "auto") else str(raw_lang).strip()
    eng = (engine or "auto").lower()
    if eng == "faster-whisper" or (eng in ("auto", "local") and _has_faster_whisper()):
        try:
            return _clean_stt_text(_stt_faster_whisper(audio_bytes, language=lang, filename=filename))
        except Exception:
            if eng in ("faster-whisper", "local") and not providers.key_for("groq"):
                raise
    if eng == "whisper.cpp" or (eng in ("auto", "local") and _whisper_cli_bin() and os.environ.get("AGX_WHISPER_CPP_MODEL")):
        try:
            return _clean_stt_text(_stt_whisper_cli(audio_bytes, language=lang, filename=filename))
        except Exception:
            if eng == "whisper.cpp":
                raise
    if eng == "wyoming" or (eng in ("auto", "local") and _wyoming_url("stt")):
        try:
            return _clean_stt_text(_stt_wyoming(audio_bytes, language=lang))
        except Exception:
            if eng == "wyoming":
                raise
    key = providers.key_for("groq")
    if eng in ("auto", "groq") and key:
        models_try = [stt_mod]
        if stt_mod != DEFAULT_STT_FALLBACK_MODEL:
            models_try.append(DEFAULT_STT_FALLBACK_MODEL)
        last_err = None
        for gm in models_try:
            try:
                return _clean_stt_text(
                    _multipart_audio_stt(GROQ_STT_URL, key, gm, audio_bytes, filename, content_type, lang, prompt=prompt)
                )
            except RuntimeError as e:
                last_err = e
                continue
        raise RuntimeError(f"Groq {last_err}" if str(last_err).startswith("STT HTTP") else str(last_err)) from last_err
    if eng == "localai" or (eng in ("auto", "local") and providers.localai_up()):
        return _clean_stt_text(_stt_localai(audio_bytes, filename=filename, content_type=content_type, language=lang))
    raise RuntimeError("No STT backend ready (install faster-whisper, start LocalAI/Wyoming, or set GROQ_API_KEY).")


def transcribe_file(path, model=None, language=None, engine="auto"):
    """Read an audio file from disk and transcribe it."""
    with open(path, "rb") as f:
        data = f.read()
    ext = os.path.splitext(path)[1].lower().lstrip(".") or "wav"
    ctype = {"wav": "audio/wav", "mp3": "audio/mpeg", "webm": "audio/webm",
             "ogg": "audio/ogg", "m4a": "audio/mp4"}.get(ext, "audio/wav")
    return transcribe(data, filename=f"audio.{ext}", content_type=ctype,
                      model=model, language=language, engine=engine)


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


def _tts_piper_bytes(text, voice_path=DEFAULT_PIPER_VOICE):
    """Synthesize WAV bytes offline using Piper CLI or piper Python bindings."""
    model = (voice_path or DEFAULT_PIPER_VOICE).strip()
    if not model:
        raise RuntimeError("AGX_VOICE_PIPER model path is not set")
    exe = shutil.which("piper")
    if exe:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
            tmp = tf.name
        try:
            subprocess.run([exe, "--model", model, "--output_file", tmp],
                           input=text.encode("utf-8"), check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
            with open(tmp, "rb") as f:
                return f.read(), "audio/wav", "wav"
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass
    from piper import PiperVoice  # type: ignore
    pv = PiperVoice.load(model)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        pv.synthesize(text, wf)
    return buf.getvalue(), "audio/wav", "wav"


def _tts_kokoro_bytes(text, voice=DEFAULT_KOKORO_VOICE):
    """Synthesize WAV bytes offline via Kokoro / kokoro-onnx."""
    model_path = (os.environ.get("AGX_KOKORO_MODEL") or "").strip()
    voices_path = (os.environ.get("AGX_KOKORO_VOICES") or "").strip()
    if not model_path:
        raise RuntimeError("AGX_KOKORO_MODEL is not set")
    from kokoro_onnx import Kokoro  # type: ignore
    k = Kokoro(model_path, voices_path or os.path.join(os.path.dirname(model_path), "voices-v1.0.bin"))
    samples, sr = k.create(text, voice=voice or DEFAULT_KOKORO_VOICE, speed=1.0, lang="en-us")
    pcm = (samples * 32767.0).clip(-32768, 32767).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sr))
        wf.writeframes(pcm)
    return buf.getvalue(), "audio/wav", "wav"


def _tts_localai_bytes(text, voice="alloy"):
    """Synthesize audio via LocalAI /v1/audio/speech."""
    model = next((mid for mid in providers.localai_models(include_audio=True)
                  if re.search(r"tts|piper|kokoro|bark|xtts", mid, re.I)), "tts-1")
    payload = json.dumps({"model": model, "input": text[:4000], "voice": voice or "alloy"}).encode()
    headers = {"Content-Type": "application/json", "User-Agent": "agx/0.14"}
    key = providers.key_for("localai")
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(providers.LOCALAI + "/v1/audio/speech", data=payload, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read(), "audio/wav", "wav"


def _tts_wyoming_bytes(text, voice=""):
    """Synthesize WAV bytes over Wyoming TCP protocol (`synthesize` -> audio-chunk* -> audio-stop)."""
    addr = _wyoming_url("tts")
    if not addr:
        raise RuntimeError("AGX_WYOMING_TTS is not set")
    host, port = _parse_host_port(addr, 10200)
    data = {"text": text}
    if voice:
        data["voice"] = {"name": voice}
    rate, width, chans = 22050, 2, 1
    chunks = []
    rx = bytearray()
    with socket.create_connection((host, port), timeout=15) as sock:
        _wyoming_send(sock, "synthesize", data)
        while True:
            ev = _wyoming_recv(sock, rx)
            if not ev:
                break
            et = ev.get("type")
            ed = ev.get("data") or {}
            if et == "audio-start":
                rate = int(ed.get("rate") or rate)
                width = int(ed.get("width") or width)
                chans = int(ed.get("channels") or chans)
            elif et == "audio-chunk":
                chunks.append(ev.get("payload") or b"")
            elif et == "audio-stop":
                break
            elif et == "error":
                raise RuntimeError(ed.get("text") or "Wyoming TTS error")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(chans)
        wf.setsampwidth(width)
        wf.setframerate(rate)
        wf.writeframes(b"".join(chunks))
    return buf.getvalue(), "audio/wav", "wav"


def synthesize(text, engine="auto", voice=""):
    """Synthesize speech audio. Returns (bytes, content_type, ext)."""
    spoken = clean_for_speech(text)
    if not spoken:
        return b"", "audio/wav", "wav"

    if engine and engine != "auto":
        order = [engine]
    else:
        order = []
        if _kokoro_ready():
            order.append("kokoro")
        if _piper_ready():
            order.append("piper")
        if _wyoming_url("tts"):
            order.append("wyoming")
        if os.environ.get("AGX_LOCALAI_TTS") == "1" and providers.localai_up():
            order.append("localai")
        order.extend(["edge", "groq", "espeak"])

    errors = []
    for eng in order:
        try:
            if eng == "kokoro":
                return _tts_kokoro_bytes(spoken, voice or DEFAULT_KOKORO_VOICE)
            if eng == "piper":
                return _tts_piper_bytes(spoken, voice or DEFAULT_PIPER_VOICE)
            if eng == "wyoming":
                return _tts_wyoming_bytes(spoken, voice)
            if eng == "localai":
                return _tts_localai_bytes(spoken, voice or "alloy")
            if eng in ("edge", "edge-tts"):
                return _tts_edge_bytes(spoken, voice or DEFAULT_EDGE_VOICE)
            if eng == "groq":
                return _tts_groq_bytes(spoken, voice or DEFAULT_GROQ_VOICE)
            if eng in ("espeak", "espeak-ng"):
                return _tts_espeak_bytes(spoken)
        except Exception as e:
            errors.append(f"{eng}: {e}")
    raise RuntimeError("All TTS engines failed: " + "; ".join(errors))


# ------------------------------------------------------------------ interruptible playback & streaming TTS
_PLAY_LOCK = threading.Lock()
_ACTIVE_PROCS = set()
_SPEECH_EPOCH = 0


def current_epoch():
    return _SPEECH_EPOCH


def stop_speaking():
    """Barge-in interruption: kill active audio players and bump speech epoch."""
    global _SPEECH_EPOCH
    with _PLAY_LOCK:
        _SPEECH_EPOCH += 1
        procs = list(_ACTIVE_PROCS)
    killed = False
    for p in procs:
        try:
            p.terminate()
            killed = True
        except Exception:
            pass
    try:
        import hud
        hud.set_voice_state("idle")
    except Exception:
        pass
    return killed or bool(procs)


def play_audio(audio_bytes, ext="mp3", epoch=None):
    """Play audio bytes through the first available system audio player; supports epoch barge-in."""
    if not audio_bytes:
        return False
    if epoch is not None and epoch != current_epoch():
        return False
    with tempfile.NamedTemporaryFile(suffix=f".{ext}", delete=False) as tf:
        tf.write(audio_bytes)
        tmp = tf.name
    wav_tmp = None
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
            cmd = ["paplay", wav_tmp]
        else:
            raise RuntimeError("No audio player found (install mpv, ffmpeg, or pulseaudio-utils).")

        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        with _PLAY_LOCK:
            _ACTIVE_PROCS.add(proc)
        try:
            rc = proc.wait()
        finally:
            with _PLAY_LOCK:
                _ACTIVE_PROCS.discard(proc)
        if epoch is not None and epoch != current_epoch():
            return False
        if rc != 0:
            raise subprocess.CalledProcessError(rc, cmd)
        return True
    finally:
        for p in (tmp, wav_tmp):
            if p:
                try:
                    os.unlink(p)
                except OSError:
                    pass


def speak(text, engine="auto", voice=""):
    """Synthesize and play text aloud."""
    ep = current_epoch()
    data, _, ext = synthesize(text, engine=engine, voice=voice)
    if data:
        try:
            import hud
            hud.set_voice_state("speaking", detail=text[:60])
        except Exception:
            pass
        try:
            play_audio(data, ext=ext, epoch=ep)
        finally:
            try:
                import hud
                hud.set_voice_state("idle")
            except Exception:
                pass


def split_sentences(buffer, keep_remainder=False):
    """Split streaming text into speakable sentence chunks, returning (sentences, tail)."""
    parts = re.split(r"(?<=[.!?])\s+|\n+", buffer)
    if not parts:
        return [], ""
    if keep_remainder:
        tail = parts.pop()
        return [p.strip() for p in parts if p.strip()], tail
    return [p.strip() for p in parts if p.strip()], ""


class StreamingSpeaker:
    """Pipecat/Jarvis-Linux sentence-pipelined TTS synthesizer & player with barge-in."""

    def __init__(self, engine="auto", voice="", synth_fn=None, play_fn=None):
        self.engine = engine
        self.voice = voice
        self._synth = synth_fn or (lambda s: synthesize(s, engine=self.engine, voice=self.voice))
        self._play = play_fn or play_audio
        self._epoch = current_epoch()
        self._buf = ""
        self._sent_q = queue.Queue()
        self._audio_q = queue.Queue()
        self._aborted = False
        self._first_failed = False
        self._done_evt = threading.Event()
        self._synth_t = threading.Thread(target=self._synth_worker, daemon=True)
        self._play_t = threading.Thread(target=self._play_worker, daemon=True)
        self._synth_t.start()
        self._play_t.start()

    def feed(self, token):
        if self._aborted or self._epoch != current_epoch() or not token:
            return
        self._buf += token
        sentences, self._buf = split_sentences(self._buf, keep_remainder=True)
        for s in sentences:
            cleaned = clean_for_speech(s)
            if cleaned and len(cleaned) > 1:
                self._sent_q.put(cleaned)

    def _synth_worker(self):
        idx = 0
        try:
            while True:
                item = self._sent_q.get()
                if item is None:
                    break
                if self._aborted or self._epoch != current_epoch():
                    continue
                try:
                    data, _ctype, ext = self._synth(item)
                    if data:
                        self._audio_q.put((data, ext, item))
                except Exception:
                    if idx == 0:
                        self._first_failed = True
                        self._aborted = True
                idx += 1
        finally:
            self._audio_q.put(None)

    def _play_worker(self):
        try:
            while True:
                item = self._audio_q.get()
                if item is None:
                    break
                if self._aborted or self._epoch != current_epoch():
                    continue
                data, ext, text = item
                try:
                    import hud
                    hud.set_voice_state("speaking", detail=text[:60])
                except Exception:
                    pass
                self._play(data, ext=ext, epoch=self._epoch)
        finally:
            try:
                import hud
                hud.set_voice_state("idle")
            except Exception:
                pass
            self._done_evt.set()

    def abort(self):
        self._aborted = True
        self._sent_q.put(None)
        self._done_evt.wait(timeout=2)

    def finish(self):
        if not self._aborted and self._buf.strip():
            rem = clean_for_speech(self._buf.strip())
            self._buf = ""
            if rem and len(rem) > 1:
                self._sent_q.put(rem)
        self._sent_q.put(None)
        self._done_evt.wait(timeout=60)
        return not self._first_failed


# ------------------------------------------------------------------ Agent + LLM routing
def _voice_approve(kind, args):
    """Voice-mode approver: allows read-only/safe ops automatically, blocks dangerous cmds."""
    import agent
    if kind == "run_command":
        return not agent.is_dangerous_command(args.get("command", ""))
    if kind == "computer":
        return args.get("action") not in ("sleep", "reboot", "poweroff")
    return kind in ("browser", "mcp", "write_file", "edit_file", "make_dir")


def stream_fast(history, text, use_tools=True, quick=True):
    """Stream real AGX assistant/tool events: yields ('model'|'tool'|'tool_done'|'delta'|'error', val)."""
    msgs = [{"role": "system", "content": VOICE_SYSTEM}] + list(history) + [{"role": "user", "content": text}]
    if use_tools:
        try:
            import agent
            tools = tuple(t for t in agent.TOOLS if t not in ("run_code",))
            got_model = False
            for kind, val in agent.run(msgs, tools=tools, approve=_voice_approve, max_steps=8, quick=quick):
                if kind == "model":
                    got_model = True
                if kind in ("tool", "tool_done"):
                    try:
                        import hud
                        detail = val.get("summary") or val.get("name", "") if isinstance(val, dict) else ""
                        hud.set_voice_state("thinking", detail=detail)
                    except Exception:
                        pass
                yield kind, val
            if got_model:
                return
        except Exception:
            pass

    offline = providers.is_offline() if hasattr(providers, "is_offline") else False
    fast_order = ["ollama", "localai"] if offline else [
        "groq", "cerebras", "nvidia", "openrouter", "gemini", "opencode", "ollama", "localai"
    ]
    for prov in fast_order:
        if not providers.ready(prov) or providers.cooling(prov):
            continue
        for tier in ("small", "big"):
            for m in providers.candidates(prov, tier):
                try:
                    yield "model", f"{prov}/{m}"
                    for piece in providers.call_stream(prov, m, msgs, 0.3):
                        if piece:
                            yield "delta", piece
                    return
                except Exception:
                    continue
    raise RuntimeError("No voice LLM provider is available right now.")


def ask_fast(history, text, use_tools=True):
    """Run one voice turn against AGX tools/LLM and return (reply, provider, model)."""
    t0 = time.monotonic()
    parts = []
    prov, model, err = "", "", ""
    for kind, val in stream_fast(history, text, use_tools=use_tools):
        if kind == "model" and isinstance(val, str):
            if "/" in val:
                prov, _, model = val.partition("/")
            else:
                model = val
        elif kind == "delta":
            parts.append(val)
        elif kind == "error":
            err = val
    reply = "".join(parts).strip()
    if not reply and err:
        raise RuntimeError(err)
    try:
        import hud
        hud.record_trace("voice_turn", ok=bool(reply), ms=(time.monotonic() - t0) * 1000, detail=f"{prov}/{model}")
    except Exception:
        pass
    return reply, prov, model


def notify_spoken(message, force=False):
    """Speak a concise task notification when spoken_notifications are enabled or forced."""
    cfg = voice_config()
    if not force and not cfg.get("spoken_notifications"):
        return False
    msg = clean_for_speech(message)[:260]
    if not msg:
        return False
    return speak(msg, engine=cfg.get("tts_engine") or "auto", voice=cfg.get("voice") or "")


def voice_execute(text, history=None, approve=None, runner=None):
    """Route a spoken request either through the Central Supervisor (complex workflows) or direct voice turn."""
    raw = (text or "").strip()
    if not raw:
        return {"ok": False, "error": "empty voice command"}
    try:
        import supervisor
        analysis = supervisor.analyze_request(raw)
        if analysis["complexity"] == "complex" or any(w in raw.lower() for w in ("plan ", "workflow", "delegate", "audit ", "investigate ")):
            res = supervisor.supervise(raw, approve=approve or _voice_approve, runner=runner, execute=True)
            spoken = clean_for_speech(res.get("answer") or "Task completed.")[:600]
            return {"ok": res.get("ok", False), "mode": "supervisor", "text": spoken,
                    "run_id": res.get("run_id"), "steps": len(res.get("steps") or [])}
    except Exception:
        pass
    reply, prov, model = ask_fast(list(history or []), raw, use_tools=True)
    return {"ok": True, "mode": "agent", "text": reply, "provider": prov, "model": model}


def run_loop(auto_vad=False, tts_engine="auto", voice="", once=False, quiet=False,
             wake=False, duplex=True):
    """Interactive Pipecat-style terminal voice assistant loop with HUD & optional wake-word."""
    st = status()
    if not st["recorder"]:
        raise RuntimeError("No audio recorder found (pw-record, arecord, or ffmpeg).")
    if not st["stt_engines"] and not st["groq_ready"]:
        raise RuntimeError("No STT backend ready (install faster-whisper or set GROQ_API_KEY).")

    try:
        import hud
        hud.set_voice_state("idle", detail="ready")
    except Exception:
        hud = None

    print(f"AGX Voice  |  STT: {st['stt']}  |  TTS: {', '.join(st['tts']) or 'none'}  |  Rec: {st['recorder']}  |  VAD: {st['vad']}")
    if wake:
        print(f"Wake words: {', '.join(st['wake_words'])} (say one before your command)")
    print("Say 'exit', 'quit', or 'stop voice' (or press Ctrl+C) to end.\n")

    history = []
    try:
        while True:
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                wav_path = tf.name
            wav_path_used = False
            user_text = ""
            try:
                if hud:
                    hud.set_voice_state("listening")
                if auto_vad or wake:
                    if not wake:
                        print("Listening (speak now)...", flush=True)
                    got = record_vad(wav_path)
                    if not got:
                        if not wake:
                            print("  (silence)", flush=True)
                        if once:
                            break
                        continue
                    wav_path_used = True
                else:
                    if hud:
                        hud.set_voice_state("idle")
                    ans = input("Press Enter to talk (or type a message / 'q' to quit): ").strip()
                    if ans.lower() in ("q", "quit", "exit"):
                        break
                    if ans:
                        user_text = ans
                    else:
                        if hud:
                            hud.set_voice_state("listening")
                        print("  Recording... press Enter when done.", end="", flush=True)
                        record_push_to_talk(wav_path, wait_fn=lambda: input(""))
                        wav_path_used = True
                if wav_path_used:
                    t0 = time.monotonic()
                    user_text = transcribe_file(wav_path)
                    dt = time.monotonic() - t0
                    if not user_text:
                        if not wake:
                            print("  (didn't catch that)", flush=True)
                        if once:
                            break
                        continue
                    if wake:
                        w, rest = match_wake_word(user_text)
                        if not w:
                            continue
                        user_text = rest or "hello"
                    print(f"You ({dt:.1f}s): {user_text}", flush=True)
            finally:
                try:
                    os.unlink(wav_path)
                except OSError:
                    pass

            if not user_text:
                if once:
                    break
                continue
            if user_text.lower().strip(".,!? ") in ("exit", "quit", "bye", "stop voice"):
                if not quiet and st["tts"]:
                    speak("Goodbye.", engine=tts_engine, voice=voice)
                break

            if hud:
                hud.set_voice_state("thinking", detail=user_text[:60])
            t1 = time.monotonic()
            stop_speaking()
            speaker = StreamingSpeaker(engine=tts_engine, voice=voice) if (duplex and not quiet and st["tts"]) else None
            parts, prov, model = [], "", ""
            try:
                for kind, val in stream_fast(history, user_text, use_tools=True):
                    if kind == "model" and isinstance(val, str):
                        prov, _, model = val.partition("/")
                    elif kind == "delta":
                        parts.append(val)
                        if speaker:
                            speaker.feed(val)
                reply = "".join(parts).strip()
                dt_llm = time.monotonic() - t1
                print(f"AGX ({model or '?'} via {prov or '?'}, {dt_llm:.1f}s): {reply}\n", flush=True)
                if speaker:
                    ok = speaker.finish()
                    if not ok and reply:
                        speak(reply, engine=tts_engine, voice=voice)
            except Exception as e:
                if speaker:
                    speaker.abort()
                print(f"  [voice error: {e}]", file=sys.stderr)
                if once:
                    break
                continue

            history.append({"role": "user", "content": user_text})
            history.append({"role": "assistant", "content": reply})
            if len(history) > 16:
                history = history[-16:]

            if once:
                break
    finally:
        if hud:
            hud.set_voice_state("idle")
