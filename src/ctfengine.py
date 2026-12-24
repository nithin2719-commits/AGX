"""Daybreak-style autonomous local CTF solver engine for AGX.

A clean, modular loop:  Ingest -> Classify -> Route model -> Plan -> Execute in
sandbox -> Observe -> Verify (machine oracle, no guessing) -> Pivot.

Design notes
------------
* Reuses the existing solver primitives in ``ctf.py`` (classify, installed
  models, flag regex) and AGX's tested bubblewrap sandbox
  (``agx_env.platforms.sandbox.run_sandboxed_command``) rather than reinventing
  them or pulling a Docker image.
* The **verifier is a machine oracle**: a challenge is SOLVED only when a flag
  (matching the flag format) is found inside *recorded evidence* - the real
  stdout/stderr of a sandboxed command, an ingested file's bytes, or a remote
  response. A flag the model merely *claims* is rejected unless it also appears
  in evidence. This is what makes "no guessing" enforceable.
* Everything heavy (disassembly, pcaps, strings dumps) is written to disk; only
  truncated structured slices go back to the model.

Nothing here drives a model by itself; the loop takes an ``act`` callback so it
can be driven by AGX's agent, a local Ollama model, or - in tests - a scripted
agent. That keeps every component unit-testable without network or GPU.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field, asdict
from typing import Any, Callable, Optional

import ctf  # sibling module: classify(), installed(), FLAG_RX, find_flags()

from agx_env.core import confined

try:
    from agx_env.platforms.sandbox import run_sandboxed_command, sandbox_capabilities
except Exception:                                    # pragma: no cover - fallback for odd layouts
    run_sandboxed_command = None
    def sandbox_capabilities():
        return {"os_namespace_sandbox": False, "backend": "none"}

RUNS_ROOT = os.path.expanduser(os.environ.get("AGX_CTF_RUNS", "~/ctf_runs"))
# Flag content is PRINTABLE ASCII (no control chars) - this both matches real
# flag formats and stops a brute-force decode's binary garbage from being
# mistaken for a flag. Non-greedy so it stops at the first closing brace.
DEFAULT_FLAG_RX = r"([A-Za-z0-9_]{1,32}\{[\x20-\x7e]{1,256}?\})"


def normalize_flag_regex(raw: str) -> str:
    """Turn shorthand flag formats like ``flag{}`` or ``CTF{...}`` into a real
    matching regex; leave empty -> DEFAULT_FLAG_RX and real regexes untouched."""
    s = (raw or "").strip()
    if not s:
        return DEFAULT_FLAG_RX
    m = re.fullmatch(r"([A-Za-z0-9_]{1,32})\{(?:\.{2,3}|flag|secret|xxx|\s*)\}", s, re.I)
    if m:
        return rf"({re.escape(m.group(1))}\{{[\x20-\x7e]{{1,256}}?\}})"
    return s


# ----------------------------------------------------------------- model router
# Category -> ordered match-keys. route() returns installed models whose name
# contains a key, best first, then a graceful fallback. Keys are substrings so
# they match both the hf.co catalog names and the eriktonon/huihui tags, and we
# never hardcode a model that is not actually pulled.
ROUTE: dict[str, list[str]] = {
    "triage":    ["Cyber-Ornith", "qwen3.8-uncensored", "qwen2.5-coder-abliterate", "notmythos", "hermes3"],
    "web":       ["BugTraceAI", "Qwensploit", "DeepHat", "qwen3.5-abliterated", "baronllm", "qwen3.8-uncensored", "qwen3-abliterated"],
    "rev":       ["Ghidra-v2", "llm4decompile", "devstral2", "gemma-4-12B-offsec", "qwen2.5-coder", "IL2CPP"],
    "pwn":       ["VulnLLM-R", "DeepHat", "qwen3-coder-uncensored", "devstral2", "qwen2.5-coder"],
    "crypto":    ["heretic", "DeepSeek-V4-Pro", "devstral2", "Qwythos", "qwen3.8-uncensored"],
    "forensics": ["YARA-Thinker", "PcapLog", "Qwythos", "Forensics", "qwen3.8-uncensored"],
    "osint":     ["foundation-sec", "REDCELL", "qwen3.8-uncensored", "hermes3"],
    "misc":      ["qwen3.8-uncensored", "Cyber-Ornith", "notmythos", "hermes3", "qwen2.5-coder-abliterate"],
    "web/ad":    ["BugTraceAI", "baronllm", "foundation-sec"],
}
# Heavier models to escalate to when stalled (checked installed-first too).
ESCALATION = ["nemotron-3-nano", "qwen3-coder-uncensored:30b", "Cyber-Tiel-Coder-35B",
              "qwen4-uncensored", "devstral2"]

# Category -> the MCP servers worth exposing for it. Keeping the per-run tool
# set small stops 8-9B models choking on huge schemas. Ids match AGX's mcp.json
# / the mcpclient CATALOG. hexstrike-ai is broad so it rides along everywhere.
MCP_SUBSET: dict[str, list[str]] = {
    "web":       ["hexstrike-ai", "nuclei-mcp", "chrome-devtools", "playwright", "caido-mcp", "cve-mcp"],
    "web/ad":    ["hexstrike-ai", "nuclei-mcp", "cve-mcp", "hashcat-mcp", "bloodhound-mcp"],
    "rev":       ["hexstrike-ai", "r2mcp", "ghidra-mcp"],
    "pwn":       ["hexstrike-ai", "gdb", "r2mcp", "cve-mcp"],
    "crypto":    ["cyberchef", "hashcat-mcp", "hexstrike-ai"],
    "forensics": ["wireshark", "volatility-mcp", "hashcat-mcp", "cyberchef", "hexstrike-ai"],
    "osint":     ["cve-mcp", "hexstrike-ai"],
    "misc":      ["hexstrike-ai", "cyberchef", "hashcat-mcp"],
}

# Concise category methodology hints (no challenge spoilers — keeps 7B-9B planners focused).
PLAYBOOK: dict[str, str] = {
    "web":       "Inspect headers/HTML/JS/robots/cookies first; test SQLi/SSTI/IDOR/JWT/traversal with targeted curl.",
    "web/ad":    "Enumerate web endpoints, auth tokens, CVEs, and crackable hashes before pivoting.",
    "rev":       "Check file/readelf headers, strings, objdump -s -j .rodata / -j .data, objdump -d -M intel, r2 -q, AND try safe sandboxed execution (chmod +x <f> && timeout 5 ./<f>) or gdb -batch.",
    "pwn":       "Check readelf protections (NX/RELRO/PIE/Canary), symbols, vulnerable libc calls; write a Python PoC.",
    "crypto":    "Detect encoding layers (base64/base32/hex/rot13), XOR/Vigenere/RSA parameters; write small Python decoders.",
    "forensics": "Run file, strings, binwalk, /usr/bin/vendor_perl/exiftool, and tshark -q -z io,phs / -T fields on pcaps.",
    "osint":     "Cross-check public identifiers, headers, metadata, and CVE references passively.",
    "misc":      "Inspect file magic, hidden bytes, trailing data, archive layers, and encodings systematically.",
}


def mcp_subset(category: str) -> list[str]:
    """MCP server ids relevant to a category (small, so model prompts stay lean)."""
    return MCP_SUBSET.get((category or "misc").lower(), MCP_SUBSET["misc"])


def _port_open(host: str, port: int, timeout: float = 0.25) -> bool:
    import socket
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def active_mcp_servers(category: str) -> list[str]:
    """Subset of MCP_SUBSET[category] that are ACTUALLY wired in ~/.agx/mcp.json
    and reachable right now (avoids advertising dead tools to small models)."""
    cfg_path = os.path.expanduser("~/.agx/mcp.json")
    try:
        with open(cfg_path, encoding="utf-8") as fh:
            configured = set((json.load(fh).get("mcpServers") or {}).keys())
    except Exception:
        configured = set()
    out: list[str] = []
    for mid in mcp_subset(category):
        if mid not in configured:
            continue
        if mid == "hexstrike-ai" and not _port_open("127.0.0.1", 8889):
            continue
        out.append(mid)
    return out


_MCP_SCHEMA_CACHE: dict[str, list[str]] = {}
_MCP_CACHE_LOCK = threading.Lock()


def active_mcp_schemas(category: str, *, max_per_server: int = 16) -> dict[str, list[str]]:
    """Compact cached ``{server_id: ["tool(req1,req2)", ...]}`` for active MCP
    servers in ``category`` so small models emit exact tool names instead of guessing."""
    out: dict[str, list[str]] = {}
    for mid in active_mcp_servers(category):
        with _MCP_CACHE_LOCK:
            cached = _MCP_SCHEMA_CACHE.get(mid)
        if cached is None:
            sigs: list[str] = []
            try:
                import mcpclient
                srv = mcpclient.server(mid)
                for t in (srv.tools or []):
                    tname = str(t.get("name") or "").strip()
                    if not tname:
                        continue
                    req = [str(r) for r in ((t.get("inputSchema") or {}).get("required") or [])][:4]
                    sigs.append(f"{tname}({','.join(req)})")
            except Exception:
                sigs = []
            with _MCP_CACHE_LOCK:
                _MCP_SCHEMA_CACHE[mid] = sigs
            cached = sigs
        if cached:
            out[mid] = cached[:max_per_server]
    return out


# Genuine aliasrobotics/cai cloned from GitHub (NOT PyPI cai-framework).
CAI_ROOT = os.path.expanduser("~/tools/cai")
CAI_PY = os.path.join(CAI_ROOT, ".venv", "bin", "python")
CAI_BIN = os.path.join(CAI_ROOT, ".venv", "bin", "cai")

# Tools intentionally marked STAGED (need external licenses, daemons, or newer bins).
# Note: volatility-mcp is patched for Linux, verified live (18 tools), and wired.
STAGED_TOOLS: list[dict[str, str]] = [
    {"id": "IDA", "requires": "Commercial license + IDA installation"},
    {"id": "Burp Pro", "requires": "Commercial license + running Burp REST/MCP server"},
    {"id": "BloodHound CE", "requires": "Docker stack (BloodHound CE + Neo4j)"},
    {"id": "Metasploit", "requires": "msfrpcd daemon running + credentials"},
    {"id": "Sliver", "requires": "Sliver server/operator config"},
    {"id": "pentagi", "requires": "Docker stack (upstream clone failed/needs infra)"},
    {"id": "shannon", "requires": "Docker stack + API credentials"},
    {"id": "r2mcp", "requires": "radare2 >= 6.2.6 required (have 6.2.2), then make in ~/tools/radare2-mcp"},
    {"id": "ghidra-mcp", "requires": "Ghidra GUI + GhidraMCP plugin active"},
    {"id": "caido-mcp", "requires": "Caido app + MCP plugin running"},
]


def cai_status() -> dict:
    """Report whether the genuine aliasrobotics/cai clone & venv are ready."""
    ok_src = os.path.isdir(os.path.join(CAI_ROOT, "src", "cai"))
    ok_bin = os.path.isfile(CAI_BIN) and os.access(CAI_BIN, os.X_OK)
    return {
        "ready": bool(ok_src and ok_bin),
        "root": CAI_ROOT,
        "bin": CAI_BIN if ok_bin else "",
        "python": CAI_PY if os.path.isfile(CAI_PY) else "",
        "source_verified": ok_src,
    }


def _installed_names() -> list[str]:
    try:
        return list(ctf.installed().keys())
    except Exception:
        return []


def _match(keys: list[str], names: list[str]) -> list[str]:
    """Installed model names matching any key, in key order, de-duplicated."""
    out: list[str] = []
    low = {n: n.lower() for n in names}
    for k in keys:
        kl = k.lower()
        for n in names:
            if kl in low[n] and n not in out:
                out.append(n)
    return out


def route(category: str, *, escalate: bool = False, names: Optional[list[str]] = None) -> list[str]:
    """Ordered list of INSTALLED models for a category, best first, with a
    graceful fallback to any installed tool-capable cyber/agent model. Empty
    only if literally nothing is pulled (caller then uses a cloud driver)."""
    names = names if names is not None else _installed_names()
    keys = ROUTE.get((category or "misc").lower(), ROUTE["misc"])
    picks = _match(ESCALATION if escalate else keys, names)
    if escalate:
        return picks                                  # escalation = heavier MoEs only
    picks += [m for m in _match(ESCALATION, names) if m not in picks]  # heavies as last resort
    # Graceful fallback: rank installed tool-capable models by empirical
    # strength (coder models ahead of generic chat) instead of ollama list order.
    fallback: list[tuple[int, str]] = []
    for n in names:
        if n in picks:
            continue
        if not re.search(r"coder|hermes|qwen|dolphin|devstral|gpt-oss|cyber|notmythos|whiterabbit", n, re.I):
            continue
        nl = n.lower()
        if "coder" in nl and "abliterat" in nl:
            rank = 0
        elif "coder" in nl:
            rank = 1
        elif "qwen" in nl:
            rank = 2
        elif "cyber" in nl or "whiterabbit" in nl or "notmythos" in nl:
            rank = 3
        elif "hermes" in nl:
            rank = 4
        else:
            rank = 5
        fallback.append((rank, n))
    fallback.sort(key=lambda t: t[0])
    picks.extend(n for _, n in fallback)
    return picks


def unload(model: str) -> bool:
    """Free VRAM/RAM by asking Ollama to drop a model now (keep_alive=0)."""
    try:
        import providers
        providers._http(providers.OLLAMA + "/api/generate", method="POST",
                        data={"model": model, "keep_alive": 0}, timeout=10)
        return True
    except Exception:
        try:
            import subprocess
            subprocess.run(["ollama", "stop", model], timeout=15,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except Exception:
            return False


def unload_all() -> list[str]:
    """Drop every model currently loaded in Ollama VRAM/RAM (keep_alive=0)."""
    import urllib.request
    dropped: list[str] = []
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/ps", timeout=5) as r:
            models = (json.load(r).get("models") or [])
    except Exception:
        return dropped
    for m in models:
        name = m.get("name") or m.get("model") or ""
        if name and unload(name):
            dropped.append(name)
    return dropped


def _is_printable_ascii(b: bytes, min_ratio: float = 0.92) -> bool:
    if not b:
        return False
    ok = sum(1 for c in b if 32 <= c < 127 or c in (9, 10, 13))
    return (ok / len(b)) >= min_ratio


_WORDS = re.compile(r"\b(the|and|you|your|this|that|with|for|are|is|flag|pass|password|secret|key|user|admin|http|https|import|function|return|echo|bash)\b"
                    r"|\w{2,8}\{", re.I)


def _says_something(text: str) -> bool:
    """Two different everyday words in it, or something shaped like the start of a flag."""
    hits = {m.group(0).lower() for m in _WORDS.finditer(text)}
    return len(hits) > 1 or any(h.endswith("{") for h in hits)


def auto_peel(raw: bytes, *, max_depth: int = 5, max_states: int = 40,
              max_bytes: int = 262144, oracle: Optional["Oracle"] = None) -> list[dict]:
    """Deterministic, bounded multi-layer CTF decoder (pure stdlib).

    Peels base64, base32, base85, hex, URL-encoding, gzip, zlib, ROT13, reverse,
    and single-byte XOR (<= 8 KB). Returns discovered readable layers and any
    flag candidates certified by ``oracle`` (zero guessing).
    """
    import base64, codecs, urllib.parse, zlib
    from collections import deque

    if not raw or len(raw) > max_bytes:
        return []
    seen: set[str] = set()
    findings: list[dict] = []
    q: deque[tuple[bytes, str, int]] = deque()

    def _inflate(blob: bytes, wbits: int) -> bytes:
        # never more than one byte past the limit: 250 KB of gzip can hold 250 MB
        return zlib.decompressobj(wbits).decompress(blob, max_bytes + 1)

    def _push(blob: bytes, chain: str, depth: int) -> None:
        if not blob or len(blob) > max_bytes or len(seen) >= max_states:
            return
        h = hashlib.sha256(blob).hexdigest()[:16]
        if h in seen:
            return
        seen.add(h)
        q.append((blob, chain, depth))

    _push(raw.strip(), "raw", 0)
    # Also seed top long ASCII-encoded tokens embedded in binaries / PCAPs
    # (split cleanly past URL/header prefixes like `?data=` or `token:`).
    carved: set[bytes] = set()
    carved.update(re.findall(rb"[A-Za-z0-9+/]{12,4096}={0,2}", raw))
    for seg in re.split(rb"[\s?&:=\r\n\"'<>(),;]+", raw):
        if 12 <= len(seg) <= 4096:
            carved.add(seg)
    for tok in sorted(carved, key=len, reverse=True)[:12]:
        _push(tok, "carved", 0)

    def _record(chain: str, blob: bytes) -> None:
        if not _is_printable_ascii(blob):
            return
        txt = blob.decode("ascii", "replace")
        if oracle is not None:
            oracle.add_evidence(txt)
            cands = oracle.flags_in(txt)
            if oracle.generic:
                cands = [c for c in cands if oracle._prefix(c) in COMMON_PREFIXES]
            for f in cands:
                if oracle.verify(f):
                    findings.append({"chain": chain, "flag": f, "preview": _smart_slice(txt, 220)})
                    return
        if "rot13" in chain and not _says_something(txt):       # every text has a rot13; most say nothing
            return
        if chain != "raw" and len(txt.strip()) >= 8 and len(findings) < 12:
            findings.append({"chain": chain, "flag": "", "preview": _smart_slice(txt, 220)})

    while q:
        blob, chain, depth = q.popleft()
        if depth > 0:
            _record(chain, blob)
            if any(f.get("flag") for f in findings):
                return findings
        if depth >= max_depth:
            continue
        stripped = b"".join(blob.split())

        # Compression (magic-checked)
        if blob[:2] == b"\x1f\x8b":
            try:
                _push(_inflate(blob, 31), f"{chain}->gzip", depth + 1)
            except Exception:
                pass
        if len(blob) >= 6 and blob[0] == 0x78 and blob[1] in (0x01, 0x5E, 0x9C, 0xDA):
            try:
                _push(_inflate(blob, 15), f"{chain}->zlib", depth + 1)
            except Exception:
                pass

        # Textual encodings
        if len(stripped) >= 8 and len(stripped) % 4 == 0 and re.fullmatch(rb"[A-Za-z0-9+/]+={0,2}", stripped):
            try:
                dec = base64.b64decode(stripped, validate=True)
                if dec and dec != blob:
                    _push(dec, f"{chain}->b64", depth + 1)
            except Exception:
                pass
        if (len(stripped) >= 8 and (b"-" in stripped or b"_" in stripped)
                and re.fullmatch(rb"[A-Za-z0-9_-]+={0,2}", stripped)):
            try:
                pad = b"=" * ((-len(stripped)) % 4)
                dec = base64.urlsafe_b64decode(stripped + pad)
                if dec and dec != blob:
                    _push(dec, f"{chain}->b64url", depth + 1)
            except Exception:
                pass
        if len(stripped) >= 8 and len(stripped) % 8 == 0 and re.fullmatch(rb"[A-Z2-7]+=*", stripped):
            try:
                dec = base64.b32decode(stripped)
                if dec and dec != blob:
                    _push(dec, f"{chain}->b32", depth + 1)
            except Exception:
                pass
        if (10 <= len(stripped) <= 4096 and _is_printable_ascii(stripped, 1.0)
                and re.fullmatch(rb"[0-9A-Za-z!#$%&()*+\-;<=>?@^_`{|}~]+", stripped)):
            try:
                dec = base64.b85decode(stripped)
                if dec and dec != blob and (
                    _is_printable_ascii(dec, 0.92) or dec[:2] == b"\x1f\x8b"
                    or dec[:4] == b"PK\x03\x04"
                ):
                    _push(dec, f"{chain}->b85", depth + 1)
            except Exception:
                pass
        hex_s = stripped.replace(b":", b"").replace(b"0x", b"")
        if len(hex_s) >= 8 and len(hex_s) % 2 == 0 and re.fullmatch(rb"[0-9a-fA-F]+", hex_s):
            try:
                dec = bytes.fromhex(hex_s.decode("ascii"))
                if dec and dec != blob:
                    _push(dec, f"{chain}->hex", depth + 1)
            except Exception:
                pass
        if b"%" in blob and len(blob) <= 8192:
            try:
                dec = urllib.parse.unquote_to_bytes(blob.decode("ascii"))
                if dec != blob:
                    _push(dec, f"{chain}->url", depth + 1)
            except Exception:
                pass
        if _is_printable_ascii(blob, 0.99) and len(blob) <= 8192:
            txt = blob.decode("ascii", "ignore")
            try:
                r13 = codecs.encode(txt, "rot_13").encode("ascii")
                if r13 != blob and ("{" in txt or any(k in r13.lower() for k in (b"flag{", b"ctf{", b"picoctf{", b"htb{"))):
                    _push(r13, f"{chain}->rot13", depth + 1)
            except Exception:
                pass
            if b"}" in blob and b"{" in blob and blob.find(b"}") < blob.find(b"{"):
                _push(blob[::-1], f"{chain}->rev", depth + 1)
        # Single-byte XOR brute-force (strict: only keep printable hits matching a real flag!)
        if len(blob) <= 8192 and oracle is not None:
            for k in range(1, 256):
                x = bytes(c ^ k for c in blob)
                if b"{" not in x or b"}" not in x:
                    continue
                if not _is_printable_ascii(x, 0.98):
                    continue
                xt = x.decode("ascii", "ignore")
                cands = oracle.flags_in(xt)
                if oracle.generic:
                    cands = [c for c in cands if oracle._prefix(c) in COMMON_PREFIXES]
                if cands:
                    oracle.add_evidence(xt)
                    for f in cands:
                        if oracle.verify(f):
                            findings.append({"chain": f"{chain}->xor(0x{k:02x})", "flag": f, "preview": _smart_slice(xt, 220)})
                            return findings
            # Linear/rolling-index XOR (classic rev/crypto primitive; strictly Oracle-gated)
            if 8 <= len(blob) <= 1024:
                for label, fn in (
                    ("xor+i", lambda b, i, k: b ^ ((k + i) & 0xFF)),
                    ("xor-i", lambda b, i, k: b ^ ((k - i) & 0xFF)),
                    ("xor^i", lambda b, i, k: b ^ (k ^ (i & 0xFF))),
                ):
                    for k in range(256):
                        x = bytes(fn(c, idx, k) for idx, c in enumerate(blob))
                        if b"{" not in x or b"}" not in x:
                            continue
                        if not _is_printable_ascii(x, 0.98):
                            continue
                        xt = x.decode("ascii", "ignore")
                        cands = oracle.flags_in(xt)
                        if oracle.generic:
                            cands = [c for c in cands if oracle._prefix(c) in COMMON_PREFIXES]
                        if cands:
                            oracle.add_evidence(xt)
                            for f in cands:
                                if oracle.verify(f):
                                    findings.append({"chain": f"{chain}->{label}(0x{k:02x})", "flag": f, "preview": _smart_slice(xt, 220)})
                                    return findings
        # Full Caesar (ROT-1..25) when braces appear in printable text (strictly Oracle-gated)
        if oracle is not None and 6 <= len(blob) <= 4096 and b"{" in blob and b"}" in blob and _is_printable_ascii(blob, 0.98):
            txt = blob.decode("ascii", "ignore")
            for shift in range(1, 26):
                if shift == 13:
                    continue
                rot = "".join(
                    chr((ord(ch) - 65 + shift) % 26 + 65) if "A" <= ch <= "Z"
                    else chr((ord(ch) - 97 + shift) % 26 + 97) if "a" <= ch <= "z"
                    else ch
                    for ch in txt
                )
                cands = oracle.flags_in(rot)
                if oracle.generic:
                    cands = [c for c in cands if oracle._prefix(c) in COMMON_PREFIXES]
                if cands:
                    oracle.add_evidence(rot)
                    for f in cands:
                        if oracle.verify(f):
                            findings.append({"chain": f"{chain}->caesar(+{shift})", "flag": f, "preview": _smart_slice(rot, 220)})
                            return findings
    return findings


def _strip_curl_meter(stderr: str) -> str:
    """Drop curl's noisy progress-meter table from stderr while preserving real errors."""
    if not stderr or "% Total" not in stderr:
        return stderr
    keep: list[str] = []
    for line in stderr.replace("\r", "\n").splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith(("% Total", "Dload")):
            continue
        if re.fullmatch(r"[\d.kKmMgG:\-\s]+", s):
            continue
        keep.append(line)
    return "\n".join(keep).strip()


