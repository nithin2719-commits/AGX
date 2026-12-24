"""Tested attack code for CTF solving, callable from the `python` tool inside the sandbox.

Reach for these before writing a socket loop or a crypto attack by hand: they handle the parts that
usually go wrong (a prompt that never ends, a reconnect, the bit order of a Mersenne untemper).

    from ctfkit import Conn
    io = Conn("nc chal.example.org 1337")      # also "host:port", ssl://, an s_client line, or (host, port)
    print(io.banner); print(io.ask("1"))       # one request, one answer, no guessing at pauses
    answers = io.ask_all(range(256))            # many lines, pipelined when the service allows it

    from ctfkit import pyjail
    j = pyjail(io.ask)                          # learns the filter, writes the escape, gives a shell
    print(j.solve())                            # reads the flag file; j.sh(cmd) / j.read(path) / j.py(expr)

    from ctfkit import ssti
    import requests; s = requests.Session()
    t = ssti(lambda p: s.post(url, data={"q": p}).text)     # finds the engine, beats the filter
    print(t.solve()); print(t.engine, t.payload)

    from ctfkit import crypto
    plain = crypto.padding_oracle(ct, ask)      # ask(list_of_cts) -> list of bools (good padding?)
    key = crypto.crack_token(io.ask_all, token) # a CBC token service, broken without knowing its words

    from ctfkit import pwn
    print(pwn.facts("./chal"))                  # how to start it, its protections, what overflows and where, format strings

Everything here has tests in tests/test_ctfkit.py and was checked against real services and ciphers.
`Stuck` is raised when no form of an attack passes the target's filter."""
from . import crypto, pwn
from .box import address
from .jail import Stuck, pyjail
from .net import Conn
from .ssti import ssti, template_signs

__all__ = ["Conn", "address", "pyjail", "ssti", "template_signs", "crypto", "pwn", "Stuck"]
