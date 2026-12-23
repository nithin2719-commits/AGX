"""Where your desktop session is, locking it, and turning the computer off in a while.

The dashboard starts at boot, before anyone has logged in, so its own environment names no display, and whatever it
starts inherits that gap: window manager commands find nothing, and a lock screen started from it crashes. Everything
that touches the desktop asks here instead of reading os.environ."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time

LOCKERS = frozenset({"hyprlock", "swaylock", "gtklock", "waylock", "swaylock-effec"})     # /proc comm is cut at 15
# What a program needs to find the desktop. Commands run from the phone or the web app get these too.
SESSION_VARS = ("XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "WAYLAND_DISPLAY", "DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE",
                "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE")


# ------------------------------------------------------------------ finding it
def hyprland(runtime: str, display: str = "") -> tuple[str, str]:
    """The running Hyprland as (instance, Wayland display), or ("", "").

    Folders of sessions that ended stay behind, so its process has to be alive. With several running the oldest is the
    one you sit at (a preview or a test nested in it starts later), unless `display` says which."""
    base, alive, unsure = os.path.join(runtime, "hypr"), [], []
    try:
        names = os.listdir(base)
    except OSError:
        return "", ""
    for name in names:
        try:
            since = os.stat(os.path.join(base, name, ".socket.sock")).st_mtime
        except OSError:
            continue
        try:
            with open(os.path.join(base, name, "hyprland.lock"), encoding="utf-8") as fh:
                pid, _, shown = fh.read().partition("\n")
            if os.path.isdir(f"/proc/{int(pid)}"):
                alive.append((since, name, shown.strip()))
        except (OSError, ValueError):
            unsure.append((since, name, ""))            # an older version, which leaves no such note
    if display and any(shown for _, _, shown in alive):
        alive = [a for a in alive if a[2] == display]
        unsure = []
    if alive:
        return min(alive)[1:]
    return max(unsure)[1:] if unsure else ("", "")


def session_env() -> dict[str, str]:
    """This process's environment, pointed at your desktop session even when it was started without one."""
    env = dict(os.environ)
    if not sys.platform.startswith("linux"):
        return env
    runtime = env.get("XDG_RUNTIME_DIR") or f"/run/user/{getattr(os, 'getuid', lambda: 0)()}"
    env["XDG_RUNTIME_DIR"] = runtime
    if not env.get("DBUS_SESSION_BUS_ADDRESS") and os.path.exists(os.path.join(runtime, "bus")):
        env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={runtime}/bus"
    display, sig = env.get("WAYLAND_DISPLAY", ""), env.get("HYPRLAND_INSTANCE_SIGNATURE", "")
    if display and not os.path.exists(os.path.join(runtime, display)):
        display = ""                                    # inherited from a session that has ended
    if not (display and sig and os.path.exists(os.path.join(runtime, "hypr", sig, ".socket.sock"))):
        sig, shown = hyprland(runtime, display)
        display = display or shown or _first(runtime, r"wayland-\d+")
    for name, value in (("WAYLAND_DISPLAY", display), ("HYPRLAND_INSTANCE_SIGNATURE", sig)):
        if value:
            env[name] = value
        else:
            env.pop(name, None)
    if not env.get("DISPLAY"):
        x11 = _first("/tmp/.X11-unix", r"X\d+")
        if x11:
            env["DISPLAY"] = ":" + x11[1:]
    if sig:
        env.setdefault("XDG_CURRENT_DESKTOP", "Hyprland")
    if display:
        env.setdefault("XDG_SESSION_TYPE", "wayland")
    return env


def _first(folder: str, pattern: str) -> str:
    try:
        return min((n for n in os.listdir(folder) if re.fullmatch(pattern, n)), default="", key=lambda n: (len(n), n))
    except OSError:
        return ""


# ------------------------------------------------------------------ locking it
def _ask(cmd: list[str], env: dict[str, str]) -> str | None:
    """What a command says, or None when it is missing, slow or refuses."""
    try:
        r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return (r.stdout or "") if r.returncode == 0 else None


def locker_running() -> str:
    """The lock screen program running as you, or ''."""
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
            continue                                    # it ended while we looked
        if comm in LOCKERS:
            return comm
    return ""


def _login_session(env: dict[str, str]) -> str:
    """logind's id of your graphical session. A service belongs to none itself, so it has to be named."""
    return (_ask(["loginctl", "show-user", str(os.getuid()), "-p", "Display", "--value"], env) or "").strip()


def screen_locked(env: dict[str, str] | None = None) -> bool:
    """Whether a lock screen is up. Hyprland's own word counts; without Hyprland, a locker or logind's hint does."""
    env = env or session_env()
    if env.get("HYPRLAND_INSTANCE_SIGNATURE"):
        try:
            return json.loads(_ask(["hyprctl", "locked", "-j"], env) or "")["locked"] is True
        except (ValueError, KeyError, TypeError):
            pass
    sid = _login_session(env)
    return bool(locker_running()) or bool(
        sid and (_ask(["loginctl", "show-session", sid, "-p", "LockedHint", "--value"], env) or "").strip() == "yes")


