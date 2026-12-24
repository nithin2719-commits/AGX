#!/usr/bin/env python3
"""
AGX Cross-Platform Desktop HUD & Animated Neural Orb

Runs cleanly on Windows 10/11 and Linux desktop sessions using tkinter +
agx_env.interfaces.desktop_hud (single-instance guard, virtual-screen DPI clamping,
optional pystray system tray) driven strictly by live AGX hud.snapshot() telemetry.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
import urllib.request
import json

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.join(HOME, "src") not in sys.path:
    sys.path.insert(0, os.path.join(HOME, "src"))

import hud
from agx_env.interfaces.desktop_hud import (
    DesktopHudInstanceGuard,
    STATE_COLORS,
    create_optional_tray,
    orb_frame_geometry,
    safe_overlay_position,
)


def _fetch_snapshot(dash_url: str = "") -> dict:
    if dash_url:
        try:
            with urllib.request.urlopen(dash_url.rstrip("/") + "/api/hud", timeout=1.2) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except Exception:
            pass
    return hud.snapshot()


def main() -> int:
    ap = argparse.ArgumentParser(description="AGX Desktop HUD Orb")
    ap.add_argument("--dash", default=os.environ.get("AGX_DASH", ""), help="Optional AGX dashboard URL")
    ap.add_argument("--once", action="store_true", help="Print snapshot geometry once and exit (headless test mode)")
    args = ap.parse_args()

    snap = _fetch_snapshot(args.dash)
    if args.once:
        vst = (snap.get("voice") or {}).get("state", "idle")
        geom = orb_frame_geometry(vst, tick=0.0)
        print(json.dumps({"ok": True, "snapshot": snap, "orb": geom}, indent=2))
        return 0

    guard = DesktopHudInstanceGuard()
    if not guard.acquire():
        print("AGX Desktop HUD is already running.")
        return 0

    try:
        import tkinter as tk
    except ImportError as exc:
        print(f"tkinter unavailable ({exc}); run with --once for headless JSON.", file=sys.stderr)
        guard.release()
        return 1

    root = tk.Tk()
    root.title("AGX HUD")
    win_w, win_h = 340, 170
    x, y = safe_overlay_position(48, 48, win_w, win_h)
    root.geometry(f"{win_w}x{win_h}+{x}+{y}")
    root.configure(bg="#0c1017")
    try:
        root.attributes("-topmost", True)
        root.attributes("-alpha", 0.93)
    except Exception:
        pass

    canvas = tk.Canvas(root, width=96, height=96, bg="#0c1017", highlightthickness=0)
    canvas.place(x=12, y=28)

    title_lbl = tk.Label(root, text="AGX", fg="#edf1f7", bg="#0c1017", font=("Segoe UI", 12, "bold"))
    title_lbl.place(x=122, y=24)
    state_lbl = tk.Label(root, text="state: idle", fg="#4f8cff", bg="#0c1017", font=("Segoe UI", 10))
    state_lbl.place(x=122, y=52)
    sys_lbl = tk.Label(root, text="CPU/RAM/VRAM: probing...", fg="#8392a6", bg="#0c1017", font=("Segoe UI", 9))
    sys_lbl.place(x=122, y=78)
    cap_lbl = tk.Label(root, text="", fg="#b9c3d2", bg="#0c1017", font=("Segoe UI", 9), wraplength=205, justify="left")
    cap_lbl.place(x=122, y=104)

    t0 = time.monotonic()
    last_poll = [0.0]
    cached_snap = [snap]

    def _toggle_visible() -> None:
        if root.state() == "withdrawn":
            root.deiconify()
        else:
            root.withdraw()

    def _quit_app() -> None:
        try:
            root.destroy()
        except Exception:
            pass

    tray = create_optional_tray(on_toggle_window=_toggle_visible, on_quit=_quit_app)
    if tray is not None and hasattr(tray, "run_detached"):
        try:
            tray.run_detached()
        except Exception:
            tray = None

    def _tick() -> None:
        now = time.monotonic()
        if (now - last_poll[0]) >= 0.6:
            last_poll[0] = now
            cached_snap[0] = _fetch_snapshot(args.dash)
        cur = cached_snap[0]
        vinfo = cur.get("voice") or {}
        vst = str(vinfo.get("state") or "idle")
        detail = str(vinfo.get("detail") or "")
        geom = orb_frame_geometry(vst, now - t0, radius=24.0)
        color = STATE_COLORS.get(vst, "#4f8cff")

        canvas.delete("all")
        r = geom["radius"]
        cx, cy = 48, 48
        canvas.create_oval(cx - r - 6, cy - r - 6, cx + r + 6, cy + r + 6, outline=color, width=2)
        canvas.create_oval(cx - r, cy - r, cx + r, cy + r, fill="#141c2b", outline=color, width=3)
        state_lbl.config(text=f"voice: {vst}", fg=color)
        cap_lbl.config(text=detail[:90])

        s_info = cur.get("system") or {}
        g_info = cur.get("gpu") or {}
        ram_pct = s_info.get("ram_pct", "?")
        vram = f"{g_info.get('vram_used_mb', '?')}/{g_info.get('vram_total_mb', '?')}M" if g_info else "CPU"
        sys_lbl.config(text=f"RAM {ram_pct}%  |  GPU {vram}")
        root.after(50, _tick)

    root.protocol("WM_DELETE_WINDOW", _quit_app)
    root.after(50, _tick)
    try:
        root.mainloop()
    finally:
        if tray is not None:
            try:
                tray.stop()
            except Exception:
                pass
        guard.release()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