def extract_web_clues(text: str, *, oracle: Optional["Oracle"] = None, max_clues: int = 12) -> list[str]:
    """Passive recon extractor (robots.txt, HTML comments, routes, headers, JWTs).
    Feeds decoded JWT payloads into ``oracle`` so embedded flags are never missed."""
    import base64
    if not text:
        return []
    clues: list[str] = []
    def _add(c: str) -> None:
        c = " ".join(c.split())[:140]
        if c and c not in clues and len(clues) < max_clues:
            clues.append(c)

    for m in re.finditer(r"^\s*(Disallow|Allow|Sitemap)\s*:\s*(\S+)", text, re.I | re.M):
        _add(f"robots {m.group(1)}: {m.group(2)}")
    for m in re.finditer(r"<!--(.*?)-->", text, re.S):
        body = " ".join(m.group(1).split())
        if body:
            _add(f"html comment: {body[:100]}")
    for m in re.finditer(r"""(?:href|src|action)\s*=\s*["']([^"'#]{2,100})["']|fetch\(\s*["']([^"']{2,100})["']""", text, re.I):
        link = m.group(1) or m.group(2) or ""
        if link.startswith(("http://", "https://", "/")):
            _add(f"route: {link}")
    for m in re.finditer(r"^\s*(Set-Cookie|X-[A-Za-z0-9-]+)\s*:\s*([^\r\n]{1,120})", text, re.I | re.M):
        hk = m.group(1).lower()
        if hk in ("x-content-type-options", "x-frame-options", "x-xss-protection", "x-powered-by"):
            continue
        _add(f"header {m.group(1)}: {m.group(2).strip()}")
    for m in re.finditer(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*", text):
        tok = m.group(0)
        parts = tok.split(".")
        try:
            hdr = base64.urlsafe_b64decode(parts[0] + "=" * ((-len(parts[0])) % 4)).decode("utf-8", "replace")
            pay = base64.urlsafe_b64decode(parts[1] + "=" * ((-len(parts[1])) % 4)).decode("utf-8", "replace")
            if oracle is not None:
                oracle.add_evidence(hdr, pay)
            _add(f"jwt hdr={hdr} payload={pay}")
        except Exception:
            pass
    return clues


def _check_image_trailer(data: bytes) -> Optional[tuple[str, bytes]]:
    """Detect bytes appended after PNG IEND or JPEG EOI markers (classic stego)."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        pos = data.find(b"IEND\xaeB`\x82")
        if pos >= 0:
            end = pos + 8
            if end < len(data):
                return (f"PNG trailer +{len(data) - end}B @0x{end:x}", data[end:end + 65536])
    elif data[:3] == b"\xff\xd8\xff":
        pos = data.rfind(b"\xff\xd9")
        if pos >= 0:
            end = pos + 2
            if end < len(data):
                return (f"JPEG trailer +{len(data) - end}B @0x{end:x}", data[end:end + 65536])
    return None


def _elf_protections_summary(readelf_out: str, elf_data: bytes) -> str:
    """Compact checksec-style summary parsed from `readelf -h -lW -d` + bytes."""
    if not readelf_out:
        return ""
    pie = "PIE" if re.search(r"Type:\s+DYN\b", readelf_out) else "no-PIE"
    nx = "NX" if re.search(r"GNU_STACK.*\bRW\b(?!E)", readelf_out) else "no-NX"
    if "GNU_RELRO" in readelf_out:
        relro = "Full-RELRO" if "BIND_NOW" in readelf_out else "Partial-RELRO"
    else:
        relro = "no-RELRO"
    canary = "Canary" if b"__stack_chk_fail" in elf_data else "no-Canary"
    stripped = "stripped" if b".symtab" not in elf_data else "unstripped"
    return f"ELF: {pie}, {nx}, {relro}, {canary}, {stripped}"


def _zip_sqlite_triage(name: str, dst: str, data: bytes, oracle: "Oracle") -> tuple[list[str], list[str]]:
    """Safe stdlib inspection for ZIP archives and SQLite databases."""
    triage_add: list[str] = []
    disc_add: list[str] = []
    if data[:4] == b"PK\x03\x04":
        import zipfile
        try:
            with zipfile.ZipFile(dst) as zf:
                infos = zf.infolist()[:32]
                lines = [
                    f"  {zi.filename} ({zi.file_size}B{' ENCRYPTED' if zi.flag_bits & 1 else ''})"
                    for zi in infos
                ]
                triage_add.append(f"$ zipfile {name}\n" + "\n".join(lines)[:600])
                for zi in infos[:16]:
                    if (zi.flag_bits & 1) or zi.is_dir() or zi.file_size > 65536:
                        continue
                    try:
                        raw = zf.read(zi.filename)
                        oracle.add_evidence(raw.decode("utf-8", "replace"))
                        for pf in auto_peel(raw, max_depth=3, oracle=oracle):
                            if pf.get("flag"):
                                disc_add.append(f"{name}/{zi.filename} [{pf['chain']}] => {pf['flag']}")
                    except Exception:
                        pass
        except Exception:
            pass
    elif data[:16] == b"SQLite format 3\x00":
        import sqlite3
        try:
            con = sqlite3.connect(f"file:{dst}?mode=ro", uri=True)
            try:
                cur = con.cursor()
                tables = cur.execute("SELECT name, sql FROM sqlite_master WHERE type='table' LIMIT 20").fetchall()
                rows: list[str] = []
                for tname, tsql in tables:
                    safe_t = str(tname).replace('"', '""')
                    cnt = cur.execute(f'SELECT COUNT(*) FROM "{safe_t}"').fetchone()[0]
                    rows.append(f"  {tname} ({cnt} rows): {(tsql or '')[:100]}")
                    if cnt <= 20:
                        for rec in cur.execute(f'SELECT * FROM "{safe_t}" LIMIT 20').fetchall():
                            oracle.add_evidence(" ".join(str(x) for x in rec))
                if rows:
                    triage_add.append(f"$ sqlite3 schema {name}\n" + "\n".join(rows)[:800])
            finally:
                con.close()
        except Exception:
            pass
    return triage_add, disc_add


# --------------------------------------------------------------------- sandbox
@dataclass
class ExecResult:
    cmd: str
    rc: int
    stdout: str
    stderr: str
    backend: str
    sandboxed: bool
    timed_out: bool = False
    full_path: str = ""


def _venv_place() -> str:
    """The Python kept for CTF scripts: AGX_CTF_VENV, one already in ~/tools/venv, or AGX's own folder."""
    named, old = os.environ.get("AGX_CTF_VENV"), os.path.expanduser("~/tools/venv")
    return os.path.expanduser(named) if named else old if os.path.isdir(old) else os.path.expanduser("~/.local/share/agx/ctf-venv")


CTF_VENV = _venv_place()
# package on PyPI -> the module it brings
CTF_LIBS = {"pwntools": "pwn", "pycryptodome": "Crypto", "z3-solver": "z3", "requests": "requests", "beautifulsoup4": "bs4",
            "sympy": "sympy", "gmpy2": "gmpy2", "numpy": "numpy", "pillow": "PIL", "scapy": "scapy", "flask-unsign": "flask_unsign",
            "ropgadget": "ropgadget", "ropper": "ropper", "mmh3": "mmh3", "ecdsa": "ecdsa", "networkx": "networkx", "websocket-client": "websocket",
            "msgpack": "msgpack", "cbor2": "cbor2", "dnslib": "dnslib"}
# system packages worth having, by package manager (checked against Arch, Debian 12 and Ubuntu 24.04)
CTF_PACKAGES = {
    "pacman": "sudo pacman -S --needed binwalk foremost perl-image-exiftool sqlmap john hashcat gdb radare2 ltrace wireshark-cli socat nmap zbar sox upx patchelf",
    "apt-get": "sudo apt install binwalk foremost libimage-exiftool-perl steghide sqlmap john hashcat gdb ltrace tshark socat ffuf nmap zbar-tools sox patchelf",
}


def missing_libs() -> list[str]:
    """The CTF libraries this computer's CTF Python does not have (all of them where there is no such Python)."""
    py = os.path.join(CTF_VENV, "bin", "python3")
    if not os.access(py, os.X_OK):
        return list(CTF_LIBS)
    ask = "import importlib.util as u, sys\nprint(*[m for m in sys.argv[1:] if u.find_spec(m) is None])"
    try:
        gone = subprocess.run([py, "-c", ask, *CTF_LIBS.values()], capture_output=True, text=True, timeout=60).stdout.split()
    except (OSError, subprocess.TimeoutExpired):
        return list(CTF_LIBS)
    return [lib for lib, mod in CTF_LIBS.items() if mod in gone]


def setup_python(say=lambda m: None) -> list[str]:
    """Make the CTF Python and put the usual libraries in it. Returns the libraries that could not be installed."""
    py = os.path.join(CTF_VENV, "bin", "python3")
    if not os.access(py, os.X_OK):
        say(f"making a Python for CTF scripts in {CTF_VENV}")
        os.makedirs(os.path.dirname(CTF_VENV), exist_ok=True)
        r = subprocess.run([sys.executable, "-m", "venv", CTF_VENV], capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(((r.stdout + r.stderr).strip().splitlines() or ["python -m venv failed"])[-1]
                               + " (Debian and Ubuntu: sudo apt install python3-venv)")
    want = missing_libs()
    if want:
        say(f"installing {', '.join(want)}")
        pip = [py, "-m", "pip", "install", "-q", "--disable-pip-version-check"]
        if subprocess.run(pip + want, capture_output=True, text=True).returncode:       # one that will not build must not cost the rest
            for lib in want:
                if subprocess.run(pip + [lib], capture_output=True, text=True).returncode:
                    say(f"{lib} did not install here")
    return missing_libs()


def _ctf_venv_ro() -> list[str]:
    """Read-only host directories needed for the CTF Python inside bwrap."""
    out: list[str] = []
    if not os.path.isdir(CTF_VENV):
        return out
    out.append(CTF_VENV)
    py = os.path.join(CTF_VENV, "bin", "python3")
    if os.path.exists(py):
        real = os.path.realpath(py)
        # Include base interpreter prefix (e.g. ~/.pyenv/versions/3.10.14) if outside /usr.
        prefix = os.path.dirname(os.path.dirname(real))
        if prefix and not prefix.startswith("/usr") and os.path.isdir(prefix):
            out.append(prefix)
    return out


def ctf_python() -> str:
    """The Python with the CTF libraries, or the ordinary one where that was never set up."""
    py = os.path.join(CTF_VENV, "bin", "python3")
    return py if os.access(py, os.X_OK) else "python3"


def ctf_venv_info() -> dict:
    py = os.path.join(CTF_VENV, "bin", "python3")
    return {
        "ready": os.path.isfile(py) and os.access(py, os.X_OK),
        "python": py if os.path.isfile(py) else "",
        "mounts": _ctf_venv_ro(),
    }


NO_SANDBOX = ("not run: commands of a challenge need the bubblewrap sandbox (Linux: install the package bubblewrap). "
              "AGX_ALLOW_UNSANDBOXED_CODE=1 runs them unprotected.")


class Sandbox:
    """Per-challenge isolated executor. Network is OFF by default (rev/crypto/
    forensics/local pwn); turn it on only for live web / remote pwn. Full output
    is saved to disk; the caller gets truncated text + a path to the rest."""

    def __init__(self, workspace: str, *, allow_network: bool = False,
                 timeout: int = 60, mem_mb: int = 4096, cpu_secs: int = 45):
        self.workspace = os.path.abspath(workspace)
        os.makedirs(self.workspace, exist_ok=True)
        self.logs = os.path.join(self.workspace, ".logs")
        self.allow_network = allow_network
        self.timeout = timeout
        self.mem_mb = mem_mb
        self.cpu_secs = cpu_secs
        self._n = 0

    def available(self) -> dict:
        return sandbox_capabilities()

    def run(self, cmd: str, *, allow_network: Optional[bool] = None,
            timeout: Optional[int] = None, stdin_data: str = "") -> ExecResult:
        if run_sandboxed_command is None:
            raise RuntimeError("AGX sandbox not importable")
        if not shutil.which("bwrap") and os.environ.get("AGX_ALLOW_UNSANDBOXED_CODE") != "1":
            # without it the command would run as you, with your files and keys in reach
            return ExecResult(cmd=cmd, rc=126, stdout="", stderr=NO_SANDBOX, backend="none", sandboxed=False, timed_out=False, full_path="")
        net = self.allow_network if allow_network is None else allow_network
        to = self.timeout if timeout is None else timeout
        # Hard CPU-time cap inside the shell (wall-clock cap is `timeout` below);
        # memory is protected by the host swap the setup script adds.
        wrapped = f"ulimit -t {int(self.cpu_secs)} 2>/dev/null; ulimit -f 2097152 2>/dev/null; {cmd}"
        ro = _ctf_venv_ro()
        eenv = {"CTF_PY": ctf_python()}
        try:
            res = run_sandboxed_command(wrapped, work_dir=self.workspace, timeout=to,
                                        stdin_data=stdin_data, allow_network=net,
                                        prefer_bwrap=True, extra_ro=ro or None,
                                        extra_env=eenv)
        except TypeError:
            res = run_sandboxed_command(wrapped, work_dir=self.workspace, timeout=to,
                                        stdin_data=stdin_data, allow_network=net,
                                        prefer_bwrap=True)
        self._n += 1
        full = os.path.join(self.logs, f"cmd_{self._n:03d}.log")
        # the command could have put a link to one of your files where the log goes: confined never follows one
        confined.write_bytes(self.workspace, f".logs/cmd_{self._n:03d}.log", (
            f"$ {cmd}\n[net={net} rc={res.get('returncode')} backend={res.get('backend')}]\n--- stdout ---\n" + (res.get("stdout") or "")
            + "\n--- stderr ---\n" + (res.get("stderr") or "")).encode("utf-8", "replace"))
        return ExecResult(cmd=cmd, rc=res.get("returncode", -1),
                          stdout=res.get("stdout", ""), stderr=res.get("stderr", ""),
                          backend=res.get("backend", "?"), sandboxed=bool(res.get("sandboxed")),
                          timed_out=bool(res.get("timed_out")), full_path=full)


def _smart_slice(text: str, limit: int = 1000) -> str:
    """Keep head + tail of long outputs so errors/flags near the end aren't dropped."""
    t = (text or "").strip()
    if len(t) <= limit:
        return t
    half = max(120, (limit - 40) // 2)
    return t[:half] + f"\n... [{len(t) - 2 * half} chars truncated; inspect full log] ...\n" + t[-half:]


# ----------------------------------------------------------------- blackboard
@dataclass
class Attempt:
    cmd: str
    rc: int
    stdout_sha: str
    summary: str
    log_path: str = ""
    out_bytes: int = 0


@dataclass
class Blackboard:
    challenge_id: str
    category: str = "misc"
    flag_regex: str = DEFAULT_FLAG_RX
    phase: str = "INGEST"
    model: str = ""
    mode: str = "daybreak"
    name: str = ""
    triage: list[str] = field(default_factory=list)
    hypotheses: list[str] = field(default_factory=list)
    attempts: list[dict] = field(default_factory=list)
    dead_ends: list[str] = field(default_factory=list)     # sha of normalized cmd that failed
    dead_end_cmds: list[str] = field(default_factory=list) # actual failed cmd strings (capped)
    seen_cmds: list[str] = field(default_factory=list)     # sha of EVERY normalized cmd run (prevents rc=0 loops!)
    artifacts: list[dict] = field(default_factory=list)    # {name, sha256, size}
    evidence_shas: list[str] = field(default_factory=list) # shas of evidence blobs
    discoveries: list[str] = field(default_factory=list)   # notable artifacts/hints found
    poc_cmd: str = ""
    poc_verified: bool = False
    winner_branch: str = ""
    flag: str = ""
    how: str = ""                                          # the solver's own words on how it got there
    possible: list[str] = field(default_factory=list)      # submitted but not proven
    notes: list[str] = field(default_factory=list)         # facts the solver wrote down
    wrong: list[str] = field(default_factory=list)         # refused by the platform, says the user
    solved: bool = False
    paused: bool = False
    escalated: bool = False
    steps: int = 0

    def dead_end_key(self, cmd: str) -> str:
        norm = " ".join((cmd or "").split())
        return hashlib.sha256(norm.encode()).hexdigest()[:16]

    def is_dead_end(self, cmd: str) -> bool:
        return self.dead_end_key(cmd) in self.dead_ends

    def has_run(self, cmd: str) -> bool:
        return self.dead_end_key(cmd) in self.seen_cmds


# Common CTF flag-prefix words. When a brute-force decode sprays many
# flag-shaped strings into the output, the real flag almost always carries one
# of these prefixes, so the oracle ranks them first instead of certifying noise.
COMMON_PREFIXES = {"flag", "ctf", "picoctf", "pico", "htb", "key", "pctf", "cvwctf",
                   "nite", "uiuctf", "corctf", "dam", "csr", "cscg", "secret", "pwn"}


class Oracle:
    """Machine verifier. Holds the raw evidence (command output, file bytes,
    remote responses) and only certifies a flag that actually appears in it."""

    def __init__(self, flag_regex: str = DEFAULT_FLAG_RX):
        norm = normalize_flag_regex(flag_regex)
        self.rx = re.compile(norm)
        # Did the caller give a specific format (a real prefix), or the generic
        # default? If specific, we trust it; if generic, we prefer known prefixes.
        self.generic = (norm == DEFAULT_FLAG_RX)
        self._evidence: list[str] = []
        self._typed: list[str] = []          # flags a command spelled out before any output had them

    def note_typed(self, cmd: str) -> None:
        """`echo flag{x}` proves nothing: remember what the command itself contained."""
        for f in self.flags_in(cmd):
            if not any(f in b for b in self._evidence):
                self._typed.append(f)

    def add_evidence(self, *blobs: str) -> None:
        for b in blobs:
            if b:
                self._evidence.append(b)

    def flags_in(self, text: str) -> list[str]:
        return [m.group(1) if m.groups() else m.group(0) for m in self.rx.finditer(text or "")]

    @staticmethod
    def _prefix(flag: str) -> str:
        return flag.split("{", 1)[0].lower()

    def harvest(self) -> list[str]:
        """Flag-shaped strings seen in evidence. With the generic default format,
        candidates carrying a known CTF prefix are returned first, so a real
        `flag{...}` wins over the printable garbage a brute-force decode emits."""
        seen: list[str] = []
        for b in self._evidence:
            for f in self.flags_in(b):
                if f not in seen:
                    seen.append(f)
        if self.generic:
            seen.sort(key=lambda f: 0 if self._prefix(f) in COMMON_PREFIXES else 1)
        return seen

    def verify(self, candidate: str) -> bool:
        """SOLVED iff the candidate matches the flag format AND is present in
        real evidence. A guessed/hallucinated flag is rejected. With the generic
        default format the candidate must also carry a known CTF prefix, so a
        brute-force decode's printable garbage (e.g. ``zZD{..}``) is never
        mistaken for a flag - if the real flag was never produced, the run
        honestly reports NOT SOLVED instead of certifying noise. Supply a
        specific flag_regex (the challenge's real format) to accept any prefix."""
        if not candidate or not self.rx.fullmatch(candidate.strip()):
            return False
        cand = candidate.strip()
        if self.generic and self._prefix(cand) not in COMMON_PREFIXES:
            return False
        if cand in self._typed:
            return False
        return any(cand in b for b in self._evidence)


# ------------------------------------------------------------------- the engine
class CTFRun:
    def __init__(self, challenge_id: str, *, category: str = "auto",
                 description: str = "", target: str = "", flag_regex: str = DEFAULT_FLAG_RX,
                 files: Optional[list[str]] = None, max_steps: int = 24,
                 max_seconds: int = 1800, name: str = "", run_dir: Optional[str] = None):
        self.id = re.sub(r"[^A-Za-z0-9_.-]+", "_", challenge_id)[:64] or "chal"
        self.dir = run_dir if run_dir else os.path.join(RUNS_ROOT, self.id)
        self.workspace = os.path.join(self.dir, "work")
        os.makedirs(self.workspace, exist_ok=True)
        self.description = description
        self.target = target
        norm_rx = normalize_flag_regex(flag_regex)
        cat = category if category and category != "auto" else self._auto_category(target, description)
        self.bb = Blackboard(challenge_id=self.id, category=cat, flag_regex=norm_rx,
                             name=name or challenge_id)
        self.oracle = Oracle(norm_rx)
        net = cat in ("web", "osint", "web/ad") or bool(target and not os.path.exists(str(target)))
        self.sbx = Sandbox(self.workspace, allow_network=net)
        self.max_steps = max_steps
        self.max_seconds = max_seconds
        self.started = time.time()
        self._files = files or []
        self._stop_ev = threading.Event()
        self._pause_ev = threading.Event()
        self._escalate_ev = threading.Event()
        self._ingested = False

    # -- live runtime controls (thread-safe for Dashboard buttons) --
    def pause(self) -> None:
        self._pause_ev.set()
        self.bb.paused = True
        self.bb.phase = "PAUSED"
        self._save_state()

    def resume(self) -> None:
        self._pause_ev.clear()
        self.bb.paused = False
        if not self.bb.solved:
            self.bb.phase = "PLAN"
        self._save_state()

    def stop(self) -> None:
        self._stop_ev.set()
        self._pause_ev.clear()
        self.bb.paused = False

    def request_escalate(self) -> None:
        self._escalate_ev.set()

    def _wait_if_paused(self) -> bool:
        """Block while paused; return True if stopped."""
        while self._pause_ev.is_set() and not self._stop_ev.is_set():
            time.sleep(0.25)
        return self._stop_ev.is_set()

    # -- helpers --
    @staticmethod
    def _auto_category(target: str, description: str) -> str:
        blob = f"{target} {description}".lower()
        # a pasted challenge often says it: "Category: Web", or the word on a line of its own
        names = {"web": "web", "web exploitation": "web", "pwn": "pwn", "pwnable": "pwn", "binary exploitation": "pwn", "binary": "pwn",
                 "rev": "rev", "reverse": "rev", "reversing": "rev", "reverse engineering": "rev", "crypto": "crypto",
                 "cryptography": "crypto", "forensics": "forensics", "forensic": "forensics", "digital forensics": "forensics",
                 "stego": "forensics", "steganography": "forensics", "osint": "osint", "misc": "misc", "miscellaneous": "misc"}
        said = re.search(r"\bcategory\b\W{0,4}([a-z]+(?: [a-z]+)?)", blob)
        words = ([said.group(1), said.group(1).split()[0]] if said else []) + [ln.strip(" \t#*-[]()") for ln in description.lower().splitlines()[:8]]
        for w in words:
            if w in names:
                return names[w]
        try:
            klass = ctf.classify(target) if target else None
            if isinstance(klass, dict) and klass.get("category"):
                return klass["category"]
            if isinstance(klass, str) and klass:
                return klass
        except Exception:
            pass
        for cat, kw in (("web", ("http", "url", "xss", "sqli", "jwt", "cookie")),
                        ("pwn", ("nc ", "overflow", "ret2", "libc", "pwn", "binary exploit")),
                        ("rev", ("reverse", "disassemble", "ghidra", "decompile", ".exe", "elf")),
                        ("crypto", ("rsa", "aes", "xor", "cipher", "encrypt", "base64")),
                        ("forensics", ("pcap", "memory dump", "volatility", "carve", "steg"))):
            if any(k in blob for k in kw):
                return cat
        return "misc"

    def _save_state(self) -> None:
        os.makedirs(self.dir, exist_ok=True)
        with open(os.path.join(self.dir, "state.json"), "w", encoding="utf-8") as fh:
            json.dump(asdict(self.bb), fh, indent=2)

    @staticmethod
    def _parse_objdump_sections(text: str) -> list[tuple[str, bytes]]:
        """Parse `objdump -s` output into (section_name, raw_bytes) pairs."""
        out: list[tuple[str, bytes]] = []
        sec = ""
        buf = bytearray()
        for line in (text or "").splitlines():
            m = re.match(r"Contents of section ([^:]+):", line)
            if m:
                if sec and buf:
                    out.append((sec, bytes(buf)))
                sec, buf = m.group(1).strip(), bytearray()
                continue
            if sec:
                hm = re.match(r"^\s*[0-9a-fA-F]+\s+((?:[0-9a-fA-F]{2,8})(?: [0-9a-fA-F]{2,8}){0,3}) {2,}", line)
                if hm:
                    hex_part = "".join(hm.group(1).split())
                    try:
                        buf.extend(bytes.fromhex(hex_part))
                    except ValueError:
                        pass
        if sec and buf:
            out.append((sec, bytes(buf)))
        return out

    @staticmethod
    def _find_elf_main_addr(disasm_text: str) -> str:
        """Locate main()'s hex address passed in rdi/edi to __libc_start_main."""
        lines = (disasm_text or "").splitlines()
        window: list[str] = []
        for idx, line in enumerate(lines):
            if "__libc_start_main" in line:
                window = lines[max(0, idx - 12):idx]
                break
        if not window:
            in_text = False
            for idx, line in enumerate(lines):
                if "Disassembly of section .text:" in line:
                    in_text = True
                    continue
                if in_text and re.search(r"\bhlt\b", line):
                    window = lines[max(0, idx - 12):idx]
                    break
        if window:
            for line in reversed(window):
                m = re.search(r"\blea\s+rdi,\[rip\+0x[0-9a-fA-F]+\]\s*#\s*([0-9a-fA-F]+)", line)
                if m:
                    return m.group(1)
                m2 = re.search(r"\bmov\s+edi,0x([0-9a-fA-F]+)", line)
                if m2:
                    return m2.group(1)
        # Forward fallback (never walk backwards into deregister_tm_clones).
        m3 = re.search(r"\blea\s+rdi,\[rip\+0x[0-9a-fA-F]+\]\s*#\s*([0-9a-fA-F]+)", disasm_text or "")
        return m3.group(1) if m3 else ""

    # -- phases --
    def ingest(self, deep: bool = True) -> dict:
        """Copy attached files into the workspace, hash them, and auto-triage. Without `deep` only what is quick and what the
        flag check needs: the solver has a first look of its own (ctfkit/look.py)."""
        import shlex
        self.bb.phase = "TRIAGE"
        triage: list[str] = []
        exif_bin = "/usr/bin/vendor_perl/exiftool" if os.path.exists("/usr/bin/vendor_perl/exiftool") else "exiftool"
        for src in self._files:
            if not os.path.exists(src):
                continue
            name = os.path.basename(src)
            qname = shlex.quote(name)
            dst = os.path.join(self.workspace, name)
            with open(src, "rb") as fh:
                data = fh.read()
            confined.write_bytes(self.workspace, name, data)       # an earlier try may have left a link under this name
            if os.access(src, os.X_OK):
                os.chmod(dst, 0o700, **({"follow_symlinks": False} if os.chmod in os.supports_follow_symlinks else {}))
            sha = hashlib.sha256(data).hexdigest()
            self.bb.artifacts.append({"name": name, "sha256": sha, "size": len(data)})
            # File bytes are evidence (a flag may sit in plaintext inside a file).
            self.oracle.add_evidence(data.decode("utf-8", "replace"))
            # Deterministic onion-peeler (b64/b32/hex/url/gzip/zlib/rot13/rev/xor)
            peels = auto_peel(data, oracle=self.oracle)
            for pf in peels:
                tag = f"{name} [{pf['chain']}]" + (f" => {pf['flag']}" if pf.get("flag") else f": {pf['preview'][:90]}")
                if tag not in self.bb.discoveries:
                    self.bb.discoveries.append(tag)
            self.bb.discoveries = self.bb.discoveries[:16]
            # Image trailer carving (PNG IEND / JPEG EOI appended data)
            trailer = _check_image_trailer(data)
            if trailer:
                tlabel, tbytes = trailer
                self.oracle.add_evidence(tbytes.decode("utf-8", "replace"))
                self.bb.discoveries.append(f"{name}: {tlabel}")
                for pf in auto_peel(tbytes, max_depth=3, oracle=self.oracle):
                    tag = f"{name}:trailer [{pf['chain']}]" + (f" => {pf['flag']}" if pf.get("flag") else f": {pf['preview'][:90]}")
                    if tag not in self.bb.discoveries:
                        self.bb.discoveries.append(tag)
                self.bb.discoveries = self.bb.discoveries[:16]
            # Safe stdlib ZIP / SQLite inspection
            z_triage, z_disc = _zip_sqlite_triage(name, dst, data, self.oracle)
            triage.extend(z_triage)
            for d in z_disc:
                if d not in self.bb.discoveries:
                    self.bb.discoveries.append(d)
            self.bb.discoveries = self.bb.discoveries[:16]
            # Auto-triage probes (all sandboxed, network off, using binaries visible in bwrap).
            is_elf = data[:4] == b"\x7fELF"
            probes = [
                f"file {qname}",
                f"strings -n 6 {qname} | head -n 200",
                f"strings -el -n 6 {qname} 2>/dev/null | head -n 100 || true",
                f"readelf -h -lW -d {qname} 2>/dev/null | head -n 60 || true",
                f"{exif_bin} {qname} 2>/dev/null | head -n 40 || true",
                f"binwalk {qname} 2>/dev/null | head -n 40 || true",
            ]
            if is_elf:                                     # its data may hold the flag, encoded
                probes.append(f"objdump -s -j .rodata -j .data {qname} 2>/dev/null | head -n 200 || true")
            is_pcap = name.lower().endswith((".pcap", ".pcapng", ".cap"))
            if not deep:
                probes = probes[:3]
            if is_pcap and deep:
                probes.append(f"tshark -r {qname} -q -z io,phs 2>/dev/null | head -n 60 || true")
            for probe in probes:
                r = self.sbx.run(probe, timeout=30)
                self.oracle.add_evidence(r.stdout, r.stderr)
                body = (r.stdout or r.stderr).strip()
                if body:
                    cap = 900 if probe.startswith("objdump -s") else 600
                    triage.append(f"$ {probe}\n{_smart_slice(body, cap)}")
                if is_elf and probe.startswith("readelf ") and r.stdout:
                    prot = _elf_protections_summary(r.stdout, data)
                    if prot and prot not in self.bb.discoveries:
                        self.bb.discoveries.append(f"{name} {prot}")
                        self.bb.discoveries = self.bb.discoveries[:16]
                # FLOSS/xorsearch-style static peel on ELF .rodata / .data non-zero runs.
                if is_elf and probe.startswith("objdump -s") and r.stdout:
                    for sec, blob in self._parse_objdump_sections(r.stdout):
                        for chunk in [c for c in re.split(rb"\x00+", blob) if 10 <= len(c) <= 4096][:16]:
                            for pf in auto_peel(chunk, max_depth=3, oracle=self.oracle):
                                tag = f"{name}:{sec} [{pf['chain']}]" + (f" => {pf['flag']}" if pf.get("flag") else f": {pf['preview'][:90]}")
                                if tag not in self.bb.discoveries:
                                    self.bb.discoveries.append(tag)
                    self.bb.discoveries = self.bb.discoveries[:16]
            if is_pcap and deep:
                for sid in range(4):
                    sr = self.sbx.run(f"tshark -r {qname} -q -z follow,tcp,ascii,{sid} 2>/dev/null | head -n 120 || true", timeout=20)
                    sb = (sr.stdout or "").strip()
                    if not sb or ("Node 0:" not in sb and "Node 1:" not in sb):
                        break
                    self.oracle.add_evidence(sb)
                    triage.append(f"$ tshark tcp-stream {sid}\n{_smart_slice(sb, 600)}")
                    for clue in extract_web_clues(sb, oracle=self.oracle):
                        if clue not in self.bb.discoveries:
                            self.bb.discoveries.append(clue)
                    for pf in auto_peel(sb.encode("utf-8", "replace"), max_depth=3, oracle=self.oracle):
                        tag = f"{name}:tcp{sid} [{pf['chain']}]" + (f" => {pf['flag']}" if pf.get("flag") else f": {pf['preview'][:90]}")
                        if tag not in self.bb.discoveries:
                            self.bb.discoveries.append(tag)
                    self.bb.discoveries = self.bb.discoveries[:16]
            if is_elf and deep:                            # decompiled main: models misread raw assembly
                dp = (f"r2 -q -e scr.color=0 -e bin.relocs.apply=true -A -c 'pdg @ main' {qname} 2>/dev/null "
                      f"| head -n 160 || true")
                dr = self.sbx.run(dp, timeout=60)
                if (dr.stdout or "").strip():
                    triage.insert(0, f"$ {dp}\n{_smart_slice(dr.stdout, 4500)}")
            if is_elf and deep:
                hd = self.sbx.run(f"objdump -d -M intel {qname} 2>/dev/null | head -n 120 || true", timeout=30)
                main_addr = self._find_elf_main_addr(hd.stdout or "")
                if main_addr:
                    try:
                        start_i = int(main_addr, 16)
                        mprobe = (f"objdump -d -M intel --no-show-raw-insn --start-address=0x{start_i:x} "
                                  f"--stop-address=0x{start_i + 0x1a0:x} {qname} 2>/dev/null || true")
                        mr = self.sbx.run(mprobe, timeout=30)
                        self.oracle.add_evidence(mr.stdout, mr.stderr)
                        mbody = (mr.stdout or "").strip()
                        if mbody:
                            triage.append(f"$ {mprobe}\n{_smart_slice(mbody, 1600)}")
                    except ValueError:
                        pass
        if self.sbx.allow_network and self.target and self.target.startswith(("http://", "https://")):
            import urllib.parse
            sp = urllib.parse.urlsplit(self.target.strip())
            if sp.scheme in ("http", "https") and sp.netloc:
                origin = f"{sp.scheme}://{sp.netloc}"
                web_probes = [
                    (f"curl -sS --connect-timeout 6 -m 15 -L -i {shlex.quote(self.target.strip())} 2>/dev/null | head -n 160 || true", 1400),
                    (f"curl -sS --connect-timeout 6 -m 15 {shlex.quote(origin + '/robots.txt')} 2>/dev/null | head -n 60 || true", 700),
                    (f"curl -sS --connect-timeout 6 -m 15 {shlex.quote(origin + '/sitemap.xml')} 2>/dev/null | head -n 60 || true", 700),
                ]
                js_routes: list[str] = []
                for wp, wcap in web_probes:
                    wr = self.sbx.run(wp, timeout=22)
                    self.oracle.add_evidence(wr.stdout, wr.stderr)
                    wbody = (wr.stdout or "").strip()
                    if wbody:
                        triage.append(f"$ {wp}\n{_smart_slice(wbody, wcap)}")
                        for clue in extract_web_clues(wbody, oracle=self.oracle):
                            if clue not in self.bb.discoveries:
                                self.bb.discoveries.append(clue)
                            if clue.startswith("route: "):
                                rt = clue[7:].strip()
                                if rt.startswith("/") and ".js" in rt.split("?", 1)[0].lower() and rt not in js_routes:
                                    js_routes.append(rt)
                        self.bb.discoveries = self.bb.discoveries[:16]
                # Auto-fetch up to 4 same-origin JS bundles (essential for modern web/XSS/CSP CTFs).
                for rt in js_routes[:4]:
                    jurl = origin + rt
                    jp = f"curl -sS --connect-timeout 6 -m 15 -L {shlex.quote(jurl)} 2>/dev/null | head -c 65536 || true"
                    jr = self.sbx.run(jp, timeout=22)
                    self.oracle.add_evidence(jr.stdout, jr.stderr)
                    jbody = (jr.stdout or "").strip()
                    if jbody:
                        triage.append(f"$ GET {rt}\n{_smart_slice(jbody, 1100)}")
                        for clue in extract_web_clues(jbody, oracle=self.oracle):
                            if clue not in self.bb.discoveries:
                                self.bb.discoveries.append(clue)
                        self.bb.discoveries = self.bb.discoveries[:16]
        self.bb.triage = triage[:12]
        if self.description:                               # decoded layers count, its own text ("flag{...}") does not
            for pf in auto_peel(self.description.encode("utf-8", "replace"), oracle=self.oracle):
                if pf.get("flag") and pf["flag"] not in self.description:
                    self.bb.discoveries.append(f"description [{pf['chain']}] => {pf['flag']}")
        self._ingested = True
        self._save_state()
        return {"triage": self.bb.triage, "artifacts": self.bb.artifacts}

    def exec_step(self, cmd: str, *, allow_network: Optional[bool] = None) -> ExecResult:
        """Run one agent-chosen command in the sandbox; record it as evidence and
        on the blackboard; mark dead-ends so the loop never repeats a failure."""
        self.bb.phase = "EXEC"
        self.bb.steps += 1
        self.oracle.note_typed(cmd)
        r = self.sbx.run(cmd, allow_network=allow_network)
        self.oracle.add_evidence(r.stdout, r.stderr)
        clean_err = _strip_curl_meter(r.stderr or "")
        out = (r.stdout or "") + (("\n[stderr] " + clean_err) if clean_err else "")
        if self.bb.category in ("web", "web/ad", "osint") or any(
            k in (r.stdout or "") for k in ("Disallow:", "<!--", "Set-Cookie:", "eyJ")
        ):
            for clue in extract_web_clues(r.stdout or "", oracle=self.oracle):
                if clue not in self.bb.discoveries:
                    self.bb.discoveries.append(clue)
            self.bb.discoveries = self.bb.discoveries[:16]
        rel_log = os.path.relpath(r.full_path, self.workspace) if r.full_path else ""
        self.bb.attempts.append(asdict(Attempt(
            cmd=cmd, rc=r.rc,
            stdout_sha=hashlib.sha256((r.stdout or "").encode()).hexdigest()[:16],
            summary=_smart_slice(out, 1000),
            log_path=rel_log,
            out_bytes=len((r.stdout or "").encode("utf-8", "replace")))))
        key = self.bb.dead_end_key(cmd)
        already_seen = key in self.bb.seen_cmds
        if not already_seen:
            self.bb.seen_cmds.append(key)
        # Don't permanently kill slow remote URLs on their very first curl timeout (rc=28).
        if r.rc != 0 and not r.stdout.strip() and (r.rc != 28 or already_seen):
            if key not in self.bb.dead_ends:
                self.bb.dead_ends.append(key)
                self.bb.dead_end_cmds.append(cmd.strip()[:160])
                self.bb.dead_end_cmds = self.bb.dead_end_cmds[-16:]
        self._save_state()
        return r

    def is_stalled(self, window: int = 3) -> bool:
        """True if the last ``window`` attempts failed or produced identical output."""
        if len(self.bb.attempts) < window:
            return False
        tail = self.bb.attempts[-window:]
        all_fail = all(a["rc"] != 0 for a in tail)
        same_out = len({a["stdout_sha"] for a in tail}) == 1
        return all_fail or same_out

    def verify_poc(self, poc_cmd: str) -> Optional[str]:
        """Re-run a proposed PoC script/command cleanly in the sandbox; certifies
        a flag ONLY if exit code is 0 AND the flag is produced directly by that
        PoC run's own stdout/stderr (never stale output from failed attempts)."""
        if not poc_cmd or not poc_cmd.strip():
            return None
        r = self.exec_step(poc_cmd.strip())
        if r.rc != 0:
            return None
        poc_out = (r.stdout or "") + "\n" + (r.stderr or "")
        cands = self.oracle.flags_in(poc_out)
        if self.oracle.generic:
            cands.sort(key=lambda f: 0 if self.oracle._prefix(f) in COMMON_PREFIXES else 1)
        for cand in cands:
            if self.oracle.verify(cand):
                self.bb.poc_cmd = poc_cmd.strip()
                self.bb.poc_verified = True
                self._save_state()
                return cand
        return None

    def check_flag(self, candidate: str = "") -> Optional[str]:
        """Verify via the oracle. If a candidate is given, it must be in evidence;
        otherwise harvest any flag the evidence already contains."""
        self.bb.phase = "VERIFY"
        if candidate and self.oracle.verify(candidate):
            return candidate.strip()
        for f in self.oracle.harvest():
            if self.oracle.verify(f):
                return f
        return None

    def finish(self, flag: Optional[str]) -> dict:
        self.bb.flag = flag or ""
        self.bb.solved = bool(flag)
        self.bb.phase = "SOLVED" if flag else "STOPPED"
        self._save_state()
        self._writeup()
        return {"solved": self.bb.solved, "flag": self.bb.flag,
                "report": os.path.join(self.dir, "report.md"), "run_dir": self.dir,
                "winner": self.bb.winner_branch, "poc_verified": self.bb.poc_verified}

    def _writeup(self) -> None:
        lines = [f"# CTF run: {self.bb.name or self.id}", "",
                 f"- Run ID: `{self.id}` | Mode: **{self.bb.mode}**"
                 + (f" | Winner: **Branch {self.bb.winner_branch}**" if self.bb.winner_branch else ""),
                 f"- Category: **{self.bb.category}**",
                 f"- Model: `{self.bb.model or '(driver)'}`" + (" (escalated)" if self.bb.escalated else ""),
                 f"- Result: {'**SOLVED** `' + self.bb.flag + '`' if self.bb.solved else 'not solved'}",
                 *([f"- How: {self.bb.how}"] if self.bb.how else []),
                 *([f"- Possible flags, not proven: {', '.join('`' + f + '`' for f in self.bb.possible)}"] if self.bb.possible else []),
                 f"- Steps: {self.bb.steps} | Dead-ends: {len(self.bb.dead_ends)} | PoC verified: {self.bb.poc_verified}",
                 f"- Sandbox: `{self.sbx.available().get('backend')}` | Network: {'enabled' if self.sbx.allow_network else 'isolated (--unshare-net)'}", ""]
        if self.bb.artifacts:
            lines += ["## Artifacts", ""]
            lines += [f"- `{a['name']}` ({a['size']} B) sha256 `{a['sha256'][:16]}…`" for a in self.bb.artifacts]
            lines += [""]
        if self.bb.discoveries:
            lines += ["## Discoveries (Auto-Peel)", ""]
            lines += [f"- `{d}`" for d in self.bb.discoveries[:16]]
            lines += [""]
        if self.bb.hypotheses:
            lines += ["## Hypotheses Tried", ""]
            lines += [f"- {h}" for h in self.bb.hypotheses[-15:]]
            lines += [""]
        if self.bb.poc_cmd:
            py = os.path.exists(os.path.join(self.dir, "solve.py"))
            lines += ["## Verified PoC" if self.bb.poc_verified else "## Script that got it (not run again)", "",
                      f"```{'python' if py else 'bash'}\n{self.bb.poc_cmd}\n```", ""]
        lines += ["## Commands run (in sandbox)", ""]
        for a in self.bb.attempts:
            lp = f" ({a['log_path']})" if a.get("log_path") else ""
            lines += [f"```\n$ {a['cmd']}\n[rc={a['rc']}]{lp}\n{a['summary'][:500]}\n```"]
        lines += ["", "## Verification", ""]
        lines += ["Flag was extracted from recorded command/file evidence and re-checked by the "
                  "machine oracle (not guessed by the model)." if self.bb.solved
                  else "No flag could be certified from real evidence; see commands above for what was ruled out."]
        with open(os.path.join(self.dir, "report.md"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")

    def exec_mcp(self, server_id: str, tool_name: str, arguments: Optional[dict] = None) -> dict:
        """Call a live tool on an ACTIVE category-relevant MCP server via mcpclient.py.
        Blocks unconfigured, offline, or out-of-category servers so small models stay scoped."""
        self.bb.phase = "EXEC"
        self.bb.steps += 1
        args = dict(arguments or {})
        mcp_key = f"mcp:{server_id}.{tool_name}"
        mcp_sig = f"{mcp_key} {json.dumps(args, sort_keys=True)}"
        if server_id == "cve-mcp" and tool_name == "nvd_search" and not any(v for v in args.values()):
            err = "blocked empty cve-mcp.nvd_search {} (pass a keyword/product or investigate the target directly)"
            self.bb.attempts.append(asdict(Attempt(cmd=mcp_key, rc=1, stdout_sha="", summary=err)))
            dk = self.bb.dead_end_key(mcp_sig)
            if dk not in self.bb.dead_ends:
                self.bb.dead_ends.append(dk)
                self.bb.dead_end_cmds.append(mcp_key)
                self.bb.dead_end_cmds = self.bb.dead_end_cmds[-16:]
            self._save_state()
            return {"ok": False, "error": err}
        sk = self.bb.dead_end_key(mcp_sig)
        if sk not in self.bb.seen_cmds:
            self.bb.seen_cmds.append(sk)
        allowed = active_mcp_servers(self.bb.category)
        if server_id not in allowed:
            err = f"MCP server {server_id!r} not active for category {self.bb.category!r} (allowed: {allowed})"
            self.bb.attempts.append(asdict(Attempt(
                cmd=mcp_key, rc=1, stdout_sha="", summary=err)))
            dk = self.bb.dead_end_key(mcp_key)
            if dk not in self.bb.dead_ends:
                self.bb.dead_ends.append(dk)
                self.bb.dead_end_cmds.append(mcp_key)
                self.bb.dead_end_cmds = self.bb.dead_end_cmds[-16:]
            self._save_state()
            return {"ok": False, "error": err}
        try:
            import mcpclient
            srv = mcpclient.server(server_id)
            res = srv.call(tool_name, args)
            text = json.dumps(res, ensure_ascii=False) if not isinstance(res, str) else res
            self.oracle.add_evidence(text)
            self.bb.attempts.append(asdict(Attempt(
                cmd=f"{mcp_key} {json.dumps(args)[:120]}",
                rc=0,
                stdout_sha=hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:16],
                summary=_smart_slice(text, 1000),
                out_bytes=len(text.encode("utf-8", "replace")))))
            self._save_state()
            return {"ok": True, "result": res, "text": text}
        except Exception as e:
            err = f"{type(e).__name__}: {e}"
            self.bb.attempts.append(asdict(Attempt(
                cmd=mcp_key, rc=1, stdout_sha="", summary=err[:400])))
            dk = self.bb.dead_end_key(mcp_key)
            if dk not in self.bb.dead_ends:
                self.bb.dead_ends.append(dk)
                self.bb.dead_end_cmds.append(mcp_key)
                self.bb.dead_end_cmds = self.bb.dead_end_cmds[-16:]
            self._save_state()
            return {"ok": False, "error": err}

    def _obs(self) -> dict:
        return {
            "triage": self.bb.triage[:8],
            "attempts": self.bb.attempts[-5:],
            "dead_ends": len(self.bb.dead_ends),
            "dead_end_cmds": self.bb.dead_end_cmds[-8:],
            "stalled": self.is_stalled(),
            "playbook": PLAYBOOK.get(self.bb.category, PLAYBOOK["misc"]),
        }

    # -- the autonomous loop --
    def solve(self, act: Callable[["CTFRun", dict], dict], *, verbose=lambda *_: None) -> dict:
        """Drive the Daybreak loop with an ``act`` callback.

        ``act(run, observation) -> {"commands": [...], "mcp_calls": [...],
        "flag": "optional", "poc_cmd": "optional", "stop": bool, "hypothesis": "optional"}``.
        """
        self.bb.model = self.bb.model or (route(self.bb.category) or ["(cloud-driver)"])[0]
        verbose(f"[ctf] {self.id} category={self.bb.category} model={self.bb.model} mode={self.bb.mode}")
        if not self._ingested:
            self.ingest()
        obs = self._obs()
        # already-present flag? (plaintext in a file / description)
        f = self.check_flag()
        if f:
            return self.finish(f)
        dup_turns = 0
        empty_turns = 0
        while self.bb.steps < self.max_steps and (time.time() - self.started) < self.max_seconds:
            if self._wait_if_paused():
                verbose("[ctf] stopped by operator")
                break
            self.bb.phase = "PLAN"
            self._save_state()
            decision = act(self, obs) or {}
            if decision.get("hypothesis"):
                self.bb.hypotheses.append(decision["hypothesis"])
                self._save_state()
            if self._wait_if_paused():
                verbose("[ctf] stopped by operator")
                break
            ran_any = False
            skipped_dup = False
            for mc in (decision.get("mcp_calls") or [])[:3]:
                if self._stop_ev.is_set():
                    break
                if isinstance(mc, dict) and mc.get("server") and mc.get("tool"):
                    mk = f"mcp:{mc['server']}.{mc['tool']}"
                    margs = mc.get("args") if isinstance(mc.get("args"), dict) else {}
                    msig = f"{mk} {json.dumps(margs, sort_keys=True)}"
                    if self.bb.is_dead_end(mk) or self.bb.is_dead_end(msig):
                        skipped_dup = True
                        verbose(f"[ctf] skip dead-end mcp: {mk}")
                        continue
                    if self.bb.has_run(msig):
                        skipped_dup = True
                        verbose(f"[ctf] skip already-ran mcp: {mk}")
                        continue
                    mr = self.exec_mcp(str(mc["server"]), str(mc["tool"]), margs)
                    ran_any = True
                    verbose(f"[ctf] mcp {mc['server']}.{mc['tool']} ok={mr.get('ok')}")
            for cmd in decision.get("commands", []):
                if self._stop_ev.is_set():
                    break
                if self.bb.is_dead_end(cmd):
                    skipped_dup = True
                    verbose(f"[ctf] skip dead-end: {cmd}")
                    continue
                if self.bb.has_run(cmd):
                    skipped_dup = True
                    verbose(f"[ctf] skip already-ran: {cmd}")
                    continue
                r = self.exec_step(cmd, allow_network=decision.get("allow_network"))
                ran_any = True
                verbose(f"[ctf] step {self.bb.steps} rc={r.rc} {cmd[:60]}")
            poc_flag = self.verify_poc(decision.get("poc_cmd", "")) if not self._stop_ev.is_set() else None
            if poc_flag:
                return self.finish(poc_flag)
            f = self.check_flag(decision.get("flag", ""))
            if f:
                return self.finish(f)
            if decision.get("stop") or self._stop_ev.is_set():
                break
            if skipped_dup and not ran_any:
                dup_turns += 1
                empty_turns = 0
                if dup_turns >= 3:
                    verbose("[ctf] stopping: 3 consecutive duplicate turns")
                    break
            elif not ran_any and not decision.get("poc_cmd") and not decision.get("flag"):
                empty_turns += 1
                dup_turns = 0
                if empty_turns >= 3:
                    verbose("[ctf] stopping: 3 consecutive empty planner turns")
                    break
            else:
                dup_turns = 0
                empty_turns = 0
            obs = self._obs()
            if skipped_dup:
                obs["stalled"] = True
                obs["pivot_hint"] = (
                    "Duplicate command skipped — you ALREADY ran it. Do NOT repeat any command in "
                    "already_ran_cmds. Try a different angle (e.g., execute the binary safely, inspect "
                    ".rodata/.data, slice .logs/cmd_NNN.log, or write a Python decoder)."
                )
        return self.finish(self.check_flag())


# ------------------------------------------------------- model-driven planner
PLANNER_SYSTEM = (
    "You are the planner for an autonomous CTF solver working ONLY on authorized "
    "challenge targets. Commands execute inside an isolated bubblewrap sandbox "
    "(network is OFF unless web/osint). Available binaries: readelf, objdump, strings, "
    "file, binwalk, tshark, r2, gdb, gcc, python3, /usr/bin/vendor_perl/exiftool, and "
    "$CTF_PY (has pwntools, z3-solver, pycryptodome, sympy, gmpy2, scapy).\n"
    "Study the observation, then reply with ONE JSON object and nothing else:\n"
    '{"hypothesis": "<short>", "commands": ["<shell>", ...], '
    '"mcp_calls": [{"server": "<id>", "tool": "<name>", "args": {}}], '
    '"poc_cmd": "<optional clean PoC>", "flag": "<if seen verbatim, else empty>", "stop": false}\n'
    "Rules:\n"
    "- Emit 1-3 concrete shell commands per turn (and optional mcp_calls using exact tool names from active_mcp_tool_schemas).\n"
    "- When probing HTTP routes (esp. from discoveries), fetch the body with GET (`curl -sS --connect-timeout 6 -m 15 -L -i <url>`), not HEAD `-I`.\n"
    "- Never repeat `nuclei-mcp.basic_scan` on the same URL or call `cve-mcp.nvd_search` without a specific product/CVE keyword.\n"
    "- Print findings directly to stdout (full output is auto-saved to .logs/cmd_NNN.log); avoid silent `> file` redirections.\n"
    "- If output was truncated or scrolled out of recent_attempts, inspect earlier_cmds logs via `sed -n 'a,bp' .logs/cmd_NNN.log`.\n"
    "- NEVER invent or guess a flag — only put a flag if it appeared verbatim in tool output.\n"
    "- NEVER repeat any command listed in dead_end_cmds or already_ran_cmds.\n"
    "- If stalled is true, PIVOT to a completely different approach."
)


def _first_json(text: str) -> dict:
    """Pull the first {...} object out of a model reply, tolerant of chatter/fences."""
    import json as _json
    depth = 0; start = -1
    for i, ch in enumerate(text):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and start >= 0:
                try:
                    return _json.loads(text[start:i + 1])
                except Exception:
                    start = -1
    return {}


def _ollama_chat(model: str, messages: list[dict], timeout: int = 120, *,
                 json_mode: bool = True, no_think: bool = True) -> str:
    import json as _json, urllib.request
    payload: dict[str, Any] = {
        "model": model, "messages": messages, "stream": False,
        "keep_alive": "5m",
        "options": {"temperature": 0.2, "num_predict": 768},
    }
    if json_mode:
        payload["format"] = "json"
    if no_think:
        payload["think"] = False
    req = urllib.request.Request(
        "http://127.0.0.1:11434/api/chat",
        data=_json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            msg = (_json.load(r).get("message") or {})
            content = (msg.get("content") or "").strip()
            return content or (msg.get("thinking") or "").strip()
    except Exception:
        if no_think:
            return _ollama_chat(model, messages, timeout=timeout, json_mode=json_mode, no_think=False)
        if json_mode:
            return _ollama_chat(model, messages, timeout=timeout, json_mode=False, no_think=False)
        raise


def _planner_ctx(run: "CTFRun", obs: dict, *, strategy_hint: str = "",
                 include_mcp_schemas: bool = False) -> dict:
    recent = (obs.get("attempts") or [])[-5:]
    earlier_slice = run.bb.attempts[:-len(recent)] if recent and len(run.bb.attempts) > len(recent) else []
    ctx: dict[str, Any] = {
        "category": run.bb.category,
        "flag_format": run.bb.flag_regex,
        "description": run.description,
        "target": run.target,
        "files": [a["name"] for a in run.bb.artifacts],
        "discoveries": run.bb.discoveries[:10],
        "active_mcp_tools": active_mcp_servers(run.bb.category),
        "playbook": obs.get("playbook") or PLAYBOOK.get(run.bb.category, PLAYBOOK["misc"]),
        "triage_summary": (obs.get("triage") or run.bb.triage)[:8],
        "recent_attempts": recent,
        "already_ran_cmds": [a["cmd"][:120] for a in run.bb.attempts[-12:]],
        "dead_end_cmds": obs.get("dead_end_cmds") or run.bb.dead_end_cmds[-8:],
        "stalled": bool(obs.get("stalled")),
    }
    if earlier_slice:
        tail = earlier_slice[-14:]
        base = len(earlier_slice) - len(tail)
        ctx["earlier_cmds"] = [
            {"n": base + i + 1, "cmd": a["cmd"][:70], "rc": a["rc"], "log": a.get("log_path", "")}
            for i, a in enumerate(tail)
        ]
    if include_mcp_schemas:
        schemas = active_mcp_schemas(run.bb.category)
        if schemas:
            ctx["active_mcp_tool_schemas"] = schemas
    if obs.get("pivot_hint"):
        ctx["pivot_hint"] = obs["pivot_hint"]
    elif ctx["stalled"]:
        ctx["pivot_hint"] = "STALLED: your last attempts failed or repeated output. Pivot to a new angle!"
    if strategy_hint:
        ctx["strategy_branch"] = strategy_hint
    return ctx


def _serialize_ctx(ctx: dict[str, Any], limit: int = 8500) -> str:
    """Serialize planner context as compact, always-valid JSON under ``limit`` chars."""
    blob = json.dumps(ctx, separators=(",", ":"), ensure_ascii=False)
    if len(blob) <= limit:
        return blob
    trimmed = dict(ctx)
    if trimmed.get("earlier_cmds"):
        trimmed["earlier_cmds"] = trimmed["earlier_cmds"][-6:]
    blob = json.dumps(trimmed, separators=(",", ":"), ensure_ascii=False)
    if len(blob) <= limit:
        return blob
    if trimmed.get("triage_summary"):
        trimmed["triage_summary"] = [t[:700] for t in trimmed["triage_summary"][-6:]]
    blob = json.dumps(trimmed, separators=(",", ":"), ensure_ascii=False)
    if len(blob) <= limit:
        return blob
    if trimmed.get("recent_attempts"):
        trimmed["recent_attempts"] = [
            dict(a, summary=_smart_slice(str(a.get("summary") or ""), 450))
            for a in trimmed["recent_attempts"][-4:]
        ]
    return json.dumps(trimmed, separators=(",", ":"), ensure_ascii=False)


def _parse_decision(raw: str, label: str, verbose) -> dict:
    decision = _first_json(raw) or {}
    cmds = decision.get("commands") or []
    if isinstance(cmds, str):
        cmds = [cmds]
    cmds = [str(c).strip() for c in cmds if str(c).strip()]
    mcp_calls = decision.get("mcp_calls") or []
    if not isinstance(mcp_calls, list):
        mcp_calls = []
    verbose(f"[planner/{label}] {str(decision.get('hypothesis',''))[:70]} -> {len(cmds)} cmd(s), {len(mcp_calls)} mcp")
    return {
        "commands": cmds[:3],
        "mcp_calls": [m for m in mcp_calls if isinstance(m, dict)][:3],
        "poc_cmd": str(decision.get("poc_cmd") or "").strip(),
        "flag": str(decision.get("flag") or "").strip(),
        "hypothesis": str(decision.get("hypothesis") or "").strip(),
        "stop": bool(decision.get("stop")),
    }


def model_act(model: Optional[str] = None, *, cloud_call=None, strategy_hint: str = "",
              verbose=lambda *_: None):
    """Build an ``act`` callback backed by a routed Ollama model (with automatic
    fallback across installed models if one errors) or a user-enabled cloud driver."""
    def act(run: "CTFRun", obs: dict) -> dict:
        candidates = [model] if model else route(run.bb.category)
        if not candidates and not cloud_call:
            verbose("[planner] no local model installed and cloud fallback disabled")
            return {"stop": True}
        sysmsg = {"role": "system", "content": PLANNER_SYSTEM}
        ctx = _planner_ctx(run, obs, strategy_hint=strategy_hint, include_mcp_schemas=True)
        user = {"role": "user", "content": "OBSERVATION:\n" + _serialize_ctx(ctx)}
        if cloud_call:
            try:
                raw = cloud_call([sysmsg, user])
                return _parse_decision(raw, run.bb.model or "cloud", verbose)
            except Exception as e:
                verbose(f"[planner/cloud] error: {e}")
                return {"stop": True}
        last_err = None
        for m in candidates[:3]:
            if not m:
                continue
            try:
                raw = _ollama_chat(m, [sysmsg, user])
                run.bb.model = m
                return _parse_decision(raw, m, verbose)
            except Exception as e:
                last_err = e
                verbose(f"[planner/{m}] error: {e}; trying fallback")
        verbose(f"[planner] all local models failed: {last_err}")
        return {"stop": True}
    return act


# ------------------------------------------- aliasrobotics/cai worker adapter
_CAI_BRIDGE = r"""
import asyncio, json, os, sys
os.environ["OPENAI_AGENTS_DISABLE_TRACING"] = "1"
os.environ.setdefault("OLLAMA_API_BASE", "http://127.0.0.1:11434")
from openai import AsyncOpenAI
from cai.sdk.agents import Agent, Runner, OpenAIChatCompletionsModel

req = json.loads(sys.stdin.read())
async def main():
    client = AsyncOpenAI(base_url="http://127.0.0.1:11434/v1", api_key="ollama")
    mdl = req["model"]
    if not mdl.startswith(("ollama/", "ollama_chat/")):
        mdl = "ollama_chat/" + mdl
    model = OpenAIChatCompletionsModel(model=mdl, openai_client=client)
    agent = Agent(name="AGX_CAI_Worker", instructions=req["system"], model=model)
    res = await Runner.run(agent, req["user"])
    print(res.final_output or "")

asyncio.run(main())
"""


def cai_act(model: Optional[str] = None, *, strategy_hint: str = "", timeout: int = 120,
            verbose=lambda *_: None):
    """Build an ``act`` callback backed by genuine ``aliasrobotics/cai`` running
    against local Ollama (``~/tools/cai/.venv/bin/python``). Execution stays
    strictly inside AGX's isolated bwrap sandbox and zero-guess Oracle."""
    def act(run: "CTFRun", obs: dict) -> dict:
        if not cai_status().get("ready"):
            verbose("[cai] not ready; falling back to direct Ollama planner")
            return model_act(model=model, strategy_hint=strategy_hint, verbose=verbose)(run, obs)
        m = model or run.bb.model or (route(run.bb.category) or [""])[0]
        if not m:
            verbose("[cai] no local model installed")
            return {"stop": True}
        ctx = _planner_ctx(run, obs, strategy_hint=strategy_hint, include_mcp_schemas=True)
        payload = json.dumps({
            "model": m,
            "system": PLANNER_SYSTEM,
            "user": "OBSERVATION:\n" + _serialize_ctx(ctx),
        })
        env = dict(os.environ, OPENAI_AGENTS_DISABLE_TRACING="1",
                   OLLAMA_API_BASE="http://127.0.0.1:11434", OPENAI_API_KEY="ollama")
        try:
            import subprocess
            proc = subprocess.run([CAI_PY, "-c", _CAI_BRIDGE], input=payload,
                                  text=True, capture_output=True, timeout=timeout, env=env)
            if proc.returncode != 0:
                verbose(f"[cai/{m}] rc={proc.returncode}: {(proc.stderr or '').strip()[:180]}")
                return model_act(model=m, strategy_hint=strategy_hint, verbose=verbose)(run, obs)
            run.bb.model = f"cai:{m}"
            return _parse_decision(proc.stdout, f"cai:{m}", verbose)
        except Exception as e:
            verbose(f"[cai/{m}] error: {e}; falling back to direct Ollama")
            return model_act(model=m, strategy_hint=strategy_hint, verbose=verbose)(run, obs)
    return act


def race_solve(parent: "CTFRun", *, act_a: Optional[Callable] = None,
               act_b: Optional[Callable] = None, model: Optional[str] = None,
               cloud_call=None, verbose=lambda *_: None) -> dict:
    """Parallel 2-branch race mode: run Branch A (analytical/static) and Branch B
    (decoder/dynamic) concurrently in isolated sub-workspaces. The moment either
    branch's machine Oracle certifies a flag, the loser is stopped immediately
    and the winner's state + report.md are promoted to ``parent.dir``."""
    parent.bb.mode = "race"
    base_model = model or (route(parent.bb.category) or ["(cloud)"])[0]
    hint_a = "Branch A (Analytical): inspect headers, structure, disassembly, protocol fields, and exact logic first."
    hint_b = "Branch B (Exploratory): test layered encodings, brute-force transforms, carve trailing data, and quick scripts."
    make_a = act_a or model_act(model=None if cloud_call else base_model, cloud_call=cloud_call,
                                strategy_hint=hint_a, verbose=verbose)
    make_b = act_b or model_act(model=None if cloud_call else base_model, cloud_call=cloud_call,
                                strategy_hint=hint_b, verbose=verbose)

    branches: dict[str, CTFRun] = {}
    results: dict[str, dict] = {}
    win_lock = threading.Lock()
    winner: dict[str, str] = {"label": ""}

    for lbl in ("A", "B"):
        branch_dir = os.path.join(parent.dir, f"branch_{lbl.lower()}")
        sub = CTFRun(
            challenge_id=f"{parent.id}__{lbl}",
            category=parent.bb.category,
            description=parent.description,
            target=parent.target,
            flag_regex=parent.bb.flag_regex,
            files=parent._files,
            max_steps=max(2, parent.max_steps // 2),
            max_seconds=parent.max_seconds,
            name=f"{parent.bb.name or parent.id} [Branch {lbl}]",
            run_dir=branch_dir,
        )
        sub.sbx = Sandbox(sub.workspace, allow_network=parent.sbx.allow_network)
        sub.bb.mode = f"race-{lbl}"
        sub.bb.model = parent.bb.model or base_model
        branches[lbl] = sub

    # Forward parent pause/stop/escalate signals to both branches.
    stop_fwd = threading.Event()
    def _forward():
        while not stop_fwd.is_set():
            if parent._stop_ev.is_set():
                for b in branches.values():
                    b.stop()
                break
            if parent._pause_ev.is_set():
                for b in branches.values():
                    b._pause_ev.set()
            else:
                for b in branches.values():
                    b._pause_ev.clear()
            if parent._escalate_ev.is_set():
                for b in branches.values():
                    b.request_escalate()
                parent._escalate_ev.clear()
            time.sleep(0.15)
    fwd_t = threading.Thread(target=_forward, daemon=True)
    fwd_t.start()

    def _run_branch(lbl: str, fn: Callable):
        sub = branches[lbl]
        def _vb(msg):
            verbose(f"[race/{lbl}] {msg}")
        res = sub.solve(fn, verbose=_vb)
        with win_lock:
            results[lbl] = res
            if res.get("solved") and not winner["label"]:
                winner["label"] = lbl
                loser = "B" if lbl == "A" else "A"
                verbose(f"[race] Branch {lbl} VERIFIED flag -> stopping Branch {loser}")
                branches[loser].stop()

    verbose(f"[race] launching 2 parallel branches on {parent.id}")
    ta = threading.Thread(target=_run_branch, args=("A", make_a), daemon=True)
    tb = threading.Thread(target=_run_branch, args=("B", make_b), daemon=True)
    ta.start(); tb.start()
    ta.join(); tb.join()
    stop_fwd.set(); fwd_t.join(timeout=1)

    pick = winner["label"] or ("A" if results.get("A", {}).get("steps", 0) >= results.get("B", {}).get("steps", 0) else "B")
    sub = branches[pick]
    parent.bb = sub.bb
    parent.bb.challenge_id = parent.id
    parent.bb.mode = "race"
    parent.bb.winner_branch = winner["label"]
    parent.oracle = sub.oracle
    return parent.finish(sub.bb.flag if sub.bb.solved else None)


def build_cloud_failover(run: "CTFRun", verbose=lambda *_: None, *, max_cands: int = 6):
    """Build a multi-provider cloud failover callable from configured AGX keys
    (skips rate-limited/404 providers cleanly). Returns None if no keys exist."""
    try:
        import providers
        cand = ctf.driver_candidates("cloud") or ctf.driver_candidates("auto")
    except Exception:
        cand = []
    if not cand:
        return None
    pool = list(cand[:max_cands])
    def _cc(msgs):
        last_err = None
        for p, m in pool:
            try:
                out = providers.call(p, m, msgs, temperature=0.1, timeout=90)
                run.bb.model = f"{p}/{m}"
                return out
            except Exception as e:
                last_err = e
                verbose(f"[cloud] skip {p}/{m}: {str(e)[:100]}")
        raise last_err or RuntimeError("all cloud candidates failed")
    return _cc


def autosolve(run: "CTFRun", *, model: Optional[str] = None, escalate_after: int = 8,
              cloud_call=None, mode: str = "daybreak", verbose=lambda *_: None) -> dict:
    """Run the Daybreak loop using one of:
    - ``auto``: full hands-off ladder — Stage 0 deterministic triage/peel ->
      Stage 1 best local model -> Stage 2 unload & escalate to MoE or distinct
      2nd local model -> Stage 3 optional opt-in cloud failover (same blackboard)
    - ``daybreak``: routed local model planner (auto-escalates on stall/budget)
    - ``cai``: genuine ``aliasrobotics/cai`` worker driving local Ollama
    - ``race``: parallel 2-branch race mode (kills loser once flag verified)
    """
    m_mode = (mode or "daybreak").lower()
    run.bb.mode = m_mode
    if m_mode == "race":
        return race_solve(run, model=model, cloud_call=cloud_call, verbose=verbose)
    if m_mode == "auto" and cloud_call is None:            # the solver: strong models, real tools, no step limit
        import ctfagent
        return ctfagent.solve(run, model=model or "", verbose=verbose)
    if m_mode == "auto":
        # Honor opt-in env flag for unattended CLI runs without leaking by default.
        if cloud_call is None and os.environ.get("AGX_CTF_AUTO_CLOUD", "") == "1":
            cloud_call = build_cloud_failover(run, verbose=verbose)
        cands = ([model] if model else route(run.bb.category))
        esc = route(run.bb.category, escalate=True)
        ladder: list[str] = []
        for nm in (cands[:1] + esc[:1] + cands[1:3]):
            if nm and nm not in ladder:
                ladder.append(nm)
        if not ladder and not cloud_call:
            run.bb.model = "(none)"
            return run.solve(lambda *_: {"stop": True}, verbose=verbose)
        # Keep total step budget shared across stages; reserve headroom for escalation.
        total_steps = run.max_steps
        stage_budget = max(4, min(10, total_steps // 2)) if (len(ladder) > 1 or cloud_call) else total_steps
        res: dict = {"solved": False}
        for idx, lm in enumerate(ladder[:2]):
            if run._stop_ev.is_set() or (time.time() - run.started) >= run.max_seconds:
                break
            if idx > 0:
                verbose(f"[auto] Stage {idx + 1}: escalating {run.bb.model} -> {lm} (keep_alive=0 unload)")
                unload(run.bb.model.removeprefix("cai:"))
                run.bb.escalated = True
            run.bb.model = lm
            run.max_steps = min(total_steps, run.bb.steps + stage_budget) if idx == 0 else (
                min(total_steps, run.bb.steps + stage_budget) if cloud_call else total_steps
            )
            res = run.solve(model_act(model=lm, verbose=verbose), verbose=verbose)
            if res.get("solved"):
                run.max_steps = total_steps
                return res
        run.max_steps = total_steps
        if cloud_call and not run._stop_ev.is_set() and (time.time() - run.started) < run.max_seconds:
            verbose("[auto] Stage 3: handing persisted blackboard to opt-in cloud failover")
            if ladder:
                unload(run.bb.model.removeprefix("cai:"))
            run.bb.escalated = True
            run.bb.model = "(cloud-failover)"
            run.max_steps = max(total_steps, run.bb.steps + 12)
            res = run.solve(model_act(cloud_call=cloud_call, verbose=verbose), verbose=verbose)
        return res

    if not cloud_call:
        run.bb.model = model or (route(run.bb.category) or ["(none)"])[0]
    else:
        run.bb.model = run.bb.model or model or "(cloud)"
    if m_mode == "cai" and not cloud_call:
        base_act = cai_act(model=run.bb.model, verbose=verbose)
    else:
        base_act = model_act(model=run.bb.model, cloud_call=cloud_call, verbose=verbose)
    esc = route(run.bb.category, escalate=True)
    swapped = {"done": False}
    def act(r, obs):
        want_esc = r._escalate_ev.is_set() or (r.bb.steps >= escalate_after) or bool(obs.get("stalled"))
        if not swapped["done"] and want_esc and not cloud_call and esc and esc[0] != r.bb.model.removeprefix("cai:"):
            r._escalate_ev.clear()
            old_m = r.bb.model.removeprefix("cai:")
            verbose(f"[ctf] escalating {old_m} -> {esc[0]} (keep_alive=0 unload)")
            unload(old_m)
            r.bb.model = esc[0]
            r.bb.escalated = True
            swapped["done"] = True
            r._save_state()
            fn = cai_act(model=esc[0], verbose=verbose) if r.bb.mode == "cai" else model_act(model=esc[0], verbose=verbose)
            return fn(r, obs)
        if r._escalate_ev.is_set():
            r._escalate_ev.clear()
            verbose("[ctf] escalation requested (already on strongest available model)")
        return base_act(r, obs)
    return run.solve(act, verbose=verbose)


def _safe_run_dir(run_id: str) -> Optional[str]:
    """Resolve a run directory strictly under RUNS_ROOT (blocks path traversal)."""
    if not run_id or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", run_id):
        return None
    root = os.path.realpath(RUNS_ROOT)
    cand = os.path.realpath(os.path.join(root, run_id))
    if cand == root or os.path.commonpath([root, cand]) != root or not os.path.isdir(cand):      # "." is not a run, it is all of them
        return None
    return cand


def load_state(run_id: str) -> Optional[dict]:
    d = _safe_run_dir(run_id)
    if not d:
        return None
    p = os.path.join(d, "state.json")
    if not os.path.isfile(p):
        return None
    try:
        with open(p, encoding="utf-8") as fh:
            data = json.load(fh)
        data["report_ready"] = os.path.isfile(os.path.join(d, "report.md"))
        return data
    except Exception:
        return None


def read_report(run_id: str) -> Optional[str]:
    d = _safe_run_dir(run_id)
    if not d:
        return None
    p = os.path.join(d, "report.md")
    if not os.path.isfile(p):
        return None
    try:
        with open(p, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except Exception:
        return None


def list_runs(limit: int = 20) -> list[dict]:
    if not os.path.isdir(RUNS_ROOT):
        return []
    out: list[tuple[float, dict]] = []
    for name in os.listdir(RUNS_ROOT):
        d = _safe_run_dir(name)
        if not d:
            continue
        st = load_state(name)
        if not st:
            continue
        try:
            mt = os.path.getmtime(os.path.join(d, "state.json"))
        except OSError:
            mt = 0.0
        out.append((mt, {
            "id": st.get("challenge_id", name),
            "name": st.get("name") or name,
            "category": st.get("category", "misc"),
            "mode": st.get("mode", "daybreak"),
            "winner_branch": st.get("winner_branch", ""),
            "phase": st.get("phase", "?"),
            "model": st.get("model", ""),
            "solved": bool(st.get("solved")),
            "flag": st.get("flag", ""),
            "steps": st.get("steps", 0),
            "report_ready": bool(st.get("report_ready")),
            "possible": st.get("possible") or [],
            "can_continue": os.path.isfile(os.path.join(d, "challenge.json")),
            "at": time.strftime("%Y-%m-%d %H:%M", time.localtime(mt)) if mt else "",
        }))
    out.sort(key=lambda x: x[0], reverse=True)
    return [r for _, r in out[:limit]]


def capabilities() -> dict:
    """Honest snapshot for the UI / CLI: sandbox backend + how many routed models
    are actually installed per category + active MCPs + CAI & staged-tools status."""
    names = _installed_names()
    return {
        "sandbox": sandbox_capabilities(),
        "runs_root": RUNS_ROOT,
        "routes": {c: route(c, names=names)[:3] for c in ROUTE},
        "escalation": _match(ESCALATION, names),
        "mcp_subsets": MCP_SUBSET,
        "active_mcp": {c: active_mcp_servers(c) for c in MCP_SUBSET},
        "cai": cai_status(),
        "ctf_venv": ctf_venv_info(),
        "staged_tools": STAGED_TOOLS,
        "installed_count": len(names),
    }
