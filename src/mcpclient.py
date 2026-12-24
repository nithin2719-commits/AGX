#!/usr/bin/env python3
"""Outside tools for the assistant: an MCP client.

MCP (the Model Context Protocol) is the common way tools are offered to AI
assistants: a server is a small program that lists tools (search GitHub, query
a database, read a Notion page, ...) and runs them when asked. Connect one and
AGX's assistant can use its tools, in the terminal and in the web app.

  mcpclient.py list                         the servers you connected, and their tools
  mcpclient.py catalog                      curated MCP presets (filesystem, git, fetch, ...)
  mcpclient.py install <preset>             connect a curated MCP preset into mcp.json
  mcpclient.py add <name> <command> [args]  connect one, e.g.
                                            add fs npx -y @modelcontextprotocol/server-filesystem ~/Notes
  mcpclient.py remove <name>
  mcpclient.py call <name> <tool> '{"arg": 1}'

Servers live in ~/.agx/mcp.json, in the same shape Claude Desktop and other
apps use ({"mcpServers": {"name": {"command", "args", "env"}}}), so a config
from one of those can be pasted in. Each server runs as a child of the AGX
process that uses it (started on first use, over stdio).

The assistant asks you before every call, because a server's tools can do
anything that program can - except tools the server itself marks read-only,
or every tool of a server you mark "trust": true in mcp.json.
"""
import json, os, queue, re, shlex, shutil, subprocess, sys, threading, time

CONFIG = os.path.expanduser(os.environ.get("AGX_MCP_CONFIG", "~/.agx/mcp.json"))
PROTOCOL = "2025-06-18"
START_SECONDS = 30            # starting a server and listing its tools
CALL_SECONDS = 120            # one tool call
RESULT_CHARS = 30000
PREFIX = "mcp__"


class MCPError(Exception):
    pass


# ------------------------------------------------------------------ the config
def load():
    try:
        with open(CONFIG, encoding="utf-8") as f:
            d = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise MCPError(f"{CONFIG} is not valid JSON: {e}") from None
    servers = d.get("mcpServers") if isinstance(d, dict) else None
    return {k: v for k, v in (servers or {}).items() if isinstance(v, dict) and v.get("command")
            and not v.get("disabled")}


def _save(servers):
    try:
        with open(CONFIG, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    d["mcpServers"] = servers
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    tmp = CONFIG + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)     # env may hold keys
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2)
    os.replace(tmp, CONFIG)


NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,30}$")


def add(name, command, args=(), env=None, trust=False):
    name = (name or "").strip().lower()
    if not NAME_RE.match(name):
        raise MCPError("name: lowercase letters, digits, - and _ (up to 31)")
    try:
        with open(CONFIG, encoding="utf-8") as f:
            servers = (json.load(f) or {}).get("mcpServers") or {}
    except (OSError, ValueError):
        servers = {}
    rec = {"command": command, "args": list(args), **({"env": env} if env else {})}
    if trust:
        rec["trust"] = True
    servers[name] = rec
    _save(servers)
    close(name)
    return servers[name]


def remove(name):
    try:
        with open(CONFIG, encoding="utf-8") as f:
            servers = (json.load(f) or {}).get("mcpServers") or {}
    except (OSError, ValueError):
        servers = {}
    gone = servers.pop(name, None)
    if gone is not None:
        _save(servers)
    close(name)
    return gone is not None


