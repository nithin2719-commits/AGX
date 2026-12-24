"""AGX 4.0 Layer 6 Interfaces — desktop HUD orb, voice intelligence helpers, CLI diagnostics."""

from agx_env.interfaces.desktop_hud import (
    DesktopHudInstanceGuard,
    STATE_COLORS,
    create_optional_tray,
    orb_frame_geometry,
    safe_overlay_position,
)
from agx_env.interfaces.voice_runtime import (
    VOICE_MAP,
    evaluate_turn_endpoint,
    is_echo_or_noise,
    is_question_query,
    match_fast_path,
    resolve_voice_for_language,
)

__all__ = [
    "DesktopHudInstanceGuard",
    "STATE_COLORS",
    "create_optional_tray",
    "orb_frame_geometry",
    "safe_overlay_position",
    "VOICE_MAP",
    "evaluate_turn_endpoint",
    "is_echo_or_noise",
    "is_question_query",
    "match_fast_path",
    "resolve_voice_for_language",
]
