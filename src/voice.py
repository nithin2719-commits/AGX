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
import ctypes
from dataclasses import dataclass, field
import glob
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

import gc

import providers

GROQ_STT_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
GROQ_TTS_URL = "https://api.groq.com/openai/v1/audio/speech"
DEFAULT_MODELS_DIR = os.path.expanduser(
    os.environ.get("AGX_MODELS_DIR") or "~/.local/share/agx/models"
)
DEFAULT_LOCAL_STT_MODEL = os.environ.get("AGX_WHISPER_MODEL", "small.en")
DEFAULT_STT_MODEL = os.environ.get("AGX_STT_MODEL", "whisper-large-v3")
DEFAULT_STT_FALLBACK_MODEL = "whisper-large-v3-turbo"
DEFAULT_STT_LANGUAGE = os.environ.get("AGX_STT_LANG", "en")
DEFAULT_STT_PROMPT = (
    "AGX personal AI assistant voice conversation. Terms: AGX, Hyprland, Ollama, "
    "Faster-Whisper, Kokoro, CUDA, RTX 3070 Ti, VRAM, Groq, Git, Python, TypeScript, "
    "Arch Linux, PipeWire, Command Center, pytest, systemd."
)
DEFAULT_EDGE_VOICE = os.environ.get("AGX_VOICE_EDGE", "en-US-AriaNeural")
DEFAULT_GROQ_VOICE = os.environ.get("AGX_VOICE_GROQ", "autumn")
DEFAULT_PIPER_VOICE = os.environ.get("AGX_VOICE_PIPER", "")
DEFAULT_KOKORO_VOICE = os.environ.get("AGX_VOICE_KOKORO", "af_heart")
# The full-precision model: on a processor it speaks about four times faster than the int8 one (0.55 s against 2.5 s for a
# short sentence on an i9-12900H, faster than real time). The int8 file is used when it is the only one installed.
DEFAULT_KOKORO_MODEL = os.environ.get("AGX_KOKORO_VARIANT", "kokoro-v1.0")
WAKE_WORDS = tuple(w.strip().lower() for w in os.environ.get("AGX_WAKE_WORDS", "agx,hey agx,computer").split(",") if w.strip())
ACTIVATION_MODES = ("push_to_talk", "wake_word", "continuous", "text_fallback")
VERBOSITY_MODES = ("concise", "balanced", "detailed")

VOICE_SYSTEM = (
    "You are AGX in live conversational voice mode. Answer naturally in concise spoken "
    "sentences (1 to 3 sentences unless detail is requested). Adapt depth to the user's "
    "question, avoid repetitive greetings or filler, read paths or commands clearly when "
    "needed, and never claim a tool or task succeeded before execution confirms it. "
    "Do not use markdown tables, bullet symbols, code fences, or citation brackets unless explicitly asked."
)

VOICE_SYSTEM_BY_VERBOSITY = {
    "concise": VOICE_SYSTEM,
    "balanced": (
        "You are AGX in live conversational voice mode. Answer naturally in clear spoken "
        "paragraphs (2 to 5 sentences) tailored to technical accuracy. Avoid repetitive greetings "
        "and avoid reading long structured dumps verbatim. Never claim an action succeeded before it runs."
    ),
    "detailed": (
        "You are AGX in live conversational voice mode. Give thorough, clear spoken technical "
        "explanations organized logically without markdown tables, raw URLs, or citation brackets. "
        "Confirm actual results accurately."
    ),
}

VOICE_STATES = (
    "IDLE",
    "CONNECTING",
    "LISTENING",
    "SPEECH_DETECTED",
    "TRANSCRIBING",
    "THINKING",
    "SPEAKING",
    "INTERRUPTED",
    "RECOVERING",
    "ERROR",
    "CLOSED",
)

_VOICE_TRANSITIONS = {
    "IDLE": {"CONNECTING", "LISTENING", "TRANSCRIBING", "THINKING", "RECOVERING", "ERROR", "CLOSED"},
    "CONNECTING": {"LISTENING", "TRANSCRIBING", "THINKING", "IDLE", "RECOVERING", "ERROR", "CLOSED"},
    "LISTENING": {"SPEECH_DETECTED", "TRANSCRIBING", "THINKING", "IDLE", "INTERRUPTED", "RECOVERING", "ERROR", "CLOSED"},
    "SPEECH_DETECTED": {"TRANSCRIBING", "LISTENING", "IDLE", "INTERRUPTED", "RECOVERING", "ERROR", "CLOSED"},
    "TRANSCRIBING": {"THINKING", "LISTENING", "IDLE", "INTERRUPTED", "RECOVERING", "ERROR", "CLOSED"},
    "THINKING": {"SPEAKING", "LISTENING", "IDLE", "INTERRUPTED", "RECOVERING", "ERROR", "CLOSED"},
    "SPEAKING": {"LISTENING", "IDLE", "INTERRUPTED", "RECOVERING", "ERROR", "CLOSED"},
    "INTERRUPTED": {"LISTENING", "SPEECH_DETECTED", "TRANSCRIBING", "THINKING", "IDLE", "RECOVERING", "ERROR", "CLOSED"},
    "RECOVERING": {"IDLE", "CONNECTING", "LISTENING", "TRANSCRIBING", "THINKING", "ERROR", "CLOSED"},
    "ERROR": {"RECOVERING", "IDLE", "CONNECTING", "LISTENING", "CLOSED"},
    "CLOSED": {"CONNECTING", "RECOVERING", "IDLE"},
}

WHISPER_VRAM_EST_MB = {
    "tiny.en": 260,
    "tiny": 260,
    "base.en": 350,
    "base": 350,
    "small.en": 650,
    "small": 650,
    "medium.en": 1650,
    "medium": 1650,
    "large-v3": 3400,
    "large-v3-turbo": 1850,
}

KOKORO_VOICES = [
    "af_heart", "af_bella", "af_nicole", "af_sarah", "af_sky",
    "am_adam", "am_michael", "bf_emma", "bf_isabella", "bm_george", "bm_lewis",
]
EDGE_VOICES = ["en-US-AriaNeural", "en-US-GuyNeural", "en-GB-SoniaNeural", "en-IN-NeerjaNeural"]
GROQ_VOICES = ["autumn", "diana", "hannah", "austin", "daniel", "troy"]

QWEN3_TTS_EVALUATION = {
    "model": "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice",
    "enabled_by_default": False,
    "reason": "Disabled by default: requires ~2.38 GB checkpoint plus PyTorch/torchaudio/transformers==4.57.3 (~3 GB) stack; Kokoro-82M INT8 (115 MB ONNX) leaves ~7.3 GB free VRAM for CUDA Whisper and Ollama.",
    "license": "Apache-2.0",
}


def _voice_cfg_path():
    return os.path.join(providers.STATE, "voice_config.json")


def _voice_session_path():
    return os.path.join(providers.STATE, "voice_session.json")


def _models_dir(cfg=None):
    base = (cfg or {}).get("model_storage_path") or os.environ.get("AGX_MODELS_DIR") or DEFAULT_MODELS_DIR
    return os.path.abspath(os.path.expanduser(str(base)))


def voice_config():
    cfg = {
        "activation_mode": "push_to_talk",
        "stt_provider": "auto",
        "stt_model": DEFAULT_STT_MODEL,
        "local_stt_model": DEFAULT_LOCAL_STT_MODEL,
        "stt_language": DEFAULT_STT_LANGUAGE,
        "tts_provider": "auto",
        "tts_engine": "auto",
        "tts_model": DEFAULT_KOKORO_MODEL,
        "model_storage_path": _models_dir(),
        "device": os.environ.get("AGX_VOICE_DEVICE", "auto"),
        "compute_type": os.environ.get("AGX_VOICE_COMPUTE", "auto"),
        "gpu_reserve_mb": providers.gpu_reserve_mb() if hasattr(providers, "gpu_reserve_mb") else 768,
        "sample_rate": 16000,
        "vad_threshold": 0.014,
        "vad_threshold_pcm": 260.0,
        "vad_silence_ms": 900,
        "voice": "",                       # the engine's own default
        "speech_rate": 1.0,
        "verbosity": "concise",
        "chunk_size": 140,
        "offline_mode": False,
        "cloud_fallback": True,
        "session_timeout_s": 300,
        "mic_device_id": "",
        "spoken_notifications": False,
        "offline_fallback": True,
    }
    try:
        with open(_voice_cfg_path(), encoding="utf-8") as fh:
            loaded = json.load(fh)
        if isinstance(loaded, dict):
            if loaded.get("v", 1) < 2 and loaded.get("tts_model") == "kokoro-v1.0.int8":
                loaded.pop("tts_model")               # saved with everything else when int8 was the default, not a choice
            cfg.update(loaded)
    except (OSError, ValueError):
        pass
    if cfg.get("tts_provider") and cfg["tts_provider"] != "auto" and cfg.get("tts_engine") == "auto":
        cfg["tts_engine"] = cfg["tts_provider"]
    if cfg.get("tts_engine") and cfg["tts_engine"] != "auto" and cfg.get("tts_provider") == "auto":
        cfg["tts_provider"] = cfg["tts_engine"]
    return cfg


