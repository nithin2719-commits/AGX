"""The gate in front of desktop input: typing, keys, pointer, clipboard, launching and window changes.

Two promises:
  * nothing is sent unless the desktop is known to be unlocked (locked, away or unreadable: refused);
  * what is sent is what was approved: the same text, to the same window.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
from dataclasses import dataclass
from typing import Any, Callable

UNLOCKED, LOCKED, UNAVAILABLE, UNKNOWN = "unlocked", "locked", "unavailable", "unknown"

INPUT_ACTIONS = frozenset({
    "type_text", "press_key", "clipboard_set", "cursor_move", "launch",
    "focus", "minimize", "maximize", "switch_workspace",
})
_TYPING = frozenset({"type_text", "press_key"})            # go to whatever window has the keyboard
_WINDOW_OPS = frozenset({"focus", "minimize", "maximize"})

APPROVAL_SECONDS = 600          # an older yes is not used
MAX_SHOWN = 2400                # every surface can show this much whole (the phone trims at 2500)
MAX_ASKS = 3                    # how often a changing target is asked about before giving up
KEY_RE = re.compile(r"[A-Za-z0-9_]{1,40}")
_LOCKERS = frozenset({"hyprlock", "swaylock", "gtklock", "waylock", "swaylock-effec"})   # /proc comm is cut at 15
_TERMINALS = ("kitty", "alacritty", "foot", "wezterm", "ghostty", "konsole", "gnome-terminal", "xterm",
              "windowsterminal", "cmd.exe", "powershell", "conhost")
_AGX_TITLE = re.compile(r"^AGX($|\s*[-—–·|:])")


class GuardError(RuntimeError):
    """The desktop could not be read or the target could not be used."""


@dataclass(frozen=True)
class Window:
    address: str
    pid: int
    cls: str
    title: str


# ------------------------------------------------------------------ the session
def session_env() -> dict[str, str]:
    """Point hyprctl and wtype at the user's session, also from the background service."""
    env = dict(os.environ)
    if not sys.platform.startswith("linux"):
        return env
    runtime = env.get("XDG_RUNTIME_DIR") or f"/run/user/{getattr(os, 'getuid', lambda: 0)()}"
    env["XDG_RUNTIME_DIR"] = runtime
    if not env.get("WAYLAND_DISPLAY"):
        try:
            socks = sorted(n for n in os.listdir(runtime) if n.startswith("wayland-") and not n.endswith(".lock"))
            if socks:
                env["WAYLAND_DISPLAY"] = socks[0]
        except OSError:
            pass
    if not env.get("HYPRLAND_INSTANCE_SIGNATURE"):
        try:
            base = os.path.join(runtime, "hypr")
            live = [d for d in os.listdir(base) if os.path.exists(os.path.join(base, d, ".socket.sock"))]
            if live:
                env["HYPRLAND_INSTANCE_SIGNATURE"] = max(live, key=lambda d: os.path.getmtime(os.path.join(base, d)))
        except OSError:
            pass
    return env


def _run(cmd: list[str]) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=4, env=session_env())
    except (OSError, subprocess.TimeoutExpired) as e:
        raise GuardError(f"{cmd[0]}: {e}") from e
    if r.returncode != 0:
        raise GuardError(f"{cmd[0]} failed")
    return r.stdout or ""


def _hypr_json(what: str) -> Any:
    try:
        return json.loads(_run(["hyprctl", what, "-j"]))
    except ValueError as e:
        raise GuardError(f"Hyprland did not answer '{what}'") from e


# ------------------------------------------------------------------ is it locked?
def _locker_running() -> str:
    me = os.getuid()
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            if os.stat(f"/proc/{name}").st_uid != me:
                continue
            with open(f"/proc/{name}/comm", encoding="utf-8", errors="replace") as fh:
                comm = fh.read().strip()
        except OSError:
            continue                        # it ended while we looked
        if comm in _LOCKERS:
            return comm
    return ""


def _logind_veto() -> str:
    """logind may know the session is locked or switched away. Silence is not a yes:
    the compositor has to have answered already."""
    try:
        sid = _run(["loginctl", "show-user", str(os.getuid()), "-p", "Display", "--value"]).strip()
        if not sid:
            return ""
        props = dict(l.split("=", 1) for l in
                     _run(["loginctl", "show-session", sid, "-p", "Active", "-p", "LockedHint"]).splitlines() if "=" in l)
    except GuardError:
        return ""
    if props.get("LockedHint") == "yes":
        return LOCKED
    if props.get("Active") == "no":
        return UNAVAILABLE
    return ""