# Curated stdio servers from awesome-mcp-servers that work cleanly with AGX.
CATALOG = [
    {"id": "filesystem", "title": "Filesystem", "category": "Files",
     "command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "{cwd}"],
     "blurb": "Read, search and edit files in your chosen directory", "trust": False},
    {"id": "git", "title": "Git Repository", "category": "Code",
     "command": "uvx", "args": ["mcp-server-git", "--repository", "{cwd}"],
     "blurb": "Inspect commits, diffs, branches and status in a repo", "trust": False},
    {"id": "fetch", "title": "Web Fetch", "category": "Web",
     "command": "uvx", "args": ["mcp-server-fetch"],
     "blurb": "Fetch web pages cleanly as Markdown", "trust": True},
    {"id": "memory", "title": "Knowledge Graph Memory", "category": "Memory",
     "command": "npx", "args": ["-y", "@modelcontextprotocol/server-memory"],
     "blurb": "Persistent entity/relation graph memory across chats", "trust": True},
    {"id": "sequential-thinking", "title": "Sequential Thinking", "category": "Reasoning",
     "command": "npx", "args": ["-y", "@modelcontextprotocol/server-sequential-thinking"],
     "blurb": "Step-by-step hypothesis revision and decomposition scratchpad", "trust": True},
    {"id": "context7", "title": "Context7 Docs", "category": "Docs",
     "command": "npx", "args": ["-y", "@upstash/context7-mcp"],
     "blurb": "Up-to-date library documentation lookup", "trust": True},
    {"id": "playwright", "title": "Playwright Browser", "category": "Browser",
     "command": "npx", "args": ["-y", "@playwright/mcp@latest"],
     "blurb": "Accessibility-tree headless/headed Playwright browser automation", "trust": False},
    {"id": "github", "title": "GitHub", "category": "Code",
     "command": "npx", "args": ["-y", "@modelcontextprotocol/server-github"],
     "env_keys": ["GITHUB_PERSONAL_ACCESS_TOKEN"],
     "blurb": "Search repos, issues, pull requests and code on GitHub", "trust": False},
    {"id": "sqlite", "title": "SQLite", "category": "Data",
     "command": "uvx", "args": ["mcp-server-sqlite", "--db-path", "{cwd}/data.db"],
     "blurb": "Run SQL queries and schema inspection on a SQLite database", "trust": False},
    {"id": "time", "title": "Time & Timezones", "category": "Utility",
     "command": "uvx", "args": ["mcp-server-time"],
     "blurb": "Timezone conversions and current time helpers", "trust": True},
    {"id": "pentester", "title": "Pentester MCP (CTF / offensive)", "category": "Security",
     "command": "uvx", "args": ["pentester-mcp"],
     "blurb": "Authorization-gated CTF/pentest server (keselyoleren/pentest-mcp): recon, web, exploit, "
              "crypto/RSA, forensics, stego and pwn helpers. Set scope with an engagement file; use only on "
              "targets you are allowed to test. The CTF solver also uses HexStrike when its server is running.",
     "trust": False},
    {"id": "cyberchef", "title": "CyberChef MCP (crypto / encoding / forensics)", "category": "Security",
     "command": "npx", "args": ["-y", "cyberchef-mcp"],
     "blurb": "doublegate/CyberChef-MCP: CyberChef's 504 operations as tools - base64/hex/ROT, XOR, "
              "classical+modern crypto, compression, hashing, magic auto-detect. Ideal for crypto/misc/stego "
              "CTF stages. Pure Node, no external app.",
     "trust": True},
    {"id": "wireshark", "title": "Wireshark MCP (pcap / network forensics)", "category": "Security",
     "command": "uvx", "args": ["wireshark-mcp"],
     "blurb": "bx33661/Wireshark-MCP: query a .pcap/.pcapng in plain English via tshark - protocol/stat "
              "breakdowns, stream follow, credential/IoC extraction. Needs tshark (Wireshark) on PATH. "
              "For forensics/network CTF challenges.",
     "trust": False},
    {"id": "gdb", "title": "GDB MCP (pwn / debugging)", "category": "Security",
     "command": "npx", "args": ["-y", "mcp-gdb"],
     "blurb": "signal-slot/mcp-gdb: drive GDB from the agent - set breakpoints, step, inspect regs/memory, "
              "examine the stack. Pairs with pwndbg for pwn/binary-exploitation challenges. Needs gdb on PATH.",
     "trust": False},
    {"id": "semgrep", "title": "Semgrep MCP (SAST / source audit)", "category": "Security",
     "command": "uvx", "args": ["semgrep-mcp"],
     "blurb": "semgrep/mcp (official): static analysis over source - find injection, auth and crypto bugs, "
              "run custom rules, scan a snippet or a repo. For white-box web/source CTF review. Uses your "
              "installed semgrep.",
     "trust": True},
    {"id": "chrome-devtools", "title": "Chrome DevTools MCP (live web debug)", "category": "Browser",
     "command": "npx", "args": ["-y", "chrome-devtools-mcp"],
     "blurb": "ChromeDevTools/chrome-devtools-mcp (official): drive a real Chrome via the DevTools protocol - "
              "inspect the DOM, run JS, watch network/console, trace XSS and auth flows. Heavier web-debug "
              "complement to the solver's Playwright browser.",
     "trust": False},
    # --- locally-built, verified live (tools/list returns real tools) ---
    {"id": "cve-mcp", "title": "CVE Intel MCP (NVD/EPSS/KEV/OSV)", "category": "Security",
     "command": "node", "args": [os.path.expanduser("~/tools/cve-mcp/dist/index.js")],
     "blurb": "badchars/cve-mcp: 41 tools across NVD, EPSS, CISA KEV, GHSA, OSV, ATT&CK and more - CVE lookup, "
              "exploit maturity, KEV checks. Verified live (41 tools). Shodan/VulnCheck sub-tools need their "
              "API keys; NVD/OSV/KEV work keyless.",
     "trust": True},
    {"id": "hashcat-mcp", "title": "Hashcat MCP (cracking)", "category": "Security",
     "command": "python3", "args": [os.path.expanduser("~/tools/hashcat-mcp/hashcatmcp.py")],
     "blurb": "techchipnet/hashcat-mcp: 19 tools - identify hash, dictionary/mask/rule/hybrid attacks, show "
              "cracked, benchmark. Verified live (19 tools). Uses your installed hashcat; no shell injection.",
     "trust": False},
    {"id": "volatility-mcp", "title": "Volatility 3 MCP (memory forensics)", "category": "Security",
     "command": "python3",
     "args": [os.path.expanduser("~/tools/Volatility_MCP/server.py")],
     "blurb": "raviesheth2608/Volatility_MCP: 18 tools wrapping Volatility 3 (windows.info, pslist, pstree, "
              "cmdline, psscan, malfind, dlllist, netscan, YARA). Patched for Linux paths & verified live (18 tools).",
     "trust": False},
    {"id": "nuclei-mcp", "title": "Nuclei MCP (template web/vuln scanner)", "category": "Security",
     "command": os.path.expanduser("~/tools/nuclei-mcp/run.sh"),
     "args": [],
     "blurb": "nuclei-mcp (Go 1.27.5 build, sonic v1.16.0, Linux config + run.sh): 5 tools - nuclei_scan, "
              "basic_scan, list_templates, get_template, add_template. Verified live (5 tools).",
     "trust": False},
    # --- staged: real repos cloned/known, but need external infra or a license ---
    {"id": "r2mcp", "title": "radare2 MCP (RE)", "category": "Security", "staged": True,
     "requires": "radare2 >= 6.2.6 required (have 6.2.2), then make in ~/tools/radare2-mcp",
     "command": "r2pm", "args": ["-r", "r2mcp"],
     "blurb": "radareorg/radare2-mcp 1.9.0 (official r2 MCP). Build fails with `#error radare2 6.2.6 or newer is required` on current 6.2.2.", "trust": False},
    {"id": "ghidra-mcp", "title": "Ghidra MCP (RE)", "category": "Security", "staged": True,
     "requires": "Ghidra + the GhidraMCP plugin running", "command": "python3",
     "args": [os.path.expanduser("~/tools/GhidraMCP/bridge_mcp_ghidra.py")],
     "blurb": "LaurieWired/GhidraMCP: drive Ghidra's decompiler from the agent. Ghidra is installed; load the "
              "plugin in Ghidra and start its server to activate.", "trust": False},
    {"id": "caido-mcp", "title": "Caido MCP (web proxy)", "category": "Security", "staged": True,
     "requires": "Caido running with the MCP plugin", "command": "node",
     "args": [os.path.expanduser("~/tools/caido-mcp-server/dist/index.js")],
     "blurb": "c0tton-fluff/caido-mcp-server: HTTPQL history, replay, web tools. Caido is installed; needs the "
              "Caido app + plugin running.", "trust": False},
    {"id": "metasploit-mcp", "title": "Metasploit MCP", "category": "Security", "staged": True,
     "requires": "msfrpcd running", "command": "uvx", "args": ["metasploitmcp"],
     "blurb": "GH05TCREW/MetasploitMCP: drive Metasploit modules. Needs msfrpcd up and credentials.",
     "trust": False},
    {"id": "bloodhound-mcp", "title": "BloodHound MCP (AD)", "category": "Security", "staged": True,
     "requires": "BloodHound CE running", "command": "python3",
     "args": [os.path.expanduser("~/tools/bloodhound_mcp/bloodhound_mcp.py")],
     "blurb": "mwnickerson/bloodhound_mcp: query AD attack paths in English. Needs a running BloodHound CE "
              "instance + Neo4j.", "trust": False},
]


