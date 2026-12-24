"""A connection to a service that asks and answers in lines, without guessing at pauses."""
import re
import socket
import time

from .box import address

ENDS = re.compile(rb"[:>?$#\]=)%~\xbb][ \t]*$")          # what the end of a prompt looks like


def raw(x):
    return x if isinstance(x, (bytes, bytearray)) else str(x).encode("utf-8", "surrogateescape")


def text(b):
    return bytes(b).decode("utf-8", "backslashreplace")


class Conn:
    """io = Conn("nc host 1337") or Conn("host", 1337); tls=True for ncat --ssl.

    io.banner            what it said before it waited for input
    io.ask("hello")      sends a line, returns the answer without the prompt that follows it
    io.ask_all(lines)    the same for many lines, sent in bunches: thousands of oracle queries in seconds
    io.find(r"token: (\\S+)")   first group of a pattern in the banner
    When the service hangs up, the next ask connects again."""

    def __init__(self, where, port=None, tls=None, timeout=10.0, quiet=0.35):
        self.host, self.port, found = address(f"{where}:{port}" if port else str(where))
        self.tls = found if tls is None else tls
        self.timeout, self.quiet = timeout, quiet
        self.prompts, self.bunches, self.raw = [], None, b""
        self.s = None
        self.open()

    def open(self):
        self.close()
        t0 = time.monotonic()
        self.s = socket.create_connection((self.host, self.port), self.timeout)
        self.quiet = max(self.quiet, min(3 * (time.monotonic() - t0), 2))      # a far service is slower between two pieces
        if self.tls:
            import ssl
            ctx = ssl.create_default_context()
            ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
            self.s = ctx.wrap_socket(self.s, server_hostname=self.host)
        self.ended = False
        self.banner = self.read(self.timeout if not self.prompts else self.timeout / 2)
        return self.banner

    def close(self):
        if self.s is not None:
            try:
                self.s.close()
            except OSError:
                pass

    def find(self, pattern, where=None):
        m = re.search(pattern, self.banner if where is None else where)
        return (m.group(1) if m.groups() else m.group(0)) if m else ""

    # -- reading
    def _recv(self, wait):
        """A piece, b"" when it hung up, None when nothing came."""
        try:
            self.s.settimeout(max(wait, 0.0005))
            got = self.s.recv(65536)
        except (socket.timeout, BlockingIOError):
            return None
        except OSError as e:
            if "want read" in str(e).lower() or "timed out" in str(e).lower():
                return None
            got = b""
        self.ended = self.ended or not got
        return got

    def _prompt(self, got):
        """Length of the known prompt at the end of what came, or 0."""
        tail = bytes(got[-160:])
        for rx in self.prompts:
            m = re.search(rx + rb"$", tail)
            if m:
                return len(m.group(0))
        return 0

    def _learn(self, got):
        tail = bytes(got).rsplit(b"\n", 1)[-1]
        if 0 < len(tail) <= 80 and ENDS.search(tail) and not re.search(rb"[0-9a-fA-F]{16}", tail) and not self._prompt(got):
            self.prompts = ([re.sub(rb"\d+", rb"\\d+", re.escape(tail))] + self.prompts)[:8]

    def read(self, wait=None):
        """Everything up to the next prompt; where no prompt is known yet, up to a moment of silence."""
        got, begun = bytearray(), time.monotonic()
        wait = self.timeout if wait is None else wait
        while not self.ended:
            at_prompt = got and self._prompt(got)
            piece = self._recv(0 if at_prompt else self.quiet if got else wait)
            if piece is None or time.monotonic() - begun > max(wait, 60):
                break
            got += piece
        if not self.ended:
            self._learn(got)
        self.raw = bytes(got)
        cut = self._prompt(got)
        return text(got[:len(got) - cut] if cut else got).strip("\r\n")

    def send(self, line, end=b"\n"):
        self.s.settimeout(self.timeout)
        self.s.sendall(raw(line) + end)

    def ask(self, line="", wait=None):
        for again in (True, False):
            if self.ended:
                self.open()
            try:
                self.send(line)
                got = self.read(wait)
            except OSError:
                self.ended, got = True, ""
            if got or not self.ended or not again or self.raw:
                return got                                   # one that hung up before it answered is asked once more
        return got

    # -- many at once
    def _bunch(self, lines):
        """Answers to lines sent together: as many as came."""
        self.s.settimeout(self.timeout)
        self.s.sendall(b"".join(raw(x) + b"\n" for x in lines))
        got, n = bytearray(), len(lines)
        rx = re.compile(b"|".join(self.prompts)) if self.prompts else None
        done = (lambda: len(rx.findall(got)) >= n) if rx else (lambda: got.count(b"\n") >= n * self.per)
        while not self.ended and not done():
            piece = self._recv(max(self.timeout / 2, 4 * self.quiet))
            if not piece:
                break
            got += piece
        if rx:
            parts = rx.split(bytes(got))[:-1]
        else:
            rows = bytes(got).split(b"\n")
            parts = [b"\n".join(rows[i:i + self.per]) for i in range(0, len(rows) - self.per, self.per)]
        return [text(p).strip("\r\n") for p in parts[:n]]

    def ask_all(self, lines, window=64):
        lines, out = list(lines), []
        if self.bunches is None and len(lines) > 3:           # does it take several lines at once?
            a, b = lines[:2]
            ra = self.ask(a)
            self.per = self.raw.count(b"\n")
            rb = self.ask(b)
            try:
                same = self.raw.count(b"\n") == self.per
                self.bunches = not self.ended and bool(self.prompts or self.per and same) and self._bunch([a, b, a]) == [ra, rb, ra]
            except OSError:
                self.bunches = False
            if not self.bunches:                              # its answers to the test are still under way: start afresh
                self.open()
            out = [ra, rb]
        stuck = 0
        while len(out) < len(lines):
            rest = lines[len(out):len(out) + window]
            if not self.bunches or len(rest) == 1:
                out.append(self.ask(rest[0]))
                continue
            try:
                if self.ended:
                    self.open()
                got = self._bunch(rest)
            except OSError:
                self.ended, got = True, []
            out += got
            stuck = 0 if got else stuck + 1
            if len(got) < len(rest) and not self.ended:
                self.open()                                   # out of step: never mix up answers
            if stuck > 2:
                self.bunches, stuck = False, 0
        return out
