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


_LEAD = re.compile(r"^(?:(?:hey|ok|okay|hi|hello|so|and|please|agx|wait|stop|no|well|um|uh|actually|can you|could you|would you|will you)\s+)+")
_TAIL = re.compile(r"(?:\s+(?:please|for me|right now|now|agx|thanks|thank you))+$")
_NUM = r"(\d{1,3})\s*(?:%|percent(?:age)?)?"
_PCT = r"(?:to |at )?" + _NUM
_SOUND = r"(?:the |my )?(?:vol(?:ume)?|sound)(?: level)?"
_LIGHT = r"(?:the |my )?(?:screen )?bright(?:ness)?"
_SET = r"(?:(?:set|turn|put|make|bring|keep|reduce|lower|decrease|increase|raise) )?"
_MORE, _LESS = r"(?:turn|bring|put) up |increase |raise ", r"(?:turn|bring|put) down |decrease |reduce |lower "
_SAID = (                                        # what was said, what it means, what to answer
    (r"(?:what time is it|what(?:s| is) the time|current time|tell me the time)", "time", None, None),
    (r"(?:what date is it|what day is it(?: today)?|what(?:s| is) (?:the date|todays date|today s date)(?: today)?|today ?s date|current date)", "date", None, None),
    (r"(?:stop|stop (?:it|talking|speaking)|be quiet|quiet|shut up|mute|cancel(?: voice| that)?|never mind|nevermind)", "barge_in", None, "Stopped."),
    (r"(?:bye|bye bye|goodbye|good night|thats all|that is all|stop listening|(?:end|close) (?:the )?(?:call|voice|session|voice mode))", "end", None, "Talk to you later."),
    (rf"{_SET}{_SOUND}(?: up| down)? {_PCT}|(?:(?:set|make|put|turn|keep) (?:it )?(?:to |at )?)?{_NUM} (?:volume|sound)", "computer", {"action": "volume"}, "Volume {n} percent."),
    (rf"(?:(?:turn |bring )?(?:it|{_SOUND}) up|(?:{_MORE})(?:it|{_SOUND})) by {_NUM}", "computer", {"action": "volume", "step": 1}, "Volume {n} percent."),
    (rf"(?:(?:turn |bring )?(?:it|{_SOUND}) down|(?:{_LESS})(?:it|{_SOUND})) by {_NUM}", "computer", {"action": "volume", "step": -1}, "Volume {n} percent."),
    (rf"(?:make it |set it to )?(?:full|max|maximum) (?:volume|sound)|{_SET}{_SOUND} (?:to )?(?:full|max|maximum)", "computer", {"action": "volume", "value": 100}, "Volume {n} percent."),
    (rf"(?:turn (?:it|the music) up|(?:turn )?{_SOUND} up|(?:{_MORE})(?:{_SOUND}|the music|music)|louder|make it louder)", "computer", {"action": "volume", "step": 10}, "Volume {n} percent."),
    (rf"(?:turn (?:it|the music) down|(?:turn )?{_SOUND} down|(?:{_LESS})(?:{_SOUND}|the music|music)|quieter|softer|make it (?:quieter|softer))", "computer", {"action": "volume", "step": -10}, "Volume {n} percent."),
    (rf"{_SET}{_LIGHT}(?: up| down)? {_PCT}|(?:(?:set|make|put|turn|keep) (?:it )?(?:to |at )?)?{_NUM} brightness", "computer", {"action": "brightness"}, "Brightness {n} percent."),
    (rf"(?:(?:turn )?{_LIGHT} up|(?:{_MORE}){_LIGHT}) by {_NUM}", "computer", {"action": "brightness", "step": 1}, "Brightness {n} percent."),
    (rf"(?:(?:turn )?{_LIGHT} down|(?:{_LESS}){_LIGHT}) by {_NUM}", "computer", {"action": "brightness", "step": -1}, "Brightness {n} percent."),
    (rf"(?:make it |set it to )?(?:full|max|maximum) brightness|{_SET}{_LIGHT} (?:to )?(?:full|max|maximum)", "computer", {"action": "brightness", "value": 100}, "Brightness {n} percent."),
    (rf"(?:brighter|make (?:it|the screen) brighter|(?:turn )?{_LIGHT} up|(?:{_MORE}){_LIGHT})", "computer", {"action": "brightness", "step": 10}, "Brightness {n} percent."),
    (rf"(?:dimmer|dim (?:it|the screen)|make (?:it|the screen) (?:dimmer|darker)|(?:turn )?{_LIGHT} down|(?:{_LESS}){_LIGHT})", "computer", {"action": "brightness", "step": -10}, "Brightness {n} percent."),
    (r"pause(?: (?:it|the music|music|the song|the video|playback))", "computer", {"action": "pause"}, "Okay."),
    (r"(?:play|resume|unpause)(?: (?:it|the music|music|the song|the video|playback))", "computer", {"action": "play"}, "Okay."),
    (r"unmute(?: (?:it|the sound|the volume|the music|my (?:computer|laptop)))?", "computer", {"action": "unmute"}, "Sound is on."),
    (r"(?:next|skip)(?: (?:this )?(?:song|track|one|the song|this))", "computer", {"action": "next"}, "Next one."),
    (r"(?:previous|last)(?: (?:song|track))|go back (?:a|one) (?:song|track)", "computer", {"action": "previous"}, "Going back."),
    (r"lock (?:the screen|my screen|the computer|my computer|it)", "computer", {"action": "lock"}, "Locked."),
    (r"(?:(?:what(?:s| is)|hows|how is|check|tell me) (?:the |my )?battery(?: level| percentage| status| life| doing| like)?"
     r"|how much (?:battery|charge|power) (?:do i have|have i got|is there|is)?(?: ?left)?|battery(?: level| status| percentage)?)", "facts", {"what": "battery"}, None),
    (r"(?:how much (?:storage|disk|disk space|space|storage space) (?:do i have|have i got|is there|is)?(?: ?(?:left|free))?|(?:check|whats|what is) (?:the |my )?(?:storage|disk space|free space))", "facts", {"what": "disk"}, None),
    (r"(?:how much (?:memory|ram) (?:is (?:being )?used|am i using|do i have left|is left|is free)|(?:check|whats|what is) (?:the |my )?(?:memory|ram)(?: usage| use)?)", "facts", {"what": "memory"}, None),
    (r"(?:(?:whats|what is|how is|hows|check) (?:the |my )?(?:cpu|processor)(?: usage| use| load| temperature| doing)?|how hot is (?:the |my )?(?:cpu|processor|computer|laptop))", "facts", {"what": "cpu"}, None),
    (r"(?:am i (?:connected to (?:the )?(?:wifi|wi fi|internet)|online)|(?:what|which) (?:wifi|wi fi|network) am i (?:on|connected to)|(?:check|hows|how is) (?:the |my )?(?:wifi|wi fi)(?: signal)?)", "facts", {"what": "wifi"}, None),
)
_SAID = tuple((re.compile(rf"^(?:{p})$"), intent, args, reply) for p, intent, args, reply in _SAID)