def set_voice_config(updates):
    cfg = voice_config()
    u = dict(updates or {})
    if "activation_mode" in u and u["activation_mode"] in ACTIVATION_MODES:
        cfg["activation_mode"] = u["activation_mode"]
    if "verbosity" in u and u["verbosity"] in VERBOSITY_MODES:
        cfg["verbosity"] = u["verbosity"]
    if "speech_rate" in u:
        try:
            cfg["speech_rate"] = round(max(0.6, min(1.8, float(u["speech_rate"]))), 2)
        except (TypeError, ValueError):
            pass
    if "chunk_size" in u:
        try:
            cfg["chunk_size"] = max(60, min(400, int(u["chunk_size"])))
        except (TypeError, ValueError):
            pass
    if "vad_silence_ms" in u:
        try:
            cfg["vad_silence_ms"] = max(350, min(3000, int(u["vad_silence_ms"])))
        except (TypeError, ValueError):
            pass
    if "vad_threshold" in u:
        try:
            cfg["vad_threshold"] = round(max(0.004, min(0.25, float(u["vad_threshold"]))), 4)
        except (TypeError, ValueError):
            pass
    if "vad_threshold_pcm" in u:
        try:
            cfg["vad_threshold_pcm"] = round(max(60.0, min(4000.0, float(u["vad_threshold_pcm"]))), 1)
        except (TypeError, ValueError):
            pass
    if "gpu_reserve_mb" in u:
        try:
            cfg["gpu_reserve_mb"] = max(256, min(4096, int(u["gpu_reserve_mb"])))
        except (TypeError, ValueError):
            pass
    if "session_timeout_s" in u:
        try:
            cfg["session_timeout_s"] = max(30, min(3600, int(u["session_timeout_s"])))
        except (TypeError, ValueError):
            pass
    if "sample_rate" in u:
        try:
            sr = int(u["sample_rate"])
            if sr in (8000, 16000, 22050, 24000, 44100, 48000):
                cfg["sample_rate"] = sr
        except (TypeError, ValueError):
            pass
    str_keys = (
        "voice", "tts_engine", "tts_provider", "tts_model", "stt_provider",
        "stt_model", "local_stt_model", "stt_language", "model_storage_path",
        "device", "compute_type", "mic_device_id",
    )
    for k in str_keys:
        if k in u and u[k] is not None:
            cfg[k] = str(u[k]).strip()
    if "tts_provider" in u and "tts_engine" not in u:
        cfg["tts_engine"] = cfg["tts_provider"]
    elif "tts_engine" in u and "tts_provider" not in u:
        cfg["tts_provider"] = cfg["tts_engine"]
    for bk in ("spoken_notifications", "offline_fallback", "offline_mode", "cloud_fallback"):
        if bk in u:
            cfg[bk] = bool(u[bk])
    cfg["v"] = 2
    os.makedirs(providers.STATE, exist_ok=True)
    tmp = _voice_cfg_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
    os.replace(tmp, _voice_cfg_path())
    return cfg


def available_voices():
    return {
        "kokoro": list(KOKORO_VOICES),
        "edge-tts": list(EDGE_VOICES),
        "groq": list(GROQ_VOICES),
        "offline": ["espeak-ng"] if _which("espeak-ng", "espeak") else [],
        "stt_models": ["small.en", "medium.en", "large-v3", "whisper-large-v3", "whisper-large-v3-turbo"],
        "tts_models": ["kokoro-v1.0", "kokoro-v1.0.int8"],
        "languages": ["en", "auto"],
    }


class VoiceSessionError(RuntimeError):
    pass


class VoiceSessionManager:
    """Explicit single-active conversational voice state machine with recovery & cancellation."""

    def __init__(self):
        self._lock = threading.RLock()
        self._sessions = {}
        self._active_id = ""
        self._load_persisted()

    def _load_persisted(self):
        try:
            with open(_voice_session_path(), encoding="utf-8") as f:
                snap = json.load(f)
            if isinstance(snap, dict) and snap.get("session_id"):
                st = str(snap.get("state") or "IDLE").upper()
                if st not in VOICE_STATES:
                    st = "IDLE"
                if st not in ("IDLE", "CLOSED"):
                    snap["recovered_from"] = st
                    snap["state"] = "RECOVERING"
                    snap["active_run_id"] = ""
                    snap["updated_at"] = time.time()
                self._sessions[snap["session_id"]] = snap
                if snap["state"] != "CLOSED":
                    self._active_id = snap["session_id"]
        except (OSError, ValueError):
            pass

    def _persist(self, sess):
        try:
            os.makedirs(providers.STATE, exist_ok=True)
            tmp = _voice_session_path() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(sess, f, indent=2)
            os.replace(tmp, _voice_session_path())
        except OSError:
            pass

    def _sync_hud(self, state, detail="", level=0.0):
        st_map = {
            "IDLE": "idle",
            "CONNECTING": "starting",
            "LISTENING": "listening",
            "SPEECH_DETECTED": "listening",
            "TRANSCRIBING": "thinking",
            "THINKING": "thinking",
            "SPEAKING": "speaking",
            "INTERRUPTED": "interrupted",
            "RECOVERING": "recovering",
            "ERROR": "error",
            "CLOSED": "idle",
        }
        try:
            import hud
            hud.set_voice_state(st_map.get(state, "idle"), detail=detail, level=level)
        except Exception:
            pass
        try:
            import security
            security.emit_os_event("voice.state", {"state": state, "detail": str(detail or "")[:100]}, agent="voice")
        except Exception:
            pass

    def expire_stale(self, timeout_s=None):
        cfg = voice_config()
        ttl = float(timeout_s if timeout_s is not None else (cfg.get("session_timeout_s") or 300))
        now = time.time()
        closed_ids = []
        with self._lock:
            for sid, sess in list(self._sessions.items()):
                if sess["state"] not in ("IDLE", "CLOSED") and (now - float(sess.get("updated_at") or 0)) > ttl:
                    sess["state"] = "CLOSED"
                    sess["close_reason"] = "session timeout"
                    sess["updated_at"] = now
                    if self._active_id == sid:
                        self._active_id = ""
                    closed_ids.append(sid)
                    self._persist(sess)
        if closed_ids:
            self._sync_hud("CLOSED", detail="session timeout")
        return closed_ids

    def start_session(self, session_id=None, client_id="web", chat_id="", stt_model="", tts_model="", mode="", device=""):
        self.expire_stale()
        now = time.time()
        cfg = voice_config()
        act_mode = str(mode or cfg.get("activation_mode") or "continuous")[:40]
        mic_dev = str(device or cfg.get("mic_device_id") or "")[:120]
        superseded_run = ""
        superseded = False
        with self._lock:
            if self._active_id and self._active_id in self._sessions:
                prev = self._sessions[self._active_id]
                if prev["state"] != "CLOSED" and (not session_id or self._active_id != session_id):
                    superseded = True
                    superseded_run = str(prev.get("active_run_id") or "")
                    prev["state"] = "CLOSED"
                    prev["active_run_id"] = ""
                    prev["close_reason"] = "superseded by new session"
                    prev["updated_at"] = now
                    prev["epoch"] = int(prev.get("epoch", 0)) + 1
                    self._persist(prev)
            sid = str(session_id or f"vs_{int(now * 1000)}_{os.urandom(2).hex()}")[:64]
            sess = self._sessions.get(sid)
            if sess and sess.get("state") != "CLOSED":
                prev_st = sess["state"]
                sess["state"] = "RECOVERING" if prev_st != "IDLE" else "CONNECTING"
                sess["updated_at"] = now
            else:
                sess = {
                    "session_id": sid,
                    "client_id": str(client_id or "web")[:40],
                    "chat_id": str(chat_id or "")[:64],
                    "mode": act_mode,
                    "device": mic_dev,
                    "state": "IDLE",
                    "epoch": int(current_epoch()),
                    "turns": 0,
                    "barge_ins": 0,
                    "paused": False,
                    "muted": False,
                    "active_run_id": "",
                    "selected_stt_model": stt_model or cfg.get("local_stt_model") or cfg.get("stt_model"),
                    "selected_tts_model": tts_model or cfg.get("tts_model") or DEFAULT_KOKORO_MODEL,
                    "stt_device": cfg.get("device") or "auto",
                    "last_partial": "",
                    "last_transcript": "",
                    "last_metrics": {},
                    "error": "",
                    "created_at": now,
                    "updated_at": now,
                }
            self._sessions[sid] = sess
            self._active_id = sid
            self._persist(sess)
            snap = dict(sess)
        if superseded:
            try:
                stop_speaking()
            except Exception:
                pass
            if superseded_run:
                try:
                    import security
                    security.request_cancel(superseded_run, "superseded by new session")
                except Exception:
                    pass
        self._sync_hud(snap["state"], detail=f"session {sid}")
        return snap

    def transition(self, session_id, new_state, detail="", error="", active_run_id=None, **meta):
        target = str(new_state or "").upper()
        if target not in VOICE_STATES:
            raise VoiceSessionError(f"invalid voice session state: {target}")
        now = time.time()
        with self._lock:
            sess = self._sessions.get(session_id)
            if not sess:
                sess = self.start_session(session_id=session_id)
                sess = self._sessions[session_id]
            cur = sess["state"]
            if target != cur and target not in _VOICE_TRANSITIONS.get(cur, set()):
                raise VoiceSessionError(f"invalid voice transition {cur} -> {target}")
            sess["state"] = target
            sess["updated_at"] = now
            if error or target == "ERROR":
                sess["error"] = str(error or detail or "")[:200]
            elif target != "ERROR":
                sess["error"] = ""
            if active_run_id is not None:
                sess["active_run_id"] = str(active_run_id or "")[:64]
            for k, v in meta.items():
                if v is not None:
                    sess[k] = v
            if target == "CLOSED" and self._active_id == session_id:
                self._active_id = ""
            self._persist(sess)
            snap = dict(sess)
        self._sync_hud(target, detail=detail or error)
        return snap

    def get_session(self, session_id=None):
        self.expire_stale()
        with self._lock:
            sid = session_id or self._active_id
            if not sid:
                return None
            s = self._sessions.get(sid)
            return dict(s) if s else None

    def recover_session(self, session_id=None, detail="recovered"):
        old_run_id = ""
        with self._lock:
            sid = session_id or self._active_id
            sess = self._sessions.get(sid) if sid else None
            if not sess:
                return None
            old_run_id = sess.get("active_run_id") or ""
            if sess["state"] in ("RECOVERING", "ERROR", "CONNECTING", "TRANSCRIBING", "THINKING", "SPEAKING", "SPEECH_DETECTED", "INTERRUPTED") or old_run_id:
                sess["state"] = "LISTENING" if not sess.get("paused") else "IDLE"
                sess["active_run_id"] = ""
                sess["updated_at"] = time.time()
                self._persist(sess)
            snap = dict(sess)
        if old_run_id:
            try:
                import security
                security.request_cancel(old_run_id, reason="session recovered")
            except Exception:
                pass
            stop_speaking()
        self._sync_hud(snap["state"], detail=detail)
        return snap

    def interrupt(self, session_id=None, reason="barge-in", detail=None):
        why = str(detail or reason or "barge-in")
        run_id = ""
        with self._lock:
            sid = session_id or self._active_id
            sess = self._sessions.get(sid) if sid else None
            if sess:
                sess["barge_ins"] = int(sess.get("barge_ins", 0)) + 1
                run_id = sess.get("active_run_id") or ""
                if sess["state"] != "CLOSED":
                    sess["state"] = "INTERRUPTED"
                sess["updated_at"] = time.time()
                self._persist(sess)
        killed = stop_speaking()
        if run_id:
            try:
                import security
                security.request_cancel(run_id, reason=why)
            except Exception:
                pass
        with self._lock:
            sess = self._sessions.get(sid) if sid else None
            if sess:
                sess["epoch"] = current_epoch()
                sess["active_run_id"] = ""
                self._persist(sess)
                snap = dict(sess)
            else:
                snap = {"session_id": sid or "", "state": "INTERRUPTED", "epoch": current_epoch()}
        snap["stopped"] = bool(killed)
        self._sync_hud("INTERRUPTED", detail=why)
        return snap

    def close_session(self, session_id=None, reason="ended", detail=None):
        why = str(detail or reason or "ended")
        sid = session_id or self._active_id
        if sid:
            self.interrupt(sid, reason=why)
        with self._lock:
            sess = self._sessions.get(sid) if sid else None
            if sess:
                sess["state"] = "CLOSED"
                sess["close_reason"] = why
                sess["active_run_id"] = ""
                sess["updated_at"] = time.time()
                self._persist(sess)
                snap = dict(sess)
            else:
                snap = {"session_id": sid or "", "state": "CLOSED"}
            if self._active_id == sid:
                self._active_id = ""
        self._sync_hud("CLOSED", detail=why)
        return snap



