"""netcat for scripts: it ends once the service has answered and gone quiet, instead of holding the line open for a minute.
Anything it does not know (listening, UDP, a limit of its own, a terminal) goes to the real one."""
import os
import socket
import sys
import threading
import time

AFTER, NEVER = 2.5, 10.0          # seconds of silence: after an answer, without any


def main(args):
    plain = [a for a in args if not (a.startswith("-") and set(a[1:]) <= set("nv46C") and len(a) > 1)]
    if len(plain) != 2 or not plain[1].isdigit() or plain[0].startswith("-") or sys.stdin.isatty():
        os.execvp("nc", ["nc", *args])
    crlf = any(a.startswith("-") and "C" in a for a in args)
    try:
        s = socket.create_connection((plain[0], int(plain[1])), NEVER)
    except OSError as e:
        sys.exit(f"nc: {plain[0]} port {plain[1]}: {e}")
    state = {"last": time.monotonic(), "ended": False, "heard": False}

    def give():
        while True:
            data = os.read(0, 65536)
            if not data:
                break
            state["heard"] = False
            try:
                s.sendall(data.replace(b"\n", b"\r\n") if crlf else data)
            except OSError:
                break
            state["last"] = time.monotonic()
        state["ended"] = True
    threading.Thread(target=give, daemon=True).start()
    s.settimeout(0.1)
    while True:
        try:
            data = s.recv(65536)
            if not data:
                return
            os.write(1, data)
            state.update(last=time.monotonic(), heard=True)
        except socket.timeout:
            quiet = time.monotonic() - state["last"]
            if state["ended"] and quiet > (AFTER if state["heard"] else NEVER):
                os.write(2, b"\n[nc: the service went quiet, so the line was closed. For a conversation use the session tool or ctfkit.Conn]\n")
                return
        except OSError as e:
            sys.exit(f"nc: {e}")


if __name__ == "__main__":
    main(sys.argv[1:])
