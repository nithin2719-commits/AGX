"""AGX 4.0 Layer 7 Platform Adapters — OS detection, process, system, GPU, audio, sandbox, desktop."""

from agx_env.platforms import audio, desktop, detect, gpu, process, sandbox, system, windows_uia

__all__ = [
    "audio",
    "desktop",
    "detect",
    "gpu",
    "process",
    "sandbox",
    "system",
    "windows_uia",
]