SESSIONS = VoiceSessionManager()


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


def _voice_offline(cfg=None):
    c = cfg or voice_config()
    return bool(c.get("offline_mode")) or (providers.is_offline() if hasattr(providers, "is_offline") else False)


def _has_edge_tts():
    return bool(shutil.which("edge-tts")) or _has_pkg("edge_tts")


def _has_faster_whisper():
    return _has_pkg("faster_whisper")


def _whisper_cli_bin():
    return _which("whisper-cli", "whisper-cpp", "main")


def _piper_ready():
    return bool(DEFAULT_PIPER_VOICE and (shutil.which("piper") or _has_pkg("piper")))


def _kokoro_ready():
    mp, _vp = _kokoro_paths()
    return bool(mp and (_has_pkg("kokoro") or _has_pkg("kokoro_onnx")))


def _has_silero_vad():
    return _has_pkg("silero_vad")


def _has_openwakeword():
    return _has_pkg("openwakeword")


def _wyoming_url(kind="stt"):
    env = "AGX_WYOMING_STT" if kind == "stt" else "AGX_WYOMING_TTS"
    return (os.environ.get(env) or "").strip()


def list_installed_models(cfg=None):
    """Inspect external speech model directory (~/.local/share/agx/models) and return installed assets."""
    c = cfg or voice_config()
    base = _models_dir(c)
    manifest_p = os.path.join(base, "manifest.json")
    manifest = {}
    try:
        with open(manifest_p, encoding="utf-8") as fh:
            manifest = json.load(fh)
    except (OSError, ValueError):
        manifest = {}

    whisper_dir = os.path.join(base, "whisper")
    whisper_installed = {}
    if os.path.isdir(whisper_dir):
        for name in sorted(os.listdir(whisper_dir)):
            p = os.path.join(whisper_dir, name)
            if os.path.isdir(p) and os.path.isfile(os.path.join(p, "model.bin")):
                total = 0
                for root, _dirs, files in os.walk(p):
                    for fn in files:
                        try:
                            total += os.path.getsize(os.path.join(root, fn))
                        except OSError:
                            pass
                whisper_installed[name] = {
                    "path": p,
                    "bytes": total,
                    "est_vram_mb": WHISPER_VRAM_EST_MB.get(name, 650),
                }

    kokoro_dir = os.path.join(base, "kokoro")
    kokoro_installed = {}
    if os.path.isdir(kokoro_dir):
        for fn in sorted(os.listdir(kokoro_dir)):
            fp = os.path.join(kokoro_dir, fn)
            if os.path.isfile(fp) and fn.endswith((".onnx", ".bin")):
                try:
                    sz = os.path.getsize(fp)
                except OSError:
                    sz = 0
                kokoro_installed[fn] = {"path": fp, "bytes": sz}

    return {
        "models_dir": base,
        "manifest_path": manifest_p if os.path.isfile(manifest_p) else "",
        "manifest": manifest,
        "whisper": whisper_installed,
        "kokoro": kokoro_installed,
    }


def model_status():
    """Return full AGX 3.1 voice model inventory, active loaded state, and GPU VRAM governor stats."""
    cfg = voice_config()
    inv = list_installed_models(cfg)
    km, kv = _kokoro_paths(cfg)
    w_req = cfg.get("local_stt_model") or DEFAULT_LOCAL_STT_MODEL
    w_path = local_whisper_path(w_req, cfg=cfg)
    return {
        "models_dir": inv["models_dir"],
        "installed": inv,
        "stt": {
            "provider": cfg.get("stt_provider", "auto"),
            "configured_local_model": w_req,
            "configured_cloud_model": cfg.get("stt_model", DEFAULT_STT_MODEL),
            "local_path": w_path,
            "local_ready": bool(_has_faster_whisper() and w_path),
            "loaded": _WHISPER_MODEL is not None,
            "loaded_meta": dict(_WHISPER_META) if _WHISPER_MODEL is not None else {},
            "est_vram_mb": WHISPER_VRAM_EST_MB.get(w_req, 650),
        },
        "tts": {
            "provider": cfg.get("tts_provider", "auto"),
            "configured_model": cfg.get("tts_model", DEFAULT_KOKORO_MODEL),
            "kokoro_model": km,
            "kokoro_voices": kv,
            "kokoro_ready": _kokoro_ready(),
            "loaded": _KOKORO_INST is not None,
            "device": _KOKORO_RUN["device"],
            "gpu_runtime": os.path.isdir(gpu_runtime_dir()),
            "est_vram_mb": KOKORO_VRAM_MB if _KOKORO_RUN["device"] == "cuda" else 0,
            "qwen3_tts": dict(QWEN3_TTS_EVALUATION),
        },
        "gpu": providers.gpu_stats() if hasattr(providers, "gpu_stats") else None,
        "vram_allocations": providers.vram_allocations() if hasattr(providers, "vram_allocations") else {},
    }


def health_check():
    """Return structured voice subsystem readiness, device/CUDA state, and session diagnostics."""
    st = status()
    ms = model_status()
    cuda_libs = _preload_cuda_libs()
    sess = SESSIONS.get_session()
    stt_ok = bool(st.get("stt_engines"))
    tts_ok = bool(st.get("tts"))
    return {
        "ok": stt_ok and tts_ok,
        "stt_ready": stt_ok,
        "tts_ready": tts_ok,
        "local_first_ready": bool(ms["stt"]["local_ready"] and ms["tts"]["kokoro_ready"]),
        "offline_mode": _voice_offline(),
        "cuda_libs_loaded": len(cuda_libs),
        "session": sess,
        "status": st,
        "models": ms,
        "timestamp": time.time(),
    }


def status():
    """Return a dict describing available recording, VAD, wake-word, STT, TTS, VRAM, and session state."""
    cfg = voice_config()
    offline = _voice_offline(cfg)
    cloud_ok = (not offline) and bool(cfg.get("cloud_fallback", True))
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
    if groq_key and cloud_ok:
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
    if edge and cloud_ok:
        tts_chain.append("edge-tts")
    if groq_key and cloud_ok:
        tts_chain.append("groq")
    if espeak:
        tts_chain.append("espeak-ng")

    hud_st = {}
    try:
        import hud
        hud_st = hud.get_voice_state()
    except Exception:
        pass

    gpu = providers.gpu_stats() if hasattr(providers, "gpu_stats") else None
    sess = SESSIONS.get_session() if "SESSIONS" in globals() else {}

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
        "offline": offline,
        "gpu": gpu,
        "local_stt_model": cfg.get("local_stt_model", DEFAULT_LOCAL_STT_MODEL),
        "local_stt_ready": bool(_has_faster_whisper() and local_whisper_path(cfg.get("local_stt_model"), cfg=cfg)),
        "kokoro_ready": _kokoro_ready(),
        "voices": available_voices(),
        "voice_config": cfg,
        "session": sess,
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


_SAY = (                                     # signs a speech engine skips or spells out, as people say them
    (r"(?<=\d)\s*°\s*C\b", " degrees Celsius"), (r"(?<=\d)\s*°\s*F\b", " degrees Fahrenheit"), (r"(?<=\d)\s*°", " degrees"),
    (r"\bkm/h\b", "kilometres an hour"), (r"\bm/s\b", "metres a second"), (r"\bmph\b", "miles an hour"),
    (r"(?<=\d)\s*[\u2013-]\s*(?=\d+(?:\.\d+)?(?:\s*(?:%|percent|degrees|kilo|metre|mile|hour|minute|second|day|week|month|year|people|times|GB|MB|km|kg)))", " to "),
    (r"(?:≈|~)\s*(?=\d)", "about "), (r"(?<=\d)\s*%", " percent"), (r"\s*×\s*(?=\d)", " times "), (r"\s*[→⇒]\s*", " to "),
    (r"(?<=\d)[\u00a0\u202f\u2009](?=\d{3}(?!\d))", ","),                            # 384 400 -> 384,400
    (r"\be\.g\.,?", "for example,"), (r"\bi\.e\.,?", "that is,"), (r"\s&\s", " and "), (r"[\u2010\u2011]", "-"), (r"[\u00a0\u202f\u2009]", " "),
)


