# Package marker so Python 3.10 `unittest discover -s tests/agx4 -t .` resolves tests.agx4 cleanly.
#
# Legacy suites import shared fixtures as top-level siblings (e.g. `from test_coding_agent import
# FakeModel`). With `-t .` the tests directory is no longer on sys.path, so append it here. It is
# appended (never prepended) so root application modules such as `security.py` keep precedence
# over anything under tests/.
import os as _os
import sys as _sys

_TESTS_DIR = _os.path.dirname(_os.path.abspath(__file__))
_sys.path.insert(0, _os.path.join(_os.path.dirname(_TESTS_DIR), "src"))                    # the code; before the folder the tests run in
if _TESTS_DIR not in _sys.path:
    _sys.path.append(_TESTS_DIR)

# The tests keep their state (chats, audit log, undo, agent messages) in a folder of their own, and see neither the keys and
# the search engine in config.env nor the models in Ollama. Without this they wrote into the state of the AGX they are run
# from (/undo there took back a test's file instead of yours), and offline ones got answers from what runs on this computer.
if not _os.environ.get("AGX_STATE_DIR"):
    import atexit as _atexit
    import shutil as _shutil
    import tempfile as _tempfile
    _os.environ["AGX_STATE_DIR"] = _tempfile.mkdtemp(prefix="agx-tests-")
    _atexit.register(_shutil.rmtree, _os.environ["AGX_STATE_DIR"], ignore_errors=True)
_os.environ.setdefault("AGX_CONFIG_FILE", _os.path.join(_os.environ["AGX_STATE_DIR"], "config.env"))
_os.environ["OLLAMA_HOST"] = "127.0.0.1:9"             # nobody listens there

# A test that forgets a stand-in must not lock your screen, turn the laptop off, change the volume or start a timer. These
# programs only ever run as questions ("hyprctl clients") from here.
import subprocess as _subprocess

_HANDS_OFF = {
    "hyprctl": {"dispatch", "keyword", "reload", "kill", "eval", "notify"}, "loginctl": {"lock-session", "lock-sessions", "unlock-session", "terminate-user"},
    "systemctl": {"poweroff", "reboot", "suspend", "hibernate", "halt", "stop", "start", "restart"}, "wpctl": {"set-volume", "set-mute"},
    "brightnessctl": {"set", "s"}, "playerctl": {"play", "pause", "play-pause", "next", "previous", "stop"},
    **dict.fromkeys(("hyprlock", "swaylock", "gtklock", "waylock", "systemd-run", "shutdown", "poweroff", "reboot", "wtype", "ydotool"))}


class _Popen(_subprocess.Popen):
    def __init__(self, args, *a, **kw):
        words = [args] if isinstance(args, (str, bytes, _os.PathLike)) else list(args)
        name = _os.path.basename(_os.fsdecode(words[0])) if words else ""
        boxed = name == "systemd-run" and "--scope" in words and ("bwrap" in words or words[-1] == "true")  # the CTF sandbox's memory limit
        if name in _HANDS_OFF and not boxed and (_HANDS_OFF[name] is None or _HANDS_OFF[name] & {str(w) for w in words[1:]}):
            raise AssertionError(f"this test reached the real desktop: {' '.join(map(str, words))[:200]}")
        super().__init__(args, *a, **kw)


_subprocess.Popen = _Popen
