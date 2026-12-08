#!/usr/bin/env python3
"""Floating stdlib-tkinter JARVIS Tactical HUD window for AGX (Arc Reactor + Hyprland + telemetry)."""
import argparse
import json
import math
import os
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def fetch_snapshot(url=None):
    target = url or os.environ.get("AGX_HUD_URL") or "http://127.0.0.1:8765/api/hud"
    try:
        with urllib.request.urlopen(target, timeout=1.2) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
            if isinstance(data, dict) and data.get("ok"):
                return data
    except Exception:
        pass
    import hud
    return hud.snapshot()


STATE_COLORS = {
    "idle": "#34d399",
    "listening": "#60a5fa",
    "thinking": "#c084fc",
    "speaking": "#2dd4bf",
    "error": "#f87171",
}


def run_gui(url=None):
    try:
        import tkinter as tk
    except ImportError as e:
        raise RuntimeError(
            "tkinter is unavailable in this Python; run with /home/nithin/agent-team/.venv/bin/python"
        ) from e

    win = tk.Tk()
    win.title("AGX JARVIS HUD")
    win.configure(bg="#0b0e14")
    win.geometry("360x300")
    win.attributes("-topmost", True)

    canvas = tk.Canvas(win, width=116, height=116, bg="#0b0e14", highlightthickness=0)
    canvas.pack(pady=(12, 4))

    lbl_state = tk.Label(win, text="JARVIS · idle", fg="#e5e7eb", bg="#0b0e14", font=("Monospace", 12, "bold"))
    lbl_state.pack()
    lbl_sys = tk.Label(win, text="", fg="#9ca3af", bg="#0b0e14", font=("Monospace", 9))
    lbl_sys.pack(pady=4)
    lbl_win = tk.Label(win, text="", fg="#93c5fd", bg="#0b0e14", font=("Monospace", 9), wraplength=330)
    lbl_win.pack(pady=2)
    lbl_rt = tk.Label(win, text="", fg="#6b7280", bg="#0b0e14", font=("Monospace", 8))
    lbl_rt.pack(pady=4)

    btn_row = tk.Frame(win, bg="#0b0e14")
    btn_row.pack(pady=8)

    def do_barge():
        try:
            import voice
            voice.barge_in()
        except Exception:
            pass

    tk.Button(btn_row, text="Stop Voice", command=do_barge, bg="#1f2937", fg="#e5e7eb", relief="flat", padx=10).pack(side="left", padx=6)
    tk.Button(btn_row, text="Close", command=win.destroy, bg="#1f2937", fg="#9ca3af", relief="flat", padx=10).pack(side="left", padx=6)

    phase = [0.0]

    def tick():
        snap = fetch_snapshot(url)
        v = snap.get("voice") or {}
        st = v.get("state") or "idle"
        color = STATE_COLORS.get(st, "#60a5fa")
        sy = snap.get("system") or {}
        hy = snap.get("hyprland") or {}
        rt = snap.get("runtimes") or {}

        lbl_state.config(text=f"JARVIS · {st}", fg=color)
        lbl_sys.config(
            text=f"CPU {sy.get('cpu_pct', '?')}% · MEM {sy.get('mem_pct', '?')}% · DISK {sy.get('disk_pct', '?')}%"
        )
        w = hy.get("window") or {}
        lbl_win.config(text=f"{w.get('class', '')}: {w.get('title', '')[:42]}" if w else f"{hy.get('windows', 0)} windows")
        chips = [k for k in ("bwrap", "uv", "docker") if rt.get(k)]
        if snap.get("chrome_ext"):
            chips.insert(0, "ext")
        lbl_rt.config(text="runtimes: " + (", ".join(chips) or "basic"))

        phase[0] = (phase[0] + 0.18) % (math.pi * 2)
        pulse = 4 * math.sin(phase[0])
        canvas.delete("all")
        cx, cy = 58, 58
        canvas.create_oval(10 - pulse / 2, 10 - pulse / 2, 106 + pulse / 2, 106 + pulse / 2, outline=color, width=2)
        canvas.create_oval(24, 24, 92, 92, outline="#1f2937", width=4)
        ang = math.degrees(phase[0])
        canvas.create_arc(24, 24, 92, 92, start=ang, extent=110, outline=color, style="arc", width=4)
        canvas.create_oval(42, 42, 74, 74, fill=color, outline="")
        win.after(250, tick)

    tick()
    win.mainloop()


def main(argv=None):
    ap = argparse.ArgumentParser(description="AGX JARVIS Tactical Desktop HUD")
    ap.add_argument("--once", action="store_true", help="Print live HUD JSON once and exit")
    ap.add_argument("--url", default=None, help="Dashboard /api/hud URL")
    args = ap.parse_args(argv)
    if args.once:
        print(json.dumps(fetch_snapshot(args.url), indent=2))
        return 0
    run_gui(args.url)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