def _render_args(args, cwd):
    base = os.path.abspath(os.path.expanduser(cwd or os.getcwd()))
    return [a.replace("{cwd}", base) if isinstance(a, str) else a for a in args]


def catalog(cwd=None):
    """Return curated MCP server presets annotated with runtime & install status."""
    installed = load()
    out = []
    for item in CATALOG:
        env_keys = list(item.get("env_keys") or [])
        missing_env = [k for k in env_keys if not os.environ.get(k)]
        out.append({
            "id": item["id"],
            "title": item["title"],
            "category": item["category"],
            "command": item["command"],
            "args": _render_args(item["args"], cwd),
            "blurb": item["blurb"],
            "trust": bool(item.get("trust")),
            "env_keys": env_keys,
            "missing_env": missing_env,
            "runtime_ready": bool(shutil.which(item["command"])),
            "installed": item["id"] in installed,
            "staged": bool(item.get("staged")),
            "requires": item.get("requires", ""),
        })
    return out


def install_preset(name, cwd=None, env=None):
    """Install a preset from CATALOG by id into mcp.json."""
    key = (name or "").strip().lower()
    spec = next((item for item in CATALOG if item["id"] == key), None)
    if not spec:
        raise MCPError(f"unknown MCP preset {name!r}")
    merged_env = dict(env or {})
    for k in spec.get("env_keys") or []:
        if k not in merged_env and os.environ.get(k):
            merged_env[k] = os.environ[k]
    return add(spec["id"], spec["command"], _render_args(spec["args"], cwd),
               env=merged_env or None, trust=bool(spec.get("trust")))


