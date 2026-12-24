"""Cross-platform audio input/output discovery, recording, playback, and SAPI/espeak fallback."""

from __future__ import annotations

import shutil
import subprocess
import sys
from typing import Any

from agx_env.platforms.process import popen_kwargs


_VIRTUAL_MIC_TOKENS = ("steam", "virtual", "loopback", "stereo mix", "wave mapper", "sound mapper")


def list_audio_devices() -> dict[str, list[dict[str, Any]]]:
    """List physical audio inputs/outputs cleanly (filtering Windows MME virtual noise)."""
    inputs: list[dict[str, Any]] = []
    outputs: list[dict[str, Any]] = []
    try:
        import sounddevice as sd  # type: ignore[import-not-found]

        host_apis = {idx: api.get("name", "") for idx, api in enumerate(sd.query_hostapis())}
        for idx, dev in enumerate(sd.query_devices()):
            name = str(dev.get("name") or "")
            low = name.lower()
            if any(tok in low for tok in _VIRTUAL_MIC_TOKENS):
                continue
            api_name = host_apis.get(dev.get("hostapi"), "")
            item = {
                "index": idx,
                "name": name,
                "host_api": api_name,
                "default_samplerate": int(dev.get("default_samplerate") or 16000),
            }
            if dev.get("max_input_channels", 0) > 0:
                inputs.append(item)
            if dev.get("max_output_channels", 0) > 0:
                outputs.append(item)
        return {"inputs": inputs, "outputs": outputs, "backend": "sounddevice"}
    except Exception:
        pass

    if sys.platform.startswith("linux") and shutil.which("arecord"):
        try:
            r = subprocess.run(["arecord", "-l"], capture_output=True, text=True, timeout=2.0)
            for line in r.stdout.splitlines():
                if line.startswith("card "):
                    inputs.append({"index": len(inputs), "name": line.strip(), "host_api": "ALSA", "default_samplerate": 16000})
        except Exception:
            pass
    return {"inputs": inputs, "outputs": outputs, "backend": "cli"}


def pick_preferred_mic_index() -> int | None:
    """Select best physical microphone index prioritizing DirectSound/WASAPI over MME."""
    devs = list_audio_devices()
    inputs = devs.get("inputs") or []
    if not inputs:
        return None
    for preferred_api in ("WASAPI", "DirectSound", "PipeWire", "ALSA"):
        for item in inputs:
            if preferred_api.lower() in str(item.get("host_api") or "").lower():
                return int(item["index"])
    return int(inputs[0]["index"])


def record_command(out_path: str, rate: int = 16000, *, raw: bool = False) -> list[str]:
    """Return an OS-appropriate audio capture CLI argv."""
    if sys.platform == "win32":
        if shutil.which("ffmpeg"):
            fmt = "s16le" if raw else "wav"
            return [
                "ffmpeg", "-y", "-loglevel", "error",
                "-f", "dshow", "-i", "audio=default",
                "-ac", "1", "-ar", str(rate), "-f", fmt, out_path,
            ]
        raise RuntimeError("Windows CLI capture requires sounddevice Python package or ffmpeg (dshow).")

    if shutil.which("pw-record"):
        cmd = ["pw-record", "--rate", str(rate), "--channels", "1", "--format", "s16"]
        if raw:
            return cmd + ["--container", "raw", out_path]
        return cmd + [out_path]
    if shutil.which("arecord"):
        fmt = "raw" if raw else "wav"
        return ["arecord", "-q", "-f", "S16_LE", "-r", str(rate), "-c", "1", "-t", fmt, out_path]
    if shutil.which("parecord"):
        cmd = ["parecord", "--rate", str(rate), "--channels=1", "--format=s16le"]
        if raw:
            return cmd + ["--raw", out_path]
        return cmd + ["--file-format=wav", out_path]
    if shutil.which("ffmpeg") and not raw:
        return [
            "ffmpeg", "-y", "-loglevel", "error",
            "-f", "pulse", "-i", "default",
            "-ac", "1", "-ar", str(rate), out_path,
        ]
    raise RuntimeError("No audio recorder found (install pipewire/pw-record, alsa-utils/arecord, or ffmpeg).")


def play_wav_file(path: str) -> tuple[bool, str]:
    """Play a WAV audio file cleanly across Windows and Linux."""
    if sys.platform == "win32":
        try:
            import winsound  # type: ignore[import-not-found]

            winsound.PlaySound(path, winsound.SND_FILENAME)
            return True, "winsound"
        except Exception:
            pass
    for player in ("mpv", "ffplay", "paplay", "aplay"):
        exe = shutil.which(player)
        if not exe:
            continue
        args = [exe, path]
        if player == "mpv":
            args = [exe, "--no-video", "--really-quiet", path]
        elif player == "ffplay":
            args = [exe, "-nodisp", "-autoexit", "-loglevel", "error", path]
        try:
            r = subprocess.run(
                args,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=60.0,
                **popen_kwargs(hide_window=True, new_group=False),
            )
            if r.returncode == 0:
                return True, player
        except Exception:
            continue
    return False, "no audio playback backend available"


def speak_system_fallback(text: str) -> tuple[bool, str]:
    """Speak text using native OS offline speech synthesizer when Kokoro/Piper is unavailable."""
    clean = str(text or "").strip()
    if not clean:
        return False, "empty text"
    if sys.platform == "win32":
        ps = shutil.which("pwsh") or shutil.which("powershell")
        if ps:
            script = (
                "Add-Type -AssemblyName System.Speech; "
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                "$t = [Console]::In.ReadToEnd(); "
                "if ($t) { $s.Speak($t) }"
            )
            try:
                r = subprocess.run(
                    [ps, "-NoProfile", "-NonInteractive", "-Command", script],
                    input=clean,
                    text=True,
                    capture_output=True,
                    timeout=30.0,
                    **popen_kwargs(hide_window=True, new_group=False),
                )
                if r.returncode == 0:
                    return True, "windows-sapi"
            except Exception as exc:
                return False, f"sapi failed: {exc}"
        return False, "PowerShell unavailable for SAPI fallback"

    for synth in ("espeak-ng", "espeak", "spd-say"):
        exe = shutil.which(synth)
        if exe:
            try:
                r = subprocess.run([exe, clean], capture_output=True, timeout=30.0)
                if r.returncode == 0:
                    return True, synth
            except Exception:
                continue
    return False, "no system speech synthesizer installed"