def _windows_lock_state() -> tuple[str, str]:
    try:
        import ctypes
        user32 = ctypes.windll.user32
        desk = user32.OpenInputDesktop(0, False, 0x0001)
        if not desk:
            return LOCKED, "Windows will not open the input desktop"
        try:
            buf, need = ctypes.create_unicode_buffer(256), ctypes.c_ulong()
            if not user32.GetUserObjectInformationW(desk, 2, buf, ctypes.sizeof(buf), ctypes.byref(need)):
                return UNKNOWN, "the input desktop has no readable name"
            return (UNLOCKED, "") if buf.value.lower() == "default" else (LOCKED, f"input desktop is {buf.value}")
        finally:
            user32.CloseDesktop(desk)
    except Exception as e:                  # anything unexpected is not a yes
        return UNKNOWN, f"{type(e).__name__}"


def lock_state() -> tuple[str, str]:
    """(state, why). Only UNLOCKED allows input."""
    if sys.platform == "win32":
        return _windows_lock_state()
    if not sys.platform.startswith("linux"):
        return UNKNOWN, "lock detection is not implemented on this platform"
    try:
        locked = _hypr_json("locked").get("locked")
        if locked is True:
            return LOCKED, "the screen is locked"
        if locked is not False:
            return UNKNOWN, "Hyprland did not say whether the screen is locked"
        monitors = _hypr_json("monitors")
        locker = _locker_running()
    except (GuardError, AttributeError, OSError) as e:
        return UNKNOWN, str(e)[:120] or type(e).__name__
    if locker:
        return LOCKED, f"{locker} is running"
    veto = _logind_veto()
    if veto:
        return veto, "the login session is locked or not in front"
    if not monitors or not any(m.get("dpmsStatus", True) for m in monitors):
        return UNAVAILABLE, "every screen is off"
    return UNLOCKED, ""


def refusal() -> str:
    """Why input is refused right now, or '' when the desktop is unlocked."""
    state, why = lock_state()
    if state == UNLOCKED:
        return ""
    head = {LOCKED: "the screen is locked", UNAVAILABLE: "the desktop is not available"}.get(
        state, "it cannot be told whether the screen is locked")
    return f"desktop input refused: {head}" + (f" ({why})" if why and why != head else "")


# ------------------------------------------------------------------ windows
def _from_hypr(w: dict[str, Any]) -> Window:
    return Window(str(w.get("address") or ""), int(w.get("pid") or 0), str(w.get("class") or ""),
                  str(w.get("title") or ""))


def _windows_list() -> list[Window]:
    if sys.platform == "win32":
        from agx_env.platforms import windows_uia
        return [Window(str(w.get("hwnd")), int(w.get("pid") or 0), str(w.get("class") or ""), str(w.get("title") or ""))
                for w in windows_uia.list_windows()]
    return [_from_hypr(w) for w in _hypr_json("clients") if w.get("mapped", True)]


def active_window() -> Window | None:
    if sys.platform == "win32":
        import ctypes
        hwnd = str(ctypes.windll.user32.GetForegroundWindow())
        return next((w for w in _windows_list() if w.address == hwnd), None)
    w = _hypr_json("activewindow")
    return _from_hypr(w) if w and w.get("address") else None


def find_window(spec: str) -> Window:
    """The one window `spec` names (address, class or part of the title); '' is the active one."""
    spec = (spec or "").strip()
    if not spec:
        w = active_window()
        if not w:
            raise GuardError("no window has the keyboard")
        return w
    low = spec.lower()
    wins = _windows_list()
    exact = [w for w in wins if w.address.lower() == low]
    if exact:
        return exact[0]
    try:
        import hud
        names = hud.expand_app_aliases(spec) or [low]
    except Exception:
        names = [low]
    found = [w for w in wins if low in w.title.lower() or any(a in w.cls.lower() for a in names)]
    if not found:
        raise GuardError(f"window not found: {spec}")
    if len(found) > 1:
        raise GuardError(f"{len(found)} windows match '{spec}'; give the address: "
                         + ", ".join(f"{w.address} {w.cls}" for w in found[:5]))
    return found[0]