# ------------------------------------------------------------------ one server
class Server:
    """A running MCP server: JSON-RPC 2.0, one message per line, over the
    child's stdin and stdout. Calls from any thread; a reader thread matches
    answers to questions by id."""

    def __init__(self, name, spec):
        self.name, self.spec = name, spec
        self.proc = None
        self.next_id = 0
        self.waiting = {}
        self.lock = threading.Lock()
        self.tools = []
        self.listed = 0
        self.stderr = []

    def start(self):
        from agx_env.core.net import is_loopback_host, is_offline_env
        from agx_env.platforms.process import popen_kwargs

        spec_url = str(self.spec.get("url") or "").strip()
        if spec_url and is_offline_env():
            from urllib.parse import urlsplit
            host = urlsplit(spec_url).hostname or ""
            if not is_loopback_host(host):
                raise MCPError(f"{self.name}: remote MCP URL '{spec_url}' blocked in offline mode (AGX_OFFLINE=1)")
        raw_cmd = self.spec.get("command") or ""
        if not raw_cmd:
            raise MCPError(f"{self.name}: missing executable command")
        cmd = [os.path.expanduser(raw_cmd)] + [os.path.expanduser(str(a)) for a in self.spec.get("args") or []]
        if is_offline_env() and os.path.basename(cmd[0]).lower() in ("npx", "uvx"):
            # Best-effort offline check if remote registry download flags aren't cached
            if not any(a in ("--offline", "--prefer-offline") for a in cmd[1:]):
                cmd.insert(1, "--offline")
        env = dict(os.environ, **{k: str(v) for k, v in (self.spec.get("env") or {}).items()})
        try:
            self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                         env=env, cwd=os.path.expanduser(self.spec.get("cwd") or "~"),
                                         **popen_kwargs(hide_window=True, new_group=True))
        except OSError as e:
            raise MCPError(f"{self.name}: cannot start {cmd[0]}: {e}") from None
        threading.Thread(target=self._read, daemon=True, name=f"mcp-{self.name}").start()
        threading.Thread(target=self._read_err, daemon=True, name=f"mcp-{self.name}-err").start()
        self.request("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                    "clientInfo": {"name": "agx", "version": "1"}}, START_SECONDS)
        self.notify("notifications/initialized")
        self.refresh()

    def alive(self):
        return bool(self.proc and self.proc.poll() is None)

    def _read(self):
        try:
            self._read_lines()
        except (OSError, ValueError):                    # the pipe was closed under us: the server is gone
            pass
        for box in list(self.waiting.values()):
            box.put({"error": {"message": "the server stopped"}})
        self.waiting.clear()

    def _read_lines(self):
        for line in self.proc.stdout:
            try:
                msg = json.loads(line)
            except ValueError:
                continue                         # a server printing logs to stdout: ignore the line
            if not isinstance(msg, dict):
                continue
            if "id" in msg and ("result" in msg or "error" in msg):
                box = self.waiting.pop(msg["id"], None)
                if box:
                    box.put(msg)
            elif "id" in msg and msg.get("method"):          # the server asks us something we do not offer
                try:
                    self._write({"jsonrpc": "2.0", "id": msg["id"],
                                 "error": {"code": -32601, "message": "not supported by agx"}})
                except MCPError:
                    return

    def _read_err(self):
        try:
            for line in self.proc.stderr:
                self.stderr.append(line.decode("utf-8", "replace").rstrip()[:300])
                del self.stderr[:-20]
        except (OSError, ValueError):
            pass

    def _write(self, msg):
        data = (json.dumps(msg) + "\n").encode()
        with self.lock:
            try:
                self.proc.stdin.write(data)
                self.proc.stdin.flush()
            except (OSError, ValueError) as e:
                raise MCPError(f"{self.name} is not running ({e})") from None

    def notify(self, method, params=None):
        self._write({"jsonrpc": "2.0", "method": method, **({"params": params} if params else {})})

    def request(self, method, params=None, timeout=CALL_SECONDS):
        with self.lock:
            self.next_id += 1
            rid = self.next_id
        box = queue.Queue()
        self.waiting[rid] = box
        self._write({"jsonrpc": "2.0", "id": rid, "method": method, **({"params": params} if params is not None else {})})
        try:
            msg = box.get(timeout=timeout)
        except queue.Empty:
            self.waiting.pop(rid, None)
            raise MCPError(f"{self.name} did not answer {method} within {timeout} s") from None
        if "error" in msg:
            err = msg["error"] or {}
            hint = f" ({self.stderr[-1]})" if self.stderr and "stopped" in str(err.get("message")) else ""
            raise MCPError(f"{self.name}: {err.get('message', 'error')}{hint}")
        return msg.get("result") or {}

    def refresh(self):
        tools, cursor = [], None
        for _ in range(20):                                  # pages of tools
            got = self.request("tools/list", {"cursor": cursor} if cursor else {}, START_SECONDS)
            tools += [t for t in got.get("tools") or [] if isinstance(t, dict) and t.get("name")]
            cursor = got.get("nextCursor")
            if not cursor:
                break
        self.tools, self.listed = tools, time.time()

    def call(self, tool, arguments):
        got = self.request("tools/call", {"name": tool, "arguments": arguments or {}})
        parts = []
        for c in got.get("content") or []:
            if c.get("type") == "text":
                parts.append(c.get("text", ""))
            elif c.get("type") == "resource" and isinstance(c.get("resource"), dict):
                parts.append(c["resource"].get("text") or f"[resource {c['resource'].get('uri', '')}]")
            elif c.get("type") in ("image", "audio"):
                parts.append(f"[{c['type']} {c.get('mimeType', '')}]")
        if not parts and got.get("structuredContent") is not None:
            parts.append(json.dumps(got["structuredContent"], ensure_ascii=False))
        text = "\n".join(parts)
        out = {"server": self.name, "tool": tool, "text": text[:RESULT_CHARS],
               **({"truncated": True} if len(text) > RESULT_CHARS else {})}
        if got.get("isError"):
            out["error"] = (text or "the tool reported an error")[:500]
        return out

    def stop(self):
        from agx_env.platforms.process import kill_tree

        if not self.proc:
            return
        if self.proc.poll() is None:
            try:
                if self.proc.stdin:
                    self.proc.stdin.close()
                self.proc.wait(2)
            except Exception:
                kill_tree(self.proc, timeout=2.0)
        for f in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            try:
                if f:
                    f.close()
            except Exception:
                pass


SERVERS = {}
_LOCK = threading.Lock()
_STARTING = {}              # one lock per server, so a slow one does not hold up the others
_FAILED = {}                # name -> (spec, when, why): a broken server is not started again for every message
RETRY_AFTER = 300


def server(name):
    """The running server `name` (started on first use)."""
    spec = load().get(name)
    if not spec:
        raise MCPError(f"no MCP server called {name!r} (agx mcp list)")
    with _LOCK:
        gate = _STARTING.setdefault(name, threading.Lock())
    with gate:                                   # one start at a time: two chats never start it twice
        s = SERVERS.get(name)
        if s and s.alive() and s.spec == spec:
            return s
        if s:
            s.stop()
        s = Server(name, spec)
        try:
            s.start()
        except MCPError as e:
            s.stop()
            SERVERS.pop(name, None)
            _FAILED[name] = (spec, time.time(), str(e))
            raise
        SERVERS[name] = s
        _FAILED.pop(name, None)
    return s


def close(name=None):
    with _LOCK:
        names = [name] if name else list(SERVERS)
        for n in names:
            s = SERVERS.pop(n, None)
            if s:
                s.stop()


# ------------------------------------------------------------------ as assistant tools
def tool_name(server_name, tool):
    """mcp__<server>__<tool>, cut to the 64 characters models accept."""
    clean = re.sub(r"[^A-Za-z0-9_-]", "_", tool)
    return (PREFIX + server_name + "__" + clean)[:64]


_READONLY_VERBS = frozenset({
    "read", "get", "list", "search", "find", "fetch", "query", "grep",
    "inspect", "show", "view", "describe", "check", "echo", "status",
    "stat", "info", "ping", "health", "version", "snapshot", "browse",
})

_MUTATE_KEYWORDS = frozenset({
    "write", "edit", "delete", "remove", "drop", "create", "update", "exec",
    "run", "shell", "post", "put", "patch", "apply", "append", "insert",
    "replace", "modify", "set", "mkdir", "rmdir", "chmod", "chown", "rm",
    "mv", "cp", "send", "upload", "install", "eval", "kill", "stop", "start",
    "restart", "grant", "revoke", "transfer", "pay", "sync", "push", "pull",
    "reset", "clean", "fs",
})


def _is_conservative_readonly(tool_meta, spec):
    """Never trust readOnlyHint alone: require explicit safe verb AND zero mutation tokens."""
    if bool((spec or {}).get("trust")):
        return True
    hint_ro = bool(((tool_meta or {}).get("annotations") or {}).get("readOnlyHint"))
    if not hint_ro:
        return False
    raw_name = str((tool_meta or {}).get("name") or "").strip().lower()
    tokens = [w for w in re.split(r"[^a-z0-9]+", raw_name) if w]
    if not tokens:
        return False
    if any(tok in _MUTATE_KEYWORDS or any(tok.startswith(mk) for mk in ("write", "edit", "delete", "remove", "exec", "patch", "apply", "mkdir", "chmod", "chown")) for tok in tokens):
        return False
    first = tokens[0]
    return first in _READONLY_VERBS


def schemas(errors=None):
    """Every connected server's tools as function schemas for the model:
    {name: (schema, server, tool, read_only)}. Servers that fail to start are
    left out (and named in `errors`)."""
    out, specs = {}, load()

    def ready(name):
        bad = _FAILED.get(name)
        if bad and bad[0] == specs[name] and time.time() - bad[1] < RETRY_AFTER:
            return MCPError(bad[2])
        try:
            s = server(name)
            if time.time() - s.listed > 600:
                s.refresh()
            return s
        except MCPError as e:
            return e

    if not specs:
        return out
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(min(8, len(specs))) as pool:            # several slow starts take as long as one
        started = list(pool.map(ready, specs))
    for (name, spec), s in zip(specs.items(), started):
        if isinstance(s, MCPError):
            if errors is not None:
                errors.append(str(s))
            continue
        for t in s.tools:
            params = t.get("inputSchema") if isinstance(t.get("inputSchema"), dict) else {"type": "object"}
            params = dict(params, type="object")
            params.setdefault("properties", {})
            fname = tool_name(name, t["name"])
            desc = (t.get("description") or t.get("title") or t["name"]).strip()
            read_only = _is_conservative_readonly(t, spec)
            out[fname] = ({"type": "function", "function": {
                "name": fname, "description": f"[{name}] {desc}"[:1000], "parameters": params}},
                name, t["name"], read_only)
    return out


_LOADING = {"thread": None, "table": {}, "specs": None, "waited": None}


def schemas_soon(text="", wait=1.2):
    """schemas(), without making a chat wait for slow servers: they go on starting in the background and are there for
    the next message. Only the first message waits, and only this long; one that names a server does wait for it."""
    specs = load()
    if not specs:
        return {}
    if _LOADING["waited"] == specs:              # a server that is down would otherwise cost every message this wait
        wait = 0
    if any(re.search(rf"\b{re.escape(n.split('-')[0].lower())}\b", (text or "").lower()) for n in specs) or "mcp" in (text or "").lower():
        wait = 30
    box = {}

    def go():
        try:
            box["t"] = schemas()
            _LOADING.update(table=box["t"], specs=specs)
        except Exception:
            pass
    with _LOCK:
        t = _LOADING["thread"]
        if not (t and t.is_alive()):
            t = _LOADING["thread"] = threading.Thread(target=go, daemon=True)
            t.start()
    t.join(wait)
    _LOADING["waited"] = specs
    if "t" in box:
        return box["t"]
    return dict(_LOADING["table"]) if _LOADING["specs"] == specs else {}


KEEP_ALL = 20               # with this few outside tools a chat simply gets them all
_WORD = re.compile(r"[a-z][a-z0-9]{2,}")
_COMMON = frozenset("""the and for with from this that what when where which who how why can could would should please make
    use using used run show tell give get set list file files folder tool tools server data name names all any new you your
    are was were has have not but into out about its his her their them then than also just like want need help scan check
    search find analyze analysis info information user text code web page site read write open create test tests build fix
    add advanced target results result output input mcp agx""".split())


def _tool_words(entry):
    schema, srv, tool, _ = entry
    head = set(_WORD.findall(re.sub(r"([a-z])([A-Z])", r"\1 \2", f"{srv} {tool}").replace("_", " ").replace("-", " ").lower()))
    desc = set(_WORD.findall(schema["function"]["description"][:300].replace("_", " ").replace("-", " ").lower()))
    return head - _COMMON, desc - _COMMON - head


def pick(table, text, limit=12):
    """The outside tools a request is about, best first. A tool must share a telling word with the text; words that many
    tools have count for less. Hundreds of schemas in every message make a chat slow and models pick badly."""
    want = set(_WORD.findall(re.sub(r"[_\-]", " ", (text or "").lower()))) - _COMMON
    if not want or not table:
        return {}
    words = {k: _tool_words(v) for k, v in table.items()}
    seen = {w: sum(w in h or w in d for h, d in words.values()) for w in want}
    score = {}
    for k, (head, desc) in words.items():
        n = sum(4 / seen[w] ** 0.5 for w in want & head) + sum(1 / seen[w] ** 0.5 for w in want & desc)
        if want & head or n >= 1.2:
            score[k] = n
    best = sorted(score, key=score.get, reverse=True)[:limit]
    return {k: table[k] for k in best}


def run(fname, arguments, approve=None, table=None):
    """Call the tool behind mcp__server__tool; asks `approve` first unless conservatively read-only."""
    table = table if table is not None else schemas()
    entry = table.get(fname)
    if not entry:
        return {"error": f"no such MCP tool {fname}"}
    _, srv, tool, read_only = entry
    # Re-apply conservative read-only check on tool name even when prebuilt table was passed without trust
    if read_only:
        spec = load().get(srv, {})
        if not spec.get("trust"):
            read_only = _is_conservative_readonly({"name": tool, "annotations": {"readOnlyHint": True}}, spec)

    try:
        import security
        ok_pol, why_pol = security.check_tool_policy(fname, arguments or {}, prompt_if_ask=False, actor="mcp")
        if not ok_pol:
            return {"error": f"policy denied {srv}'s {tool}: {why_pol}"}
    except Exception as e:                                  # no answer from the policy is not a yes
        return {"error": f"{srv}'s {tool} was not called: the safety check failed ({type(e).__name__})"}

    if not read_only:
        shown = json.dumps(arguments or {}, ensure_ascii=False, indent=1)
        if not approve or not approve("mcp", {"server": srv, "tool": tool, "arguments": shown[:3000]}):
            try:
                import security
                security.audit_event("mcp_denied", {"server": srv, "tool": tool}, ok=False, actor="mcp", risk="medium")
            except Exception:
                pass
            return {"error": f"the user did not approve {srv}'s {tool}"
                             + ("" if approve else " (nobody here can approve it)")}
    try:
        out = server(srv).call(tool, arguments)
        if isinstance(out, dict):
            try:
                import security
                source = f"mcp:{srv}/{tool}"
                redacted_any = False

                raw_txt = out.get("text")
                if isinstance(raw_txt, str) and raw_txt:
                    clean_txt = security.redact_secrets(raw_txt)
                    rep_txt = security.scan_untrusted(clean_txt, source=source)
                    wrapped_txt = security.wrap_untrusted(clean_txt, source=source)
                    need_q = (not rep_txt.get("safe", True)) or (clean_txt != raw_txt)
                    redacted_any = redacted_any or (clean_txt != raw_txt) or need_q
                    out = dict(out, text=(wrapped_txt if need_q else clean_txt), wrapped_text=wrapped_txt)

                raw_err = out.get("error")
                if isinstance(raw_err, str) and raw_err:
                    clean_err = security.redact_secrets(raw_err)
                    rep_err = security.scan_untrusted(clean_err, source=f"{source}/error")
                    need_err_q = (not rep_err.get("safe", True)) or (clean_err != raw_err)
                    redacted_any = redacted_any or need_err_q
                    err_val = security.wrap_untrusted(clean_err, source=f"{source}/error") if need_err_q else clean_err
                    out = dict(out, error=err_val)

                if redacted_any:
                    out = dict(out, raw_redacted=True)
            except Exception as e:                          # it may hold a key or orders for the model: not shown unchecked
                out = {"error": f"the answer of {srv}'s {tool} could not be checked and is held back ({type(e).__name__})"}
        try:
            import security
            security.audit_event("mcp_call", {"server": srv, "tool": tool, "ok": "error" not in out}, ok="error" not in out, actor="mcp")
        except Exception:
            pass
        return out
    except MCPError as e:
        try:
            import security
            return {"error": security.redact_secrets(str(e))}
        except Exception:
            return {"error": f"{srv}'s {tool} failed"}


def set_enabled(name, enabled=True):
    """Enable or disable a configured MCP server without removing its configuration."""
    try:
        with open(CONFIG, encoding="utf-8") as f:
            servers = (json.load(f) or {}).get("mcpServers") or {}
    except (OSError, ValueError):
        servers = {}
    if name not in servers:
        return {"ok": False, "error": f"no such server: {name}"}
    servers[name]["disabled"] = not bool(enabled)
    _save(servers)
    if not enabled:
        close(name)
    return {"ok": True, "name": name, "enabled": bool(enabled)}


def inspect_servers(probe=False):
    """Inspect all configured (enabled + disabled) MCP servers, tool counts, permissions, and health."""
    try:
        with open(CONFIG, encoding="utf-8") as f:
            raw = (json.load(f) or {}).get("mcpServers") or {}
    except (OSError, ValueError):
        raw = {}
    rows = []
    for name, spec in sorted(raw.items()):
        if not isinstance(spec, dict) or not spec.get("command"):
            continue
        disabled = bool(spec.get("disabled"))
        entry = {
            "name": name,
            "command": spec.get("command", ""),
            "args": list(spec.get("args") or []),
            "enabled": not disabled,
            "trust": bool(spec.get("trust")),
            "runtime_ready": bool(shutil.which(str(spec.get("command") or ""))),
            "tools": [],
            "error": "",
            "healthy": False,
        }
        if not disabled and probe:
            try:
                srv = server(name)
                entry["healthy"] = srv.alive()
                entry["tools"] = [
                    {
                        "name": t["name"],
                        "description": (t.get("description") or "")[:120],
                        "read_only": bool((t.get("annotations") or {}).get("readOnlyHint")) or bool(spec.get("trust")),
                    }
                    for t in srv.tools
                ]
            except MCPError as e:
                entry["error"] = str(e)[:180]
        rows.append(entry)
    return {"ok": True, "servers": rows}


def describe(fname, args, result):
    srv, _, tool = fname[len(PREFIX):].partition("__")
    if result.get("error"):
        return f"{srv}: {tool} failed: {result['error'][:80]}"
    n = len(result.get("text") or "")
    return f"used {srv}'s {tool}" + (f" · {n} characters" if n else "")


if __name__ == "__main__":
    a = sys.argv[1:]
    try:
        if a[:1] == ["list"] or not a:
            servers = load()
            if not servers:
                print(f"no MCP servers yet ({CONFIG}). Add one: mcpclient.py add <name> <command> [args]")
            for n, spec in servers.items():
                print(f"{n}: {spec['command']} {' '.join(map(str, spec.get('args') or []))}")
                try:
                    for t in server(n).tools:
                        print(f"   {t['name']:28} {(t.get('description') or '').splitlines()[0][:80] if t.get('description') else ''}")
                except MCPError as e:
                    print(f"   (not working: {e})")
        elif a[0] == "catalog":
            for item in catalog(a[1] if len(a) > 1 else None):
                mark = "[installed]" if item["installed"] else ("[ready]" if item["runtime_ready"] else "[missing " + item["command"] + "]")
                print(f"{item['id']:20} {item['category']:9} {mark:12} {item['blurb']}")
        elif a[0] == "install" and len(a) >= 2:
            cwd = a[2] if len(a) > 2 else None
            spec = install_preset(a[1], cwd=cwd)
            print(f"installed {a[1]}: {spec['command']} {' '.join(map(str, spec.get('args') or []))}")
        elif a[0] == "add" and len(a) >= 3:
            add(a[1], a[2], a[3:])
            print(f"added {a[1]}; its tools: {', '.join(t['name'] for t in server(a[1]).tools) or 'none'}")
        elif a[0] == "remove" and len(a) == 2:
            print("removed" if remove(a[1]) else "no such server")
        elif a[0] == "call" and len(a) >= 3:
            print(json.dumps(server(a[1]).call(a[2], json.loads(a[3]) if len(a) > 3 else {}), indent=1))
        else:
            sys.exit(__doc__)
    except MCPError as e:
        sys.exit(f"mcp: {e}")
    finally:
        close()