def clean_for_speech(text):
    """Strip markdown, URLs, citations, debug markers, and code blocks so TTS reads naturally."""
    if not text:
        return ""
    s = re.sub(r"```[\s\S]*?```", " I put the code on screen. ", text)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    s = re.sub(r"!\[[^\]]*\]\([^)]+\)", "", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    s = re.sub(r"【[^】]*】", "", s)
    s = re.sub(r"\[(?:tool|step|trace|source|cite|debug)[^\]]*\]", "", s, flags=re.I)
    s = re.sub(r"https?://\S+", "", s)
    s = re.sub(r"^#{1,6}\s+", "", s, flags=re.M)
    for pat, said in _SAY:
        s = re.sub(pat, said, s)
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
    from agx_env.platforms.audio import record_command

    return record_command(out_path, rate=rate)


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


def record_vad(out_path, rate=16000, threshold=260.0, silence_sec=1.0, max_sec=20.0, partial_text="", on_level=None, stop=None):
    """Record 16 kHz mono raw s16le PCM from mic with adaptive RMS voice-activity detection.
    `on_level(rms)` hears the loudness of every 100 ms read (for a meter); `stop()` returning true ends the
    recording at the next read and returns "" (nothing is kept)."""
    if shutil.which("pw-record"):
        cmd = ["pw-record", "--rate", str(rate), "--channels", "1", "--format", "s16", "--container", "raw", "-"]
    elif shutil.which("arecord"):
        cmd = ["arecord", "-q", "-f", "S16_LE", "-r", str(rate), "-c", "1", "-t", "raw", "-"]
    else:
        raise RuntimeError("Auto-VAD requires pw-record or arecord.")

    from agx_env.interfaces.voice_runtime import evaluate_turn_endpoint

    chunk_bytes = int(rate * 0.1) * 2  # 100 ms of 16-bit mono s16le PCM
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    frames = []
    heard_speech = False
    silent_chunks = 0
    noise_samples = []
    eff_threshold = float(threshold or 260.0)
    ep_info = evaluate_turn_endpoint(partial_text, silence_sec * 1000.0, base_delay_ms=max(350.0, float(silence_sec) * 1000.0))
    silence_limit = max(1, int((ep_info.get("wait_ms") or (silence_sec * 1000.0)) / 100.0))
    max_chunks = max(10, int(max_sec / 0.1))

    try:
        for idx in range(max_chunks):
            if stop is not None and stop():
                heard_speech = False
                break
            buf = proc.stdout.read(chunk_bytes)
            if not buf:
                break
            level = pcm_rms(buf)
            if on_level is not None:
                try:
                    on_level(level)
                except Exception:
                    pass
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


_WHISPER_LOCK = threading.RLock()
_WARMUP_LOCK = threading.Lock()
_SHUTDOWN_EV = threading.Event()
_WHISPER_MODEL = None
_WHISPER_KEY = None
_WHISPER_META = {}
_CUDA_LIBS = []


def _preload_cuda_libs():
    """Preload PyPI nvidia CUDA runtime libraries cleanly across Windows (add_dll_directory) and Linux (RTLD_GLOBAL)."""
    global _CUDA_LIBS
    if _CUDA_LIBS:
        return list(_CUDA_LIBS)
    from agx_env.platforms.gpu import preload_cuda_libraries

    _CUDA_LIBS = preload_cuda_libraries()
    return list(_CUDA_LIBS)


def local_whisper_path(model_name=None, cfg=None):
    """Return local Faster-Whisper model directory if installed on disk, else ''."""
    req = str(model_name or (cfg or voice_config()).get("local_stt_model") or DEFAULT_LOCAL_STT_MODEL).strip()
    if not req:
        return ""
    if os.path.isdir(req) and os.path.isfile(os.path.join(req, "model.bin")):
        return req
    wdir = os.path.join(_models_dir(cfg), "whisper")
    direct = os.path.join(wdir, req)
    if os.path.isdir(direct) and os.path.isfile(os.path.join(direct, "model.bin")):
        return direct
    for snap in sorted(glob.glob(os.path.join(wdir, f"models--Systran--faster-whisper-{req}", "snapshots", "*"))):
        if os.path.isdir(snap) and os.path.isfile(os.path.join(snap, "model.bin")):
            return snap
    return ""


def unload_stt_model():
    """Release cached Faster-Whisper model and its governor allocation."""
    global _WHISPER_MODEL, _WHISPER_KEY, _WHISPER_META
    with _WHISPER_LOCK:
        was_loaded = _WHISPER_MODEL is not None
        _WHISPER_MODEL = None
        _WHISPER_KEY = None
        _WHISPER_META = {}
    try:
        providers.release_vram_allocation("voice_stt")
    except Exception:
        pass
    if was_loaded:
        gc.collect()
    return was_loaded


def unload_models(shutting_down=False):
    """Unload both local STT and local TTS speech models (shutdown / VRAM relief)."""
    if shutting_down:
        _SHUTDOWN_EV.set()
    acquired = _WARMUP_LOCK.acquire(timeout=10.0)
    try:
        u_stt = unload_stt_model()
        u_tts = unload_tts_model()
    finally:
        if acquired:
            _WARMUP_LOCK.release()
    return {"stt_unloaded": u_stt, "tts_unloaded": u_tts}


def _resolve_whisper_spec(model=None, cfg=None):
    c = cfg or voice_config()
    req = str(model or os.environ.get("AGX_WHISPER_MODEL") or c.get("local_stt_model") or DEFAULT_LOCAL_STT_MODEL).strip()
    if req.startswith("whisper-large"):
        req = str(c.get("local_stt_model") or DEFAULT_LOCAL_STT_MODEL).strip()
    est_mb = int(WHISPER_VRAM_EST_MB.get(req, 650))
    local_dir = local_whisper_path(req, cfg=c)
    return req, local_dir, est_mb


def _load_whisper_model(model=None, cfg=None):
    """Load or return cached Faster-Whisper model governed by RTX 3070 Ti VRAM headroom."""
    global _WHISPER_MODEL, _WHISPER_KEY, _WHISPER_META
    _used()
    c = cfg or voice_config()
    req, local_dir, est_mb = _resolve_whisper_spec(model=model, cfg=c)
    offline = _voice_offline(c)
    allow_hub = os.environ.get("AGX_WHISPER_ALLOW_HUB") == "1" and not offline
    if not local_dir and not allow_hub:
        raise FileNotFoundError(
            f"Faster-Whisper model '{req}' is not installed under {os.path.join(_models_dir(c), 'whisper')}. "
            f"Run scripts/install_voice_models.py --download --whisper {req}"
        )
    source = local_dir or req
    req_dev = (os.environ.get("AGX_VOICE_DEVICE") or c.get("device") or "auto").strip().lower()
    req_ctype = (os.environ.get("AGX_VOICE_COMPUTE") or c.get("compute_type") or "auto").strip().lower()

    with _WHISPER_LOCK:
        if _WHISPER_MODEL is not None and _WHISPER_KEY and _WHISPER_KEY[0] == source:
            if req_dev == "auto" or _WHISPER_META.get("device") == req_dev:
                return _WHISPER_MODEL, dict(_WHISPER_META)

        from faster_whisper import WhisperModel  # type: ignore

        # Release previous Whisper instance before VRAM check / replacement
        if _WHISPER_MODEL is not None:
            _WHISPER_MODEL = None
            _WHISPER_KEY = None
            _WHISPER_META = {}
            try:
                providers.release_vram_allocation("voice_stt")
            except Exception:
                pass
            gc.collect()

        dev = req_dev
        reason = ""
        if dev in ("auto", "cuda"):
            _preload_cuda_libs()
            headroom = providers.ensure_vram_headroom(
                est_mb,
                exclude_components=("voice_stt",),
                allow_unload_ollama=True,
            )
            if headroom.get("gpu_present") and headroom.get("device_recommendation") == "cuda" and headroom.get("ok"):
                dev = "cuda"
                ctype = "int8_float16" if req_ctype == "auto" else req_ctype
            else:
                reason = headroom.get("reason") or "insufficient VRAM headroom"
                if req_dev == "cuda":
                    raise RuntimeError(f"Insufficient VRAM for Whisper '{req}' ({est_mb} MB needed): {reason}")
                dev = "cpu"
                ctype = "int8" if req_ctype == "auto" else req_ctype
        else:
            dev = "cpu"
            ctype = "int8" if req_ctype == "auto" else req_ctype

        t0 = time.monotonic()
        cpu_threads = min(8, os.cpu_count() or 4)
        try:
            inst = WhisperModel(
                source,
                device=dev,
                compute_type=ctype,
                cpu_threads=cpu_threads,
                local_files_only=not allow_hub,
            )
        except Exception as cuda_err:
            if dev == "cuda" and req_dev == "auto":
                reason = f"CUDA init fallback ({cuda_err})"
                dev = "cpu"
                ctype = "int8"
                try:
                    inst = WhisperModel(
                        source,
                        device="cpu",
                        compute_type="int8",
                        cpu_threads=cpu_threads,
                        local_files_only=not allow_hub,
                    )
                except Exception:
                    _WHISPER_MODEL = None
                    _WHISPER_KEY = None
                    _WHISPER_META = {}
                    providers.release_vram_allocation("voice_stt")
                    raise
            else:
                _WHISPER_MODEL = None
                _WHISPER_KEY = None
                _WHISPER_META = {}
                providers.release_vram_allocation("voice_stt")
                raise

        load_ms = round((time.monotonic() - t0) * 1000, 1)
        alloc_mb = est_mb if dev == "cuda" else 0
        _WHISPER_MODEL = inst
        _WHISPER_KEY = (source, dev, ctype)
        _WHISPER_META = {
            "model": req,
            "path": source,
            "device": dev,
            "compute_type": ctype,
            "est_vram_mb": alloc_mb,
            "load_ms": load_ms,
            "fallback_reason": reason,
        }
        try:
            providers.register_vram_allocation(
                "voice_stt",
                req,
                alloc_mb,
                device=dev,
                unload_cb=unload_stt_model,
            )
        except Exception:
            pass
        return _WHISPER_MODEL, dict(_WHISPER_META)


def _decode_audio_mono_16k(audio_bytes):
    """Decode WAV (any rate/channels) or compressed audio into 16 kHz mono float32 ndarray."""
    if not audio_bytes:
        return None
    try:
        import numpy as np  # type: ignore
    except ImportError:
        return None

    if audio_bytes[:4] == b"RIFF" and audio_bytes[8:12] == b"WAVE":
        try:
            with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
                nc = wf.getnchannels()
                sw = wf.getsampwidth()
                sr = wf.getframerate()
                pcm = wf.readframes(wf.getnframes())
            if not pcm:
                return np.zeros((0,), dtype="float32")
            if sw == 1:
                samples = (np.frombuffer(pcm, dtype="uint8").astype("float32") - 128.0) / 128.0
            elif sw == 2:
                samples = np.frombuffer(pcm, dtype="<i2").astype("float32") / 32768.0
            elif sw == 4:
                samples = np.frombuffer(pcm, dtype="<i4").astype("float32") / 2147483648.0
            else:
                return None
            if nc > 1:
                samples = samples[: (len(samples) // nc) * nc].reshape(-1, nc).mean(axis=1)
            if sr and sr != 16000 and len(samples) > 1:
                ratio = float(sr) / 16000.0
                out_n = max(1, int(len(samples) / ratio))
                idx = np.arange(out_n, dtype="float32") * ratio
                i0 = np.clip(np.floor(idx).astype("int64"), 0, len(samples) - 1)
                i1 = np.clip(i0 + 1, 0, len(samples) - 1)
                frac = idx - i0
                samples = (samples[i0] * (1.0 - frac) + samples[i1] * frac).astype("float32")
            return np.ascontiguousarray(samples, dtype="float32")
        except Exception:
            return None

    try:
        import av  # type: ignore
        resampler = av.audio.resampler.AudioResampler(format="s16", layout="mono", rate=16000)
        parts = []
        with av.open(io.BytesIO(audio_bytes), mode="r") as container:
            for frame in container.decode(audio=0):
                for rf in resampler.resample(frame):
                    parts.append(rf.to_ndarray().reshape(-1))
            for rf in resampler.resample(None):
                parts.append(rf.to_ndarray().reshape(-1))
        if not parts:
            return np.zeros((0,), dtype="float32")
        pcm16 = np.concatenate(parts)
        return np.ascontiguousarray(pcm16.astype("float32") / 32768.0)
    except Exception:
        return None


def _stt_faster_whisper(audio_bytes, language="", filename="audio.wav", model=None,
                        prompt=DEFAULT_STT_PROMPT, partial=False):
    if _SHUTDOWN_EV.is_set():
        raise RuntimeError("voice shutdown in progress")
    arr = _decode_audio_mono_16k(audio_bytes)
    lang = language or None
    beam = 1 if partial else 3
    best = 1 if partial else 3
    vad = False if partial else True
    kwargs = {
        "language": lang,
        "beam_size": beam,
        "best_of": best,
        "vad_filter": vad,
        "condition_on_previous_text": False if partial else True,
        "temperature": 0.0,
    }
    if prompt:
        kwargs["initial_prompt"] = prompt[:440]

    def _collect(segs):
        kept = []
        for s in segs:
            txt = (getattr(s, "text", "") or "").strip()
            if not txt:
                continue
            nsp = float(getattr(s, "no_speech_prob", 0.0) or 0.0)
            alp = float(getattr(s, "avg_logprob", -0.2) or -0.2)
            if nsp > 0.85 and alp < -1.25:
                continue
            kept.append(txt)
        return " ".join(kept).strip()

    if arr is not None:
        if len(arr) < 400:
            return ""
        with _WHISPER_LOCK:
            if _SHUTDOWN_EV.is_set():
                raise RuntimeError("voice shutdown in progress")
            inst, _meta = _load_whisper_model(model=model)
            segs, _ = inst.transcribe(arr, **kwargs)
            return _collect(segs)

    ext = os.path.splitext(filename)[1] or ".wav"
    with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tf:
        tf.write(audio_bytes)
        tmp = tf.name
    try:
        with _WHISPER_LOCK:
            if _SHUTDOWN_EV.is_set():
                raise RuntimeError("voice shutdown in progress")
            inst, _meta = _load_whisper_model(model=model)
            segs, _ = inst.transcribe(tmp, **kwargs)
            return _collect(segs)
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
    headers = {"Content-Type": f"multipart/form-data; boundary={boundary}", "User-Agent": "agx/3.1"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(url, data=b"".join(parts), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
            return (data.get("text") or "").strip()
    except urllib.error.HTTPError as e:
        msg = e.read().decode("utf-8", "replace")[:300]
        plain = {400: "That recording could not be read. Please say it again.", 401: "The key for listening was refused. Check it under Models & keys.",
                 403: "The key for listening was refused. Check it under Models & keys.", 413: "That recording is too long.",
                 429: "The free listening time is used up for the moment. Try again in a minute."}.get(e.code)
        raise RuntimeError(plain or f"Listening failed (HTTP {e.code}): {msg[:120]}") from e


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
    "thank you for watching.", "please subscribe", "like and subscribe",
    "subtitles by the amara.org community",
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


def warmup_models(load_stt=True, load_tts=True, cfg=None):
    """Warm up installed local Whisper + Kokoro models and verify end-to-end audio/STT health."""
    c = cfg or voice_config()
    with _WARMUP_LOCK:
        if _SHUTDOWN_EV.is_set():
            return {"ok": False, "aborted": "shutdown", "stt": {}, "tts": {}}
        out = {"ok": True, "stt": {}, "tts": {}, "vram_before": providers.gpu_stats(ttl=0.0)}
        sample_audio = b""
        if load_tts:
            try:
                t0 = time.monotonic()
                _k = _get_kokoro(c)
                load_ms = round((time.monotonic() - t0) * 1000, 1)
                t1 = time.monotonic()
                sample_audio, _, _ = _tts_kokoro_bytes("AGX voice warmup check.", voice=c.get("voice") or DEFAULT_KOKORO_VOICE, speed=1.0)
                synth_ms = round((time.monotonic() - t1) * 1000, 1)
                out["tts"] = {"ok": bool(sample_audio), "engine": "kokoro", "load_ms": load_ms, "synth_ms": synth_ms, "wav_bytes": len(sample_audio)}
            except Exception as e:
                out["tts"] = {"ok": False, "error": str(e)}
                out["ok"] = False

        if _SHUTDOWN_EV.is_set():
            out["ok"] = False
            out["aborted"] = "shutdown"
            return out

        if load_stt:
            try:
                _inst, meta = _load_whisper_model(cfg=c)
                trans_ms = None
                transcript = ""
                if sample_audio:
                    t2 = time.monotonic()
                    transcript = _stt_faster_whisper(sample_audio, language=c.get("stt_language") or "en")
                    trans_ms = round((time.monotonic() - t2) * 1000, 1)
                out["stt"] = {
                    "ok": True,
                    "engine": "faster-whisper",
                    "model": meta.get("model"),
                    "device": meta.get("device"),
                    "compute_type": meta.get("compute_type"),
                    "load_ms": meta.get("load_ms"),
                    "transcribe_ms": trans_ms,
                    "transcript": transcript,
                }
            except Exception as e:
                out["stt"] = {"ok": False, "error": str(e)}
                out["ok"] = False
        out["vram_after"] = providers.gpu_stats(ttl=0.0)
        return out


def transcribe_incremental(audio_bytes, partial=False, filename="audio.wav", content_type="audio/wav",
                           model=None, language=None, engine="auto", prompt=DEFAULT_STT_PROMPT):
    """Run incremental partial or final STT and return structured result + engine/latency telemetry."""
    t0 = time.monotonic()
    if not audio_bytes or _is_silent_wav(audio_bytes):
        return {"text": "", "final": not partial, "engine": "silence-gate", "model": "", "device": "", "ms": 0.0}

    cfg = voice_config()
    raw_lang = cfg.get("stt_language", DEFAULT_STT_LANGUAGE) if language is None else language
    lang = "" if str(raw_lang or "").strip().lower() in ("", "auto") else str(raw_lang).strip()
    eng = (engine if (engine and engine != "auto") else (cfg.get("stt_provider") or "auto")).lower()
    offline = _voice_offline(cfg)
    cloud_ok = (not offline) and bool(cfg.get("cloud_fallback", True))

    req_model = str(model or "").strip()
    local_mod = req_model if (req_model and not req_model.startswith("whisper-large")) else str(cfg.get("local_stt_model") or DEFAULT_LOCAL_STT_MODEL)
    cloud_mod = req_model if req_model.startswith(("whisper-large", "distil-whisper")) else str(cfg.get("stt_model") or DEFAULT_STT_MODEL)

    errors = []

    if eng in ("faster-whisper", "local") or (eng == "auto" and _has_faster_whisper()):
        try:
            txt = _clean_stt_text(_stt_faster_whisper(
                audio_bytes, language=lang, filename=filename, model=local_mod, prompt=prompt, partial=partial
            ))
            meta = dict(_WHISPER_META)
            return {
                "text": txt,
                "final": not partial,
                "engine": "faster-whisper",
                "model": meta.get("model") or local_mod,
                "device": meta.get("device") or "cpu",
                "ms": round((time.monotonic() - t0) * 1000, 1),
            }
        except Exception as e:
            errors.append(f"faster-whisper: {e}")
            if eng == "faster-whisper":
                raise RuntimeError(str(e)) from e

    if eng == "whisper.cpp" or (eng in ("auto", "local") and _whisper_cli_bin() and os.environ.get("AGX_WHISPER_CPP_MODEL")):
        try:
            txt = _clean_stt_text(_stt_whisper_cli(audio_bytes, language=lang, filename=filename))
            return {
                "text": txt, "final": not partial, "engine": "whisper.cpp",
                "model": os.path.basename(os.environ.get("AGX_WHISPER_CPP_MODEL", "")),
                "device": "cpu", "ms": round((time.monotonic() - t0) * 1000, 1),
            }
        except Exception as e:
            errors.append(f"whisper.cpp: {e}")
            if eng == "whisper.cpp":
                raise

    if eng == "wyoming" or (eng in ("auto", "local") and _wyoming_url("stt")):
        try:
            txt = _clean_stt_text(_stt_wyoming(audio_bytes, language=lang))
            return {
                "text": txt, "final": not partial, "engine": "wyoming",
                "model": "wyoming", "device": "remote", "ms": round((time.monotonic() - t0) * 1000, 1),
            }
        except Exception as e:
            errors.append(f"wyoming: {e}")
            if eng == "wyoming":
                raise

    if eng == "localai" or (eng in ("auto", "local") and providers.localai_up()):
        try:
            txt = _clean_stt_text(_stt_localai(audio_bytes, filename=filename, content_type=content_type, language=lang))
            return {
                "text": txt, "final": not partial, "engine": "localai",
                "model": "whisper-1", "device": "localai", "ms": round((time.monotonic() - t0) * 1000, 1),
            }
        except Exception as e:
            errors.append(f"localai: {e}")
            if eng == "localai":
                raise

    key = providers.key_for("groq")
    if eng == "groq" and not cloud_ok:
        raise RuntimeError("Offline mode is active; cloud STT 'groq' is disabled.")
    if (eng == "groq" or (eng == "auto" and cloud_ok)) and key:
        models_try = [cloud_mod]
        if cloud_mod != DEFAULT_STT_FALLBACK_MODEL:
            models_try.append(DEFAULT_STT_FALLBACK_MODEL)
        last_err = None
        for gm in models_try:
            try:
                txt = _clean_stt_text(
                    _multipart_audio_stt(GROQ_STT_URL, key, gm, audio_bytes, filename, content_type, lang, prompt=prompt)
                )
                return {
                    "text": txt, "final": not partial, "engine": "groq",
                    "model": gm, "device": "cloud", "ms": round((time.monotonic() - t0) * 1000, 1),
                }
            except RuntimeError as e:
                last_err = e
                continue
        raise last_err

    if errors:
        raise RuntimeError("No STT backend ready: " + "; ".join(errors))
    raise RuntimeError("No STT backend ready (install faster-whisper models, start LocalAI/Wyoming, or configure GROQ_API_KEY).")


def transcribe(audio_bytes, filename="audio.wav", content_type="audio/wav",
               model=None, language=None, engine="auto", prompt=DEFAULT_STT_PROMPT):
    """Transcribe audio via local Faster-Whisper CUDA/CPU, whisper.cpp, Wyoming, LocalAI, or Groq Whisper."""
    res = transcribe_incremental(
        audio_bytes, partial=False, filename=filename, content_type=content_type,
        model=model, language=language, engine=engine, prompt=prompt,
    )
    return res["text"]


transcribe._is_agx_default = True



def transcribe_file(path, model=None, language=None, engine="auto"):
    """Read an audio file from disk and transcribe it."""
    with open(path, "rb") as f:
        data = f.read()
    ext = os.path.splitext(path)[1].lower().lstrip(".") or "wav"
    ctype = {"wav": "audio/wav", "mp3": "audio/mpeg", "webm": "audio/webm",
             "ogg": "audio/ogg", "m4a": "audio/mp4"}.get(ext, "audio/wav")
    return transcribe(data, filename=f"audio.{ext}", content_type=ctype,
                      model=model, language=language, engine=engine)


_KOKORO_LOCK = threading.RLock()
_KOKORO_INST = None
_KOKORO_KEY = None


def _kokoro_paths(cfg=None):
    """Resolve local Kokoro model & voices paths (explicit env or auto-discovered)."""
    if "AGX_KOKORO_MODEL" in os.environ:
        env_m = (os.environ.get("AGX_KOKORO_MODEL") or "").strip()
        if not env_m:
            return "", ""
        env_v = (os.environ.get("AGX_KOKORO_VOICES") or "").strip() or os.path.join(os.path.dirname(env_m), "voices-v1.0.bin")
        if os.path.isfile(env_m) and os.path.isfile(env_v):
            return env_m, env_v
        return "", ""

    c = cfg or voice_config()
    root = os.path.join(_models_dir(c), "kokoro")
    variant = str(c.get("tts_model") or DEFAULT_KOKORO_MODEL).strip()
    candidates = []
    if variant:
        fn = variant if variant.endswith(".onnx") else f"{variant}.onnx"
        candidates.append(os.path.join(root, fn))
    candidates.extend([
        os.path.join(root, "kokoro-v1.0.onnx"),
        os.path.join(root, "kokoro-v1.0.int8.onnx"),
    ])
    voices_p = (os.environ.get("AGX_KOKORO_VOICES") or "").strip() or os.path.join(root, "voices-v1.0.bin")
    if not os.path.isfile(voices_p):
        return "", ""
    for mp in candidates:
        if os.path.isfile(mp):
            return mp, voices_p
    return "", ""


def unload_tts_model():
    """Release cached local Kokoro TTS instance and unregister governor allocation."""
    global _KOKORO_INST, _KOKORO_KEY
    with _KOKORO_LOCK:
        was_loaded = _KOKORO_INST is not None
        _KOKORO_INST = None
        _KOKORO_KEY = None
        _KOKORO_RUN["device"] = ""
    try:
        providers.release_vram_allocation("voice_tts")
    except Exception:
        pass
    if was_loaded:
        gc.collect()
    return was_loaded


# Speech on the graphics card is about five times faster again (0.1 to 0.25 s a sentence). It needs onnxruntime's CUDA build,
# which `scripts/install_voice_models.py --gpu-speech` puts in a folder of its own: the project's environment stays as it is,
# and deleting the folder undoes it.
KOKORO_VRAM_MB = 1000
_KOKORO_RUN = {"device": "", "cpu_only": False}


def gpu_runtime_dir():
    return os.path.join(os.path.dirname(_models_dir().rstrip("/\\")), "runtime", "onnxruntime-gpu-cp%d%d" % sys.version_info[:2])


def _onnxruntime():
    """The onnxruntime to use: the graphics-card build when it is installed and there is a card, else the ordinary one."""
    d = gpu_runtime_dir()
    if ("onnxruntime" not in sys.modules and os.environ.get("AGX_KOKORO_DEVICE", "auto") != "cpu"
            and os.path.isdir(os.path.join(d, "onnxruntime")) and providers.gpu_stats()):
        sys.path.insert(0, d)
        try:
            import onnxruntime  # type: ignore
            onnxruntime.preload_dlls()
        except Exception:                        # another Python's build, or no CUDA libraries: the ordinary one then
            for m in [m for m in sys.modules if m.split(".")[0] == "onnxruntime"]:
                sys.modules.pop(m, None)
        finally:
            sys.path.remove(d)
    import onnxruntime  # type: ignore
    return onnxruntime


def _kokoro_session(model_path):
    """-> (session, "cuda" or "cpu"): on the graphics card when its runtime is there and has room for it. A model someone else
    has loaded there (Ollama's) is never pushed out for this."""
    ort = _onnxruntime()
    so = ort.SessionOptions()
    so.intra_op_num_threads = int(os.environ.get("AGX_KOKORO_THREADS") or min(6, max(2, (os.cpu_count() or 4) // 2 or 2)))
    so.inter_op_num_threads = 1
    so.log_severity_level = 3
    if (not _KOKORO_RUN["cpu_only"] and os.environ.get("AGX_KOKORO_DEVICE", "auto") != "cpu" and "int8" not in os.path.basename(model_path)
            and "CUDAExecutionProvider" in ort.get_available_providers()):
        try:
            gpu = providers.gpu_stats(ttl=0) or {}
            if int(gpu.get("vram_free_mb") or 0) >= KOKORO_VRAM_MB + int(gpu.get("reserve_mb") or 0):
                sess = ort.InferenceSession(model_path, sess_options=so, providers=[("CUDAExecutionProvider", {
                    "arena_extend_strategy": "kSameAsRequested", "cudnn_conv_algo_search": "HEURISTIC"}), "CPUExecutionProvider"])
                if "CUDAExecutionProvider" in sess.get_providers():
                    return sess, "cuda"
        except Exception:
            pass
    return ort.InferenceSession(model_path, sess_options=so, providers=["CPUExecutionProvider"]), "cpu"


# The speech models go again after a while without a word said, so a game or a local model gets the graphics card back.
VOICE_IDLE_S = 60 * float(os.environ.get("AGX_VOICE_IDLE_MIN") or 15)
_USED = {"at": 0.0, "watch": None}


def _used():
    _USED["at"] = time.monotonic()
    if _USED["watch"] is None and VOICE_IDLE_S > 0:
        def watch():
            while time.monotonic() - _USED["at"] < VOICE_IDLE_S:
                if _SHUTDOWN_EV.wait(min(30, VOICE_IDLE_S / 4)):
                    return
            _USED["watch"] = None
            unload_models()
        _USED["watch"] = threading.Thread(target=watch, name="agx-voice-idle", daemon=True)
        _USED["watch"].start()


def _get_kokoro(cfg=None):
    global _KOKORO_INST, _KOKORO_KEY
    model_path, voices_path = _kokoro_paths(cfg)
    if not model_path or not voices_path:
        raise RuntimeError("Kokoro model files missing (run scripts/install_voice_models.py --download)")
    key = (model_path, voices_path)
    with _KOKORO_LOCK:
        if _KOKORO_INST is None or _KOKORO_KEY != key:
            _onnxruntime()                       # chosen before kokoro_onnx asks for the ordinary one
            from kokoro_onnx import Kokoro  # type: ignore
            inst, device = None, "cpu"
            if hasattr(Kokoro, "from_session") and isinstance(Kokoro, type):
                try:
                    sess, device = _kokoro_session(model_path)
                    if not hasattr(sess, "_model_path"):
                        sess._model_path = model_path
                    inst = Kokoro.from_session(sess, voices_path)
                except Exception:
                    inst, device = None, "cpu"
            _KOKORO_RUN["device"] = device
            _KOKORO_INST = inst if inst is not None else Kokoro(model_path, voices_path)
            _KOKORO_KEY = key
            try:
                providers.register_vram_allocation(
                    "voice_tts",
                    os.path.basename(model_path),
                    KOKORO_VRAM_MB if device == "cuda" else 0,
                    device=device,
                    unload_cb=unload_tts_model,
                )
            except Exception:
                pass
        return _KOKORO_INST


def _voice_for_engine(engine, requested=""):
    """Map a configured voice string safely onto the selected TTS backend."""
    v = (requested or "").strip()
    eng = (engine or "").lower()
    if eng == "kokoro":
        return v if v in KOKORO_VOICES else DEFAULT_KOKORO_VOICE
    if eng in ("edge", "edge-tts"):
        if v and ("Neural" in v or v in EDGE_VOICES or re.match(r"^[a-z]{2}-[A-Z]{2}-", v)):
            return v
        return DEFAULT_EDGE_VOICE
    if eng == "groq":
        return v.lower() if v.lower() in GROQ_VOICES else DEFAULT_GROQ_VOICE
    if eng == "piper":
        return v if (v and os.path.isfile(v)) else DEFAULT_PIPER_VOICE
    return v


def _tts_edge_bytes(text, voice=DEFAULT_EDGE_VOICE, speed=1.0):
    """Synthesize MP3 bytes using edge-tts (in-process or CLI)."""
    pct = int(round((float(speed or 1.0) - 1.0) * 100))
    pct = max(-50, min(100, pct))
    rate_str = f"{pct:+d}%"
    try:
        import edge_tts

        async def _run():
            kw = {"rate": rate_str} if pct != 0 else {}
            comm = edge_tts.Communicate(text, voice, **kw)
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
            cmd = [exe, "--voice", voice, "--text", text, "--write-media", tmp]
            if pct != 0:
                cmd.extend(["--rate", rate_str])
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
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
            "User-Agent": "agx/3.1",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read(), "audio/wav", "wav"
    except urllib.error.HTTPError as e:
        msg = e.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"Groq TTS HTTP {e.code}: {msg}") from e


def _tts_espeak_bytes(text, speed=1.0):
    """Synthesize WAV bytes offline using espeak-ng."""
    exe = _which("espeak-ng", "espeak")
    if not exe:
        raise RuntimeError("espeak-ng is not installed")
    wpm = str(int(max(90, min(320, round(170 * float(speed or 1.0))))))
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
        tmp = tf.name
    try:
        subprocess.run([exe, "-s", wpm, "-w", tmp, text],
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


def _tts_kokoro_bytes(text, voice=DEFAULT_KOKORO_VOICE, speed=1.0):
    """Synthesize WAV bytes offline via cached Kokoro-82M (`kokoro-onnx`)."""
    v = _voice_for_engine("kokoro", voice)
    spd = max(0.6, min(1.8, float(speed or 1.0)))
    with _KOKORO_LOCK:
        if _SHUTDOWN_EV.is_set():
            raise RuntimeError("voice shutdown in progress")
        _used()
        k = _get_kokoro()
        try:
            samples, sr = k.create(text, voice=v, speed=spd, lang="en-us")
        except Exception:
            if _KOKORO_RUN["device"] != "cuda":
                raise
            _KOKORO_RUN["cpu_only"] = True        # the card ran out of memory, or went to sleep under it: the processor can do it
            unload_tts_model()
            samples, sr = _get_kokoro().create(text, voice=v, speed=spd, lang="en-us")
    pcm = (samples * 32767.0).clip(-32768, 32767).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sr))
        wf.writeframes(pcm)
    return buf.getvalue(), "audio/wav", "wav"


def _tts_qwen3_bytes(text, voice=""):
    """Optional Qwen3-TTS backend (disabled by default due to ~5 GB runtime/checkpoint footprint)."""
    if os.environ.get("AGX_QWEN3_TTS_ENABLED") != "1":
        raise RuntimeError(QWEN3_TTS_EVALUATION["reason"])
    raise RuntimeError("Qwen3-TTS package/model is not configured in the active runtime; Kokoro-82M is active.")


def _tts_localai_bytes(text, voice="alloy"):
    """Synthesize audio via LocalAI /v1/audio/speech."""
    model = next((mid for mid in providers.localai_models(include_audio=True)
                  if re.search(r"tts|piper|kokoro|bark|xtts", mid, re.I)), "tts-1")
    payload = json.dumps({"model": model, "input": text[:4000], "voice": voice or "alloy"}).encode()
    headers = {"Content-Type": "application/json", "User-Agent": "agx/3.1"}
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


def synthesize(text, engine="auto", voice="", speed=None):
    """Synthesize speech audio. Returns (bytes, content_type, ext)."""
    spoken = clean_for_speech(text)
    if not spoken:
        return b"", "audio/wav", "wav"

    cfg = voice_config()
    spd = float(speed if speed is not None else cfg.get("speech_rate") or 1.0)
    req_voice = (voice or cfg.get("voice") or "").strip()
    eng = (engine or cfg.get("tts_provider") or cfg.get("tts_engine") or "auto").lower()
    offline = _voice_offline(cfg)
    cloud_ok = (not offline) and bool(cfg.get("cloud_fallback", True))

    if eng and eng != "auto":
        if offline and eng in ("edge", "edge-tts", "groq"):
            raise RuntimeError(f"Offline mode is active; cloud TTS '{eng}' is disabled.")
        order = [eng]
    else:
        order = []
        if cloud_ok and "Neural" in req_voice:        # one of the online voices was picked by name: use it, not a stand-in
            order.append("edge")
        if _kokoro_ready():
            order.append("kokoro")
        if _piper_ready():
            order.append("piper")
        if _wyoming_url("tts"):
            order.append("wyoming")
        if os.environ.get("AGX_LOCALAI_TTS") == "1" and providers.localai_up():
            order.append("localai")
        if cloud_ok:
            order.extend(e for e in ("edge", "groq") if e not in order)
        order.append("espeak")

    errors = []
    for e in order:
        try:
            v = _voice_for_engine(e, req_voice)
            if e == "kokoro":
                return _tts_kokoro_bytes(spoken, v, speed=spd)
            if e == "piper":
                return _tts_piper_bytes(spoken, v)
            if e == "wyoming":
                return _tts_wyoming_bytes(spoken, v)
            if e == "localai":
                return _tts_localai_bytes(spoken, v or "alloy")
            if e in ("edge", "edge-tts"):
                return _tts_edge_bytes(spoken, v, speed=spd)
            if e == "groq":
                return _tts_groq_bytes(spoken, v)
            if e in ("espeak", "espeak-ng"):
                return _tts_espeak_bytes(spoken, speed=spd)
            if e == "qwen3-tts":
                return _tts_qwen3_bytes(spoken, v)
        except Exception as exc:
            errors.append(f"{e}: {exc}")
    raise RuntimeError("All TTS engines failed: " + "; ".join(errors))


def synthesize_stream(sentences, engine="auto", voice="", speed=None, cancel_check=None, epoch=None):
    """Synthesize sentence chunks sequentially in deterministic order with cancellation."""
    ep = current_epoch() if epoch is None else epoch
    for idx, sent in enumerate(sentences or ()):
        if (cancel_check and cancel_check()) or ep != current_epoch():
            return
        cleaned = clean_for_speech(sent)
        if not cleaned or len(cleaned) < 2:
            continue
        data, ctype, ext = synthesize(cleaned, engine=engine, voice=voice, speed=speed)
        if (cancel_check and cancel_check()) or ep != current_epoch():
            return
        if data:
            yield {
                "seq": idx,
                "epoch": ep,
                "text": cleaned,
                "audio": data,
                "content_type": ctype,
                "ext": ext,
            }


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


def barge_in(reason="barge-in"):
    """Interrupt active playback/speech and transition session state cleanly."""
    return SESSIONS.interrupt(reason=reason)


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
        if ext == "wav" and (sys.platform == "win32" or not any(shutil.which(p) for p in ("mpv", "ffplay", "paplay", "aplay"))):
            from agx_env.platforms.audio import play_wav_file
            ok_play, msg_play = play_wav_file(tmp)
            if epoch is not None and epoch != current_epoch():
                return False
            if ok_play:
                return True
            raise RuntimeError(f"No audio player available ({msg_play}).")

        if shutil.which("mpv"):
            cmd = ["mpv", "--no-video", "--really-quiet", tmp]
        elif shutil.which("ffplay"):
            cmd = ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", tmp]
        elif ext == "wav" and shutil.which("paplay"):
            cmd = ["paplay", tmp]
        elif ext == "wav" and shutil.which("aplay"):
            cmd = ["aplay", "-q", tmp]
        elif shutil.which("ffmpeg"):
            wav_tmp = tmp + ".wav"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", tmp, wav_tmp], check=True)
            if shutil.which("paplay") and sys.platform != "win32":
                cmd = ["paplay", wav_tmp]
            else:
                from agx_env.platforms.audio import play_wav_file
                ok_play, msg_play = play_wav_file(wav_tmp)
                if epoch is not None and epoch != current_epoch():
                    return False
                if ok_play:
                    return True
                raise RuntimeError(f"No audio player available ({msg_play}).")
        else:
            raise RuntimeError("No audio player found (install mpv, ffplay, or pulseaudio-utils).")

        from agx_env.platforms.process import popen_kwargs
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **popen_kwargs(hide_window=True))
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


def speak(text, engine="auto", voice="", speed=None):
    """Synthesize and play text aloud (with native OS SAPI/espeak fallback on auto mode)."""
    ep = current_epoch()
    data = b""
    ext = "wav"
    try:
        data, _, ext = synthesize(text, engine=engine, voice=voice, speed=speed)
    except Exception:
        if (engine or "auto").lower() != "auto":
            raise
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
        return
    if (engine or "auto").lower() == "auto":
        from agx_env.platforms.audio import speak_system_fallback
        speak_system_fallback(text)


def split_sentences(buffer, keep_remainder=False, max_chars=0, min_clause=35):
    """Split streaming text into speakable sentence chunks, returning (sentences, tail). A tail that has grown past max_chars
    gives up its first clause of at least min_clause characters (at a comma, a colon or a dash)."""
    parts = re.split(r"(?<=[.!?])\s+|\n+", buffer)
    if not parts:
        return [], ""
    if keep_remainder:
        tail = parts.pop()
        out = [p.strip() for p in parts if p.strip()]
        if max_chars and len(tail) >= max_chars:
            clause = re.match(r"^(.{%d,}?(?:[,;:](?=\s)|[\u2014\u2013]))\s*(.*)$" % min_clause, tail, re.S)
            if clause:
                out.append(clause.group(1).strip())
                tail = clause.group(2)
        return out, tail
    return [p.strip() for p in parts if p.strip()], ""


class StreamingSpeaker:
    """Pipecat-style sentence-pipelined TTS synthesizer & ordered player with barge-in."""

    def __init__(self, engine="auto", voice="", synth_fn=None, play_fn=None, speed=None, chunk_chars=0, on_chunk=None):
        self.engine = engine
        self.voice = voice
        self.speed = speed
        self.chunk_chars = int(chunk_chars or 0)
        self._on_chunk = on_chunk
        if synth_fn is not None:
            self._synth = synth_fn
        elif speed is not None:
            self._synth = lambda s: synthesize(s, engine=self.engine, voice=self.voice, speed=self.speed)
        else:
            self._synth = lambda s: synthesize(s, engine=self.engine, voice=self.voice)
        self._play = play_fn or play_audio
        self._epoch = current_epoch()
        self._buf = ""
        self._lock = threading.Lock()
        self._sent_q = queue.Queue()
        self._audio_q = queue.Queue()
        self._seq = 0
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
        with self._lock:
            self._buf += token
            sentences, self._buf = split_sentences(self._buf, keep_remainder=True, max_chars=self.chunk_chars)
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
                    if self._aborted or self._epoch != current_epoch():
                        continue
                    if data:
                        self._audio_q.put((idx, data, ext, item))
                        if self._on_chunk:
                            try:
                                self._on_chunk(idx, data, ext, item, self._epoch)
                            except Exception:
                                pass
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
                _seq, data, ext, text = item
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
        with self._lock:
            rem_raw = self._buf.strip()
            self._buf = ""
        if not self._aborted and rem_raw:
            rem = clean_for_speech(rem_raw)
            if rem and len(rem) > 1:
                self._sent_q.put(rem)
        self._sent_q.put(None)
        self._done_evt.wait(timeout=60)
        return not self._first_failed


# ------------------------------------------------------------------ Agent + LLM routing
def _voice_approve(kind, args, ask_fn=None, perm_mode="auto"):
    """Enforce identical security/approval rules as text mode; never bypass approval gates via voice."""
    import agent
    import security
    mode = str(perm_mode or "auto").lower()
    if mode not in ("auto", "ask", "plan"):
        mode = "auto"
    if mode == "plan":
        security.audit_event("voice_policy_deny", {"kind": kind, "reason": "plan mode read-only"}, ok=False, actor="voice", risk="medium")
        return False

    if kind == "run_command":
        cmd = (args or {}).get("command", "")
        if agent.is_dangerous_command(cmd):
            security.audit_event("voice_blocked_dangerous", {"cmd": cmd[:120]}, ok=False, actor="voice", risk="high")
            return False
        if mode == "auto" and agent.is_safe_command(cmd):
            return True
        if callable(ask_fn):
            return bool(ask_fn(kind, args))
        security.audit_event("voice_approval_denied", {"kind": kind, "cmd": cmd[:120]}, ok=False, actor="voice", risk="high")
        return False

    if kind == "computer":
        act = str((args or {}).get("action") or "").lower()
        if mode == "auto" and not security.is_sensitive_computer_action(act):
            return True
        if callable(ask_fn):
            return bool(ask_fn(kind, args))
        security.audit_event("voice_approval_denied", {"kind": kind, "action": act}, ok=False, actor="voice", risk="medium")
        return False

    if kind == "browser":
        if mode == "auto" and not (args or {}).get("weighty"):          # heard wrong is quickly said: sending and paying are asked
            return True
        return bool(ask_fn(kind, args)) if callable(ask_fn) else False

    if kind in ("write_file", "edit_file", "make_dir", "run_code", "mcp") or str(kind).startswith("mcp__"):
        if callable(ask_fn):
            return bool(ask_fn(kind, args))
        security.audit_event("voice_approval_denied", {"kind": kind, "reason": "explicit confirmation required"}, ok=False, actor="voice", risk="medium")
        return False

    return False


def _voice_system_prompt(cfg=None):
    v = str((cfg or voice_config()).get("verbosity") or "concise").lower()
    return VOICE_SYSTEM_BY_VERBOSITY.get(v, VOICE_SYSTEM)


def stream_fast(history, text, use_tools=True, quick=True, approve=None, run_id=None, cancel_check=None, project=None, session_id=None):
    """Stream real AGX assistant/tool events with cancellation and security policy parity."""
    import workspace

    fast_hit = workspace.voice_instant(text, "auto", use_tools)
    if fast_hit and fast_hit.get("bypass_llm"):
        if fast_hit.get("intent") == "barge_in":
            try:
                barge_in(reason="voice-fast-path")
                stop_speaking()
            except Exception:
                pass
        yield "model", "local/fast_path"
        yield "delta", fast_hit.get("reply") or ""
        return

    cfg = voice_config()
    offline = _voice_offline(cfg)
    sys_prompt = workspace.voice_brief(cfg, workspace.voice_facts(wait=0.25), text=text)
    hist = list(history or [])
    if project:
        try:
            import memory_os
            mem = memory_os.select_context(text, budget_chars=900, project=project).get("text") or ""
            if mem:
                sys_prompt = sys_prompt + f"\n\nRelevant workspace memory:\n{mem}"
        except Exception:
            pass
    msgs = [{"role": "system", "content": sys_prompt}] + hist + [{"role": "user", "content": text}]

    def _is_cancelled():
        if cancel_check and cancel_check():
            return True
        if run_id:
            try:
                import security
                return security.is_cancelled(run_id)
            except Exception:
                pass
        return False

    if session_id:
        try:
            SESSIONS.transition(session_id, "THINKING", detail=text[:80], active_run_id=run_id or "")
        except Exception:
            pass

    local_only = offline or not cfg.get("cloud_fallback", True)
    if use_tools and not local_only:
        try:
            import agent
            free = agent.tool_models(bool(quick))
            if free:                                      # only these: nobody wants to listen to a wait for a busy one
                tools = tuple(t for t in workspace.voice_tools(text) if t != "run_code")
                got_model = False
                approver = approve if callable(approve) else (lambda k, a: _voice_approve(k, a))
                for kind, val in agent.run(msgs[1:], tools=tools, approve=approver, max_steps=8, quick=quick, project=project, system=sys_prompt, models=free):
                    if _is_cancelled():
                        yield "error", "voice turn interrupted"
                        return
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

    if _is_cancelled():
        yield "error", "voice turn interrupted"
        return

    if local_only:
        fast_order = ["ollama", "localai"]
    else:
        fast_order = ["groq", "cerebras", "nvidia", "kilo", "openrouter", "gemini", "opencode", "ollama", "localai"]
    for prov in fast_order:
        if _is_cancelled():
            yield "error", "voice turn interrupted"
            return
        if not providers.ready(prov) or providers.cooling(prov) or (hasattr(providers, "circuit_open") and providers.circuit_open(prov)):
            continue
        for tier in ("small", "big"):
            for m in providers.candidates(prov, tier):
                if _is_cancelled():
                    yield "error", "voice turn interrupted"
                    return
                try:
                    yield "model", f"{prov}/{m}"
                    for piece in providers.call_stream(prov, m, msgs, 0.3):
                        if _is_cancelled():
                            yield "error", "voice turn interrupted"
                            return
                        if piece:
                            yield "delta", piece
                    return
                except Exception:
                    continue
    raise RuntimeError("No voice LLM provider is available right now.")


def ask_fast(history, text, use_tools=True, approve=None, run_id=None, project=None, session_id=None):
    """Run one voice turn against AGX tools/LLM and return (reply, provider, model). What a model says before it uses a
    tool ("I'll set that up") is only the reply when nothing comes after it."""
    t0 = time.monotonic()
    parts, before = [], ""
    prov, model, err = "", "", ""
    for kind, val in stream_fast(history, text, use_tools=use_tools, approve=approve, run_id=run_id, project=project, session_id=session_id):
        if kind == "model" and isinstance(val, str):
            if "/" in val:
                prov, _, model = val.partition("/")
            else:
                model = val
        elif kind == "delta":
            parts.append(val)
        elif kind == "tool":
            before, parts = "".join(parts).strip() or before, []
        elif kind == "error":
            err = val
    reply = "".join(parts).strip() or before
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


def voice_execute(text, history=None, approve=None, runner=None, run_id=None, project=None, session_id=None):
    """Route a spoken request either through the Central Supervisor (complex workflows) or direct voice turn."""
    raw = (text or "").strip()
    if not raw:
        return {"ok": False, "error": "empty voice command"}
    approver = approve if callable(approve) else (lambda k, a: _voice_approve(k, a))
    try:
        import supervisor
        analysis = supervisor.analyze_request(raw, project=project)
        if analysis["complexity"] == "complex" or any(w in raw.lower() for w in ("plan ", "workflow", "delegate", "audit ", "investigate ")):
            rid = run_id or f"vsup_{int(time.time() * 1000)}"
            if session_id:
                try:
                    SESSIONS.transition(session_id, "THINKING", detail=f"supervisor:{rid}", active_run_id=rid)
                except Exception:
                    pass
            res = supervisor.supervise(raw, project=project, approve=approver, runner=runner, execute=True, run_id=rid)
            out_txt = res.get("answer") or res.get("consolidated") or res.get("error") or (
                "Approval required before executing this step." if res.get("status") == "awaiting_approval" else "Task finished."
            )
            spoken = clean_for_speech(out_txt)[:600]
            return {
                "ok": bool(res.get("ok")),
                "mode": "supervisor",
                "status": res.get("status"),
                "awaiting_approval": bool(res.get("status") == "awaiting_approval"),
                "pending_approval": res.get("pending_approval", ""),
                "text": spoken,
                "raw_text": out_txt,
                "run_id": res.get("run_id"),
                "steps": len(res.get("steps") or []),
            }
    except Exception:
        pass
    reply, prov, model = ask_fast(list(history or []), raw, use_tools=True, approve=approver, run_id=run_id, project=project, session_id=session_id)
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

    from agx_env.interfaces.voice_runtime import is_echo_or_noise, match_fast_path

    history = []
    last_spoken = ""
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
                    if duplex and last_spoken and is_echo_or_noise(user_text, last_spoken):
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
            if user_text.lower().strip(".,!? ") in ("exit", "quit", "bye", "stop voice") or (match_fast_path(user_text) or {}).get("intent") == "end":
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
                    elif kind == "delta" and val:
                        print(val if parts else f"AGX: {val.lstrip()}", end="", flush=True)      # as it comes, not when it is done
                        parts.append(val)
                        if speaker:
                            speaker.feed(val)
                reply = "".join(parts).strip()
                last_spoken = reply
                dt_llm = time.monotonic() - t1
                print(f"\n     {model or '?'} via {prov or '?'}, {dt_llm:.1f}s\n", flush=True)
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
