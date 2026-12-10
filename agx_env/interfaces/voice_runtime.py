"""Voice runtime intelligence: bilingual voices, LiveKit-style turn endpointing, and fast-path."""

from __future__ import annotations

import difflib
import re
from typing import Any


VOICE_MAP: dict[str, dict[str, str]] = {
    "en": {"kokoro": "af_heart", "piper": "en_US-lessac-medium", "label": "English"},
    "hi": {"kokoro": "hf_alpha", "piper": "hi_IN-rohan-medium", "label": "Hindi"},
    "es": {"kokoro": "ef_dora", "piper": "es_ES-davefx-medium", "label": "Spanish"},
    "fr": {"kokoro": "ff_siwis", "piper": "fr_FR-siwis-medium", "label": "French"},
}


def resolve_voice_for_language(language: str, engine: str = "kokoro") -> str:
    """Pick default local voice preset for ISO language prefix."""
    lang = (language or "en").strip().lower().split("-")[0].split("_")[0]
    row = VOICE_MAP.get(lang) or VOICE_MAP["en"]
    return row.get(engine) or row["kokoro"]


def evaluate_turn_endpoint(partial_text: str, silence_ms: float, *, base_delay_ms: float = 700.0) -> dict[str, Any]:
    """LiveKit-inspired endpointing turn evaluation preventing premature cutoffs mid-thought."""
    clean = str(partial_text or "").strip()
    if not clean:
        return {"end_of_turn": False, "wait_ms": base_delay_ms, "reason": "empty"}
    if clean[-1] in ".?!":
        need_ms = min(base_delay_ms, 500.0)
        reason = "terminal_punctuation"
    elif clean[-1] in ",;:":
        need_ms = max(base_delay_ms, 1300.0)
        reason = "clause_pause"
    elif re.search(r"\b(?:and|or|but|because|so|then|which|that|if)\s*$", clean, re.IGNORECASE):
        need_ms = max(base_delay_ms, 1500.0)
        reason = "trailing_conjunction"
    else:
        need_ms = base_delay_ms
        reason = "neutral_silence"
    return {
        "end_of_turn": float(silence_ms) >= need_ms,
        "wait_ms": need_ms,
        "reason": reason,
    }


def is_echo_or_noise(
    heard: str,
    last_spoken: str,
    *,
    min_words: int = 2,
    similarity_cutoff: float = 0.72,
) -> bool:
    """Prevent speaker echo or 1-word ambient coughs from falsely barging in on TTS output."""
    clean = re.sub(r"[^a-z0-9\s]+", " ", (heard or "").lower()).strip()
    words = clean.split()
    if len(words) < max(1, int(min_words)):
        return True
    spoken = re.sub(r"[^a-z0-9\s]+", " ", (last_spoken or "").lower()).strip()
    if not spoken:
        return False
    if clean in spoken:
        return True
    ratio = difflib.SequenceMatcher(None, clean, spoken[-max(len(clean) * 2, 120):]).ratio()
    return ratio >= similarity_cutoff


def is_question_query(text: str) -> bool:
    """Guard fast-path actions so info questions ('what time', 'is wifi on?') aren't misrouted as actions."""
    low = str(text or "").strip().lower()
    if low.endswith("?"):
        return True
    return bool(re.match(r"^(?:what|who|where|when|why|how|is|are|can|could|would|do|does|tell me)\b", low))


def match_fast_path(text: str) -> dict[str, Any] | None:
    """Instant pre-LLM local fast-path for unambiguous deterministic commands (OpenUltron pattern)."""
    import time

    low = str(text or "").strip().lower().rstrip(".!")
    if not low or is_question_query(low) and "what time" not in low and "what date" not in low:
        return None
    if low in ("what time is it", "current time", "tell me the time"):
        return {"matched": True, "intent": "time", "reply": time.strftime("It is %I:%M %p."), "bypass_llm": True}
    if low in ("what date is it", "what is today s date", "today s date", "current date"):
        return {"matched": True, "intent": "date", "reply": time.strftime("Today is %A, %B %d, %Y."), "bypass_llm": True}
    if low in ("stop speaking", "be quiet", "mute", "cancel voice", "stop listening"):
        return {"matched": True, "intent": "barge_in", "reply": "Stopped.", "bypass_llm": True}
    return None