def lock_screen(wait: float = 6.0) -> tuple[bool, str]:
    """Lock the screen and check that it happened: (whether it is locked, what to say).

    The session manager is asked first, so the locker you set up for your desktop starts. It refuses some sessions (one
    that greetd logs in by itself, for example) and nobody may be listening, so then Hyprland starts hyprlock. AGX never
    starts a locker itself: that one would crash without a display, and be killed, leaving the screen stuck, when the
    command's time was up or the service restarted."""
    env = session_env()
    if screen_locked(env):
        return True, "Already locked"

    def locked_soon():
        end = time.monotonic() + wait
        while time.monotonic() < end:
            if screen_locked(env):
                return True
            time.sleep(0.15)
        return False

    sid = _login_session(env)
    asked = _ask(["loginctl", "lock-session", *([sid] if sid else [])], env) is not None
    if asked and locked_soon():
        return True, "Locked"
    if env.get("HYPRLAND_INSTANCE_SIGNATURE") and shutil.which("hyprlock"):
        if _ask(["hyprctl", "dispatch", "exec", "pidof hyprlock || hyprlock"], env) is not None and locked_soon():
            return True, "Locked"
        return False, "hyprlock did not come up, so the screen is not locked"
    if not asked:
        return False, "this session cannot be locked from here"
    return False, "nothing answered the lock request, so the screen is not locked (is an idle daemon such as hypridle running?)"


# ------------------------------------------------------------------ in a while
POWER = {"sleep": ("Put the computer to sleep", "Going to sleep", "suspend"),
         "reboot": ("Restart the computer", "Restarting", "reboot"),
         "poweroff": ("Shut the computer down", "Shutting down", "poweroff")}
LATEST = 24 * 60                                        # minutes ahead that something can be set for
TIMERS = ("agx-lock", "agx-power")                      # one of each at most: the last thing you said counts
# The timer waits in your own systemd, so restarting AGX does not lose it. A laptop that slept past the time is left alone,
# and the last minute is announced: whoever is sitting there may have work open.
_THEN = ('[ "$(date +%s)" -le "$1" ] || exit 0; notify-send -u critical -a AGX "$2 in a minute" "To stop it: agx pc cancel"; '
         'sleep 60; exec systemctl "$3"')
_AGX = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "agx.py")


def clock(after: int) -> str:
    """The time it is in `after` minutes."""
    return time.strftime("%H:%M", time.localtime(time.time() + after * 60))


def power_question(args: dict) -> str:
    """What is asked before the computer is turned off: "Shut the computer down at 23:40?"."""
    what = POWER.get(str(args.get("action")), ("Go ahead",))[0]
    return what + (f" at {clock(int(args['after']))}" if args.get("after") else "") + "?"


def later(op: str, after: int) -> tuple[bool, str]:
    """Lock, sleep, restart or shut down in `after` minutes: (whether it is set, what to say)."""
    if not 1 <= after <= LATEST:
        return False, "it can be set for 1 minute to 24 hours from now"
    env, said = session_env(), f"{'Locking' if op == 'lock' else POWER[op][1]} at {clock(after)}"
    if sys.platform == "win32":
        if op not in ("reboot", "poweroff"):
            return False, "only a restart or a shutdown can be set for later on Windows"
        _ask(["shutdown", "/a"], env)
        done = _ask(["shutdown", "/r" if op == "reboot" else "/s", "/t", str(after * 60)], env)
    else:
        unit = TIMERS[op != "lock"]
        _ask(["systemctl", "--user", "stop", unit + ".*"], env)
        do = [sys.executable, _AGX, "pc", "lock"] if op == "lock" else [
            "sh", "-c", _THEN, unit, str(int(time.time()) + (after + 5) * 60), POWER[op][1], POWER[op][2]]
        done = _ask(["systemd-run", "--user", "--quiet", "--collect", f"--unit={unit}", f"--description=AGX: {said}",
                     f"--on-active={after if op == 'lock' else after - 1}min", "--timer-property=AccuracySec=1s", *do], env)
    return (True, said) if done is not None else (False, "the timer could not be set")


def planned() -> list[str]:
    """What is set for later: ["Shutting down at 23:40"]."""
    if not sys.platform.startswith("linux"):
        return []
    out = _ask(["systemctl", "--user", "list-units", "--all", "--plain", "--no-legend",
                *(t + end for t in TIMERS for end in (".timer", ".service"))], session_env())
    return list(dict.fromkeys(re.findall(r"AGX: (.+? at \d\d:\d\d)", out or "")))


def call_off() -> tuple[bool, str]:
    """Take back what is set for later."""
    if sys.platform == "win32":
        return (True, "Called off") if _ask(["shutdown", "/a"], session_env()) is not None else (True, "Nothing was set")
    was = planned()
    if was and _ask(["systemctl", "--user", "stop", *(t + ".*" for t in TIMERS)], session_env()) is None:
        return False, "it could not be stopped"
    return True, "Called off: " + ", ".join(w[0].lower() + w[1:] for w in was) if was else "Nothing was set"