def match_fast_path(text: str) -> dict[str, Any] | None:
    """What needs no model: the time, stop, goodbye, the plain controls (volume, brightness, music, lock) and this computer's
    readings (battery, storage, memory, processor, Wi-Fi). Only when the whole sentence is that and nothing else; anything more
    goes to the model."""
    import time

    if len(str(text or "")) > 300:                          # nobody says a control in that many words, and the patterns below
        return None                                         # need seconds for a very long text
    low = re.sub(r"[^a-z0-9%\s]+", " ", re.sub(r"['\u2019]", "", str(text or "").lower()))
    low = re.sub(r"\s+", " ", low).strip()
    whole = _TAIL.sub("", low).strip()
    bare = _TAIL.sub("", _LEAD.sub("", low)).strip()        # "wait, stop, what time is it" is about the time
    for pat, intent, args, reply in _SAID:
        m = pat.match(whole) or (pat.match(bare) if bare else None)
        if not m:
            continue
        out = {"matched": True, "intent": intent, "reply": reply, "bypass_llm": True}
        if intent == "time":
            out["reply"] = time.strftime("It is %I:%M %p.").replace("It is 0", "It is ")
        elif intent == "date":
            out["reply"] = time.strftime("Today is %A, %B %d, %Y.").replace(" 0", " ")
        elif intent == "facts":
            out["args"] = dict(args)
        elif intent == "computer":
            out["args"] = dict(args)
            said = next((g for g in m.groups() if g), None)
            if said:
                n = int(said)
                if n > 100:
                    return None
                if "step" in out["args"]:
                    out["args"]["step"] *= n
                else:
                    out["args"]["value"] = n
        return out
    return None