def _own_pids() -> set[int]:
    """This process and the ones that started it (the terminal AGX runs in)."""
    pids, pid = set(), os.getpid()
    while pid > 1 and pid not in pids:
        pids.add(pid)
        try:
            with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as fh:
                pid = int(fh.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
    return pids


def is_own_window(w: Window) -> bool:
    """AGX's own approval surfaces: the agent must not type into them."""
    return w.pid in _own_pids() or bool(_AGX_TITLE.match(w.title))


def focus(w: Window, wait: float = 1.0) -> bool:
    """Give `w` the keyboard and confirm it has it, unchanged."""
    try:
        if sys.platform == "win32":
            import ctypes
            ctypes.windll.user32.SetForegroundWindow(int(w.address))
        else:
            _run(["hyprctl", "dispatch", "focuswindow", f"address:{w.address}"])
        end = time.monotonic() + wait
        while True:
            if active_window() == w:
                return True
            if time.monotonic() > end:
                return False
            time.sleep(0.05)
    except (GuardError, ValueError, OSError):
        return False


# ------------------------------------------------------------------ what the person reads
def visible(text: str) -> str:
    """`text` with nothing hidden: controls, direction marks and odd spaces are written out."""
    out = []
    for ch in text:
        if ch == "\n":
            out.append("⏎\n")
        elif ch == "\t":
            out.append("⇥")
        elif ch != " " and (unicodedata.category(ch)[0] in "CZ" or ch in "⏎⇥␠"):
            out.append(f"\\u{{{ord(ch):04X}}}")
        else:
            out.append(ch)
    shown = "".join(out)
    return re.sub(r" +(?=⏎\n|$)", lambda m: "␠" * len(m.group(0)), shown)


def _quoted(text: str) -> str:
    """Every line behind a bar, so typed text cannot pass itself off as part of the question."""
    body = visible(text)
    if body.endswith("\n"):
        body = body[:-1]
    return "\n".join("│ " + line for line in body.split("\n"))


def _count(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _target_line(w: Window) -> str:
    return f"Window: {visible(w.cls) or 'unknown app'} — “{visible(w.title)}” (pid {w.pid})".replace("⏎\n", " ")


def _describe(action: str, args: dict[str, Any], w: Window | None) -> str:
    text = str(args.get("text") or "")
    if action == "type_text":
        effects = ["Types this into that window."]
        enters = text.count("\n") + text.count("\r")
        if enters:
            effects.append(f"Presses Enter {_count(enters, 'time')}, which can send a message or run a command.")
        if "\t" in text:
            effects.append("Tab moves to another field.")
        if any(t in w.cls.lower() for t in _TERMINALS):
            effects.append("That window is a terminal: what is typed can run as a command.")
        return "\n".join([_target_line(w), f"Text ({_count(len(text), 'character')}):", _quoted(text),
                          "Effect: " + " ".join(effects)])
    if action == "press_key":
        key = text or "Return"
        more = {"return": " This can send or submit what is there.", "kp_enter": " This can send or submit what is there.",
                "delete": " This can delete something.", "backspace": " This can delete something."}.get(key.lower(), "")
        return f"{_target_line(w)}\nKey: {key}\nEffect: Presses it in that window.{more}"
    if action == "clipboard_set":
        return f"Clipboard ({_count(len(text), 'character')}):\n{_quoted(text)}\nEffect: Replaces what you have copied."
    if action == "launch":
        return f"Command:\n{_quoted(text)}\nEffect: Starts this on your computer."
    if action == "cursor_move":
        return f"Effect: Moves your pointer to x={int(args.get('x'))}, y={int(args.get('y'))}."
    if action == "switch_workspace":
        return f"Effect: Switches to workspace {visible(str(args.get('text') or args.get('value') or ''))}."
    verb = {"focus": "Brings that window to the front.", "minimize": "Hides that window.",
            "maximize": "Changes whether that window fills the screen."}[action]
    return (_target_line(w) if w else f"Window matching: {visible(text)}") + f"\nEffect: {verb}"


# ------------------------------------------------------------------ approval
QUESTIONS = {
    "type_text": "Type this into that window?", "press_key": "Press this key in that window?",
    "clipboard_set": "Put this on your clipboard?", "launch": "Start this on your desktop?",
    "cursor_move": "Move your pointer?", "focus": "Bring this window to the front?",
    "minimize": "Minimize this window?", "maximize": "Maximize this window?",
    "switch_workspace": "Switch workspace?",
}


def question(args: dict[str, Any]) -> str:
    words = str((args or {}).get("action") or "").split()
    return QUESTIONS.get(words[0] if words else "", "Allow this desktop action?")


def digest(args: dict[str, Any]) -> str:
    keep = {k: args.get(k) for k in ("action", "text", "x", "y", "value", "window")}
    return hashlib.sha256(json.dumps(keep, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _resolve(action: str, args: dict[str, Any]) -> Window | None:
    if action in _TYPING:
        spec = str(args.get("window") or "")
        w = find_window(spec)
        if is_own_window(w):
            raise GuardError("that is AGX's own window; name the window to type into with 'window' "
                             "(see the 'windows' action)")
        return w
    if action in _WINDOW_OPS and sys.platform != "win32":
        return find_window(str(args.get("text") or ""))
    return None


def authorize(action: str, args: dict[str, Any], ask: Callable[[dict[str, Any]], tuple[bool, bool]],
              cancelled: Callable[[], bool] | None = None, audit: Callable[..., Any] | None = None
              ) -> tuple[dict[str, Any] | None, Window | None, str, str]:
    """Get a yes for exactly this input. `ask(payload)` returns (approved, a_person_was_asked).

    Returns (arguments to act on, target window, '', '') or (None, None, kind, why) where kind is
    'denied' or 'refused'. Act on the returned arguments only: they are a copy taken before asking.
    """
    note = audit or (lambda *a, **k: None)

    def refuse(why: str, event: str = "desktop_input_refused"):
        note(event, {"action": action, "reason": why}, ok=False, actor="agent", risk="high")
        return None, None, "refused", why

    for _ in range(MAX_ASKS):
        why = refusal()
        if why:
            return refuse(why)
        frozen = dict(args, action=action)
        if action == "press_key":
            frozen["text"] = str(frozen.get("text") or "Return").strip()
            if not KEY_RE.fullmatch(frozen["text"]):
                return refuse(f"'{visible(frozen['text'])[:40]}' is not a key name")
        try:
            target = _resolve(action, frozen)
            shown = _describe(action, frozen, target)
        except (GuardError, ValueError, TypeError) as e:
            return refuse(str(e)[:300])
        if len(shown) > MAX_SHOWN:
            return refuse("too long to show in full for approval; send it in smaller parts")
        name = action
        if action == "launch":
            name = f"launch {str(frozen.get('text') or '').strip()}"
        elif action == "press_key":
            name = f"press_key {frozen['text']}"
        before = digest(frozen)

        asked_at = time.monotonic()
        approved, asked = ask({"action": name, "shown": shown, "text": str(frozen.get("text") or "")})
        if not approved:
            return None, None, "denied", ""
        if not asked:
            return refuse("nobody was shown this input, so it is not approved")
        if time.monotonic() - asked_at > APPROVAL_SECONDS:
            return refuse("the approval is too old")
        if cancelled and cancelled():
            return refuse("cancelled")
        why = refusal()                             # the screen may have locked while the question waited
        if why:
            return refuse(why)

        if digest(dict(args, action=action, **({"text": frozen["text"]} if action == "press_key" else {}))) != before:
            note("desktop_approval_invalidated", {"action": action, "reason": "the input changed"},
                 ok=False, actor="agent", risk="high")
            continue
        if target:
            try:
                now = next((w for w in _windows_list() if w.address == target.address), None)
            except GuardError as e:
                return refuse(str(e))
            same = now == target and (action not in _TYPING or focus(target))
            if not same:
                note("desktop_approval_invalidated", {"action": action, "reason": "the target window changed"},
                     ok=False, actor="agent", risk="high")
                continue
        if action in _WINDOW_OPS and target:
            frozen["text"] = target.address         # act on that window, not on whatever matches next
        return frozen, target, "", ""
    return refuse("the input or its window kept changing, so no approval stayed valid")
