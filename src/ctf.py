#!/usr/bin/env python3
"""agx ctf - autonomous CTF solver (authorized targets only).

Pulls and uses cybersecurity models from Ollama (WhiteRabbitNeo and friends),
opens a challenge's instance in the real browser (Playwright/Chromium), and
solves it end to end: a local cyber model reads the challenge and writes the
attack plan, a tool-capable model drives the browser, the shell, the sandbox
and any connected security MCP tools (HexStrike) to carry it out, and the flag
is pulled from the result and saved with a short report.

Scope: AGX treats the target as a system you are allowed to test - your own CTF
instance, a lab, or a platform whose rules permit automated solving. It does not
attack anything else.

This module is pure logic (no terminal rendering); agx.py's cmd_ctf drives it
and streams the solve through the usual reply view.
"""
import json
import os
import re
import shutil
import subprocess
import time

import providers

from agx_env.core.paths import home as _agx_home

HOME = _agx_home()
STATE = os.path.join(providers.STATE, "cyber")   # follows AGX_STATE_DIR, like the rest of AGX

# Model names that mark a security / CTF fine-tune, or a steerable tool-caller
# that makes a good local driver (Hermes, abliterated/uncensored coders).
CYBER_RX = re.compile(
    r"whiterabbit|white-rabbit|notmythos|cyber|security|\bhack|pentest|redteam|"
    r"exploit|foundation-sec|lily-c|zuko|dolphin|kali|hermes|ornith|abliterate|uncensored|pentester",
    re.I,
)

# The /v1 tool path ignores num_ctx, so a local model drives through an alias
# built with a real window - the same trick agx-coder uses (see providers.ALIASES).
CYBER_ALIAS = "agx-cyber"
CYBER_CTX = 16384

# Pulled in order when the machine has no cyber model yet; the first that lands wins.
DEFAULT_PULLS = [
    "WhiteRabbitNeo/WhiteRabbitNeo-V3-7B",   # tool-capable, current
    "CyberCrew/notmythos-8b",                # tool-capable, small
    "jimscard/whiterabbit-neo",              # classic 13B, completion only
]

# A curated catalog of security / CTF / uncensored models that pull into Ollama,
# researched from the offensive-security model lists on GitHub and the Ollama
# library (sources on each row). GGUF repos pull with `ollama pull hf.co/<repo>`.
# size_mb is an approximate on-disk size of a usable quant; fit is judged live
# against the GPU budget. kind: cyber (security SFT), pentest, uncensored.
# Pulls are best-effort - a name that 404s is reported, not fatal.
CATALOG = [
    {"name": "WhiteRabbitNeo/WhiteRabbitNeo-V3-7B", "label": "WhiteRabbitNeo V3 7B",
     "size_mb": 15000, "kind": "cyber", "tools": True,
     "note": "offensive+defensive SFT, tool-capable", "source": "ollama.com/WhiteRabbitNeo"},
    {"name": "CyberCrew/notmythos-8b", "label": "NotMythos 8B", "size_mb": 2000,
     "kind": "cyber", "tools": True, "note": "small, tool-capable cyber model",
     "source": "ollama.com/CyberCrew/notmythos-8b"},
    {"name": "jimscard/whiterabbit-neo", "label": "WhiteRabbitNeo 13B (classic)",
     "size_mb": 9200, "kind": "cyber", "note": "the original offensive-security fine-tune",
     "source": "ollama.com/jimscard/whiterabbit-neo"},
    {"name": "monotykamary/whiterabbitneo-v1.5a", "label": "WhiteRabbitNeo v1.5a",
     "size_mb": 4100, "kind": "cyber", "note": "7B offensive-security fine-tune",
     "source": "ollama.com/monotykamary/whiterabbitneo-v1.5a"},
    {"name": "xploiter/pentester", "label": "Pentester", "size_mb": 1600,
     "kind": "pentest", "note": "tiny pentest/CTF helper, 2K context",
     "source": "ollama.com/xploiter/pentester"},
    {"name": "hf.co/RavichandranJ/Dolphin3-Cyber-8B-GGUF", "label": "Dolphin3-Cyber 8B",
     "size_mb": 5000, "kind": "uncensored", "note": "pentest/exploit on an abliterated Dolphin3 base",
     "source": "huggingface.co/RavichandranJ/Dolphin3-Cyber-8B-GGUF"},
    {"name": "hf.co/mradermacher/Cyber-Ornith-1.5-9B-OBLITERATED-i1-GGUF", "label": "Cyber-Ornith 9B",
     "size_mb": 6000, "kind": "uncensored", "note": "agentic cyber, function calling, abliterated",
     "source": "huggingface.co/mradermacher/Cyber-Ornith-1.5-9B-OBLITERATED-i1-GGUF"},
    {"name": "hf.co/empero-ai/Qwythos-9B-Claude-Mythos-5-1M-GGUF", "label": "Qwythos 9B",
     "size_mb": 6000, "kind": "cyber", "note": "9B reasoning fine-tune",
     "source": "huggingface.co/empero-ai/Qwythos-9B-Claude-Mythos-5-1M-GGUF"},
    {"name": "hf.co/IMPERUM/Imperum-CybersecurityLLM-v1.0-GGUF", "label": "Imperum CyberLLM",
     "size_mb": 20000, "kind": "cyber", "note": "SOC/DFIR/detection, 35B MoE (large)",
     "source": "huggingface.co/IMPERUM/Imperum-CybersecurityLLM-v1.0-GGUF"},
    {"name": "huihui_ai/qwen2.5-coder-abliterate:7b", "label": "Qwen2.5-Coder abliterated 7B",
     "size_mb": 4700, "kind": "uncensored", "tools": True,
     "note": "uncensored coder, good for scripting exploits",
     "source": "ollama.com/huihui_ai/qwen2.5-coder-abliterate"},
    {"name": "huihui_ai/dolphin3-abliterated", "label": "Dolphin3 abliterated 8B",
     "size_mb": 4900, "kind": "uncensored", "note": "uncensored general model",
     "source": "ollama.com/huihui_ai/dolphin3-abliterated"},
    {"name": "hermes3:8b", "label": "Hermes 3 8B", "size_mb": 4900, "kind": "agent", "tools": True,
     "note": "NousResearch Hermes 3 - steerable, excellent tool-calling; strong local driver",
     "source": "ollama.com/library/hermes3"},
    {"name": "hermes3:3b", "label": "Hermes 3 3B", "size_mb": 2000, "kind": "agent", "tools": True,
     "note": "tiny Hermes 3, fits small GPUs, still a capable tool-caller",
     "source": "ollama.com/library/hermes3"},

    # --- eriktonon uncensored family (Ollama hub, tags verified 2026-12-21) ---
    {"name": "eriktonon/qwen3.8-uncensored:9b", "label": "Qwen3.8 uncensored 9B", "size_mb": 6400,
     "kind": "uncensored", "tools": True,
     "note": "flagship uncensored all-rounder, 256K ctx, fits GPU; strong local driver+brain",
     "source": "ollama.com/eriktonon/qwen3.8-uncensored"},
    {"name": "eriktonon/deepseek-v4.1-flash-1017:9b", "label": "DeepSeek V4.1-flash 9B", "size_mb": 5600,
     "kind": "uncensored", "note": "fast uncensored reasoning, fits GPU",
     "source": "ollama.com/eriktonon/deepseek-v4.1-flash-1017"},
    {"name": "eriktonon/gemma4-uncensored:12b", "label": "Gemma 4 uncensored 12B", "size_mb": 7600,
     "kind": "uncensored", "note": "offsec/RE, borderline-fits GPU (slight spill)",
     "source": "ollama.com/eriktonon/gemma4-uncensored"},
    {"name": "eriktonon/gemma4-uncensored:26b-a4b", "label": "Gemma 4 uncensored 26B-A4B", "size_mb": 14600,
     "kind": "uncensored", "note": "sparse MoE, spills to RAM",
     "source": "ollama.com/eriktonon/gemma4-uncensored"},
    {"name": "eriktonon/gpt-oss-uncensored:20b", "label": "GPT-OSS uncensored 20B", "size_mb": 11800,
     "kind": "uncensored", "tools": True, "note": "all-around cyber MoE, spills to RAM but tool-capable",
     "source": "ollama.com/eriktonon/gpt-oss-uncensored"},
    {"name": "eriktonon/devstral2-uncensored:24b", "label": "Devstral2 uncensored 24B", "size_mb": 14300,
     "kind": "uncensored", "tools": True,
     "note": "pwn/rev/ELF64/Rust flagship, 100% prec; spills to RAM (strong brain)",
     "source": "ollama.com/eriktonon/devstral2-uncensored"},
    {"name": "eriktonon/qwen3-coder-uncensored:30b-a3b", "label": "Qwen3-Coder uncensored 30B-A3B", "size_mb": 18600,
     "kind": "uncensored", "tools": True,
     "note": "#1 RouterBench coder, exploit dev; A3B MoE spills to RAM",
     "source": "ollama.com/eriktonon/qwen3-coder-uncensored"},
    {"name": "eriktonon/qwen4-uncensored:35b-a3b", "label": "Qwen4 uncensored 35B-A3B", "size_mb": 36900,
     "kind": "uncensored", "tools": True, "note": "largest; heavy CPU spill, run only if patient",
     "source": "ollama.com/eriktonon/qwen4-uncensored"},

    # --- huihui_ai abliterated family (Ollama hub, tags verified 2026-12-21) ---
    {"name": "huihui_ai/baronllm-abliterated:latest", "label": "BaronLLM abliterated", "size_mb": 4900,
     "kind": "pentest", "note": "offensive-security LLM, fits GPU",
     "source": "ollama.com/huihui_ai/baronllm-abliterated"},
    {"name": "huihui_ai/foundation-sec-abliterated:latest", "label": "Foundation-Sec abliterated", "size_mb": 4900,
     "kind": "cyber", "note": "Cisco Foundation-Sec, CVE/CWE/security reasoning, fits GPU",
     "source": "ollama.com/huihui_ai/foundation-sec-abliterated"},
    {"name": "huihui_ai/qwen3-abliterated:8b", "label": "Qwen3 abliterated 8B", "size_mb": 5000,
     "kind": "uncensored", "tools": True, "note": "uncensored tool-caller, fits GPU",
     "source": "ollama.com/huihui_ai/qwen3-abliterated"},
    {"name": "huihui_ai/qwen3.5-abliterated:9b", "label": "Qwen3.5 abliterated 9B", "size_mb": 6600,
     "kind": "uncensored", "tools": True, "note": "newer uncensored tool-caller, fits GPU",
     "source": "ollama.com/huihui_ai/qwen3.5-abliterated"},
    {"name": "huihui_ai/deepseek-r1-abliterated:14b", "label": "DeepSeek-R1 abliterated 14B", "size_mb": 9000,
     "kind": "uncensored", "note": "uncensored reasoning for crypto/math/logic; slight spill",
     "source": "ollama.com/huihui_ai/deepseek-r1-abliterated"},
    {"name": "huihui_ai/qwen2.5-coder-abliterate:14b", "label": "Qwen2.5-Coder abliterated 14B", "size_mb": 9000,
     "kind": "uncensored", "tools": True, "note": "bigger uncensored coder for exploit scripting; slight spill",
     "source": "ollama.com/huihui_ai/qwen2.5-coder-abliterate"},
    {"name": "huihui_ai/qwen3-coder-abliterated:30b", "label": "Qwen3-Coder abliterated 30B", "size_mb": 18600,
     "kind": "uncensored", "tools": True, "note": "large uncensored coder, A3B MoE spills to RAM",
     "source": "ollama.com/huihui_ai/qwen3-coder-abliterated"},

    # --- other verified security models ---
    {"name": "library/dolphin3:8b", "label": "Dolphin 3 8B", "size_mb": 4900,
     "kind": "uncensored", "tools": True, "note": "uncensored general tool-caller, fits GPU",
     "source": "ollama.com/library/dolphin3"},
    {"name": "mtayyar/trendmicro-ailab-Llama-Primus-Reasoning:latest", "label": "Llama-Primus Reasoning",
     "size_mb": 16100, "kind": "cyber", "note": "TrendMicro AI-Lab security reasoning (FP16, spills)",
     "source": "ollama.com/mtayyar/trendmicro-ailab-Llama-Primus-Reasoning"},
    {"name": "DeepHat/DeepHat-V1-7B:latest", "label": "DeepHat V1 7B", "size_mb": 15200,
     "kind": "cyber", "tools": True, "note": "WhiteRabbitNeo successor (FP16 on hub; large)",
     "source": "ollama.com/DeepHat/DeepHat-V1-7B"},
]

# prefix{...} across the common platforms (flag{}, CTF{}, HTB{}, picoCTF{} ...).
FLAG_RX = re.compile(r"\b([A-Za-z0-9][A-Za-z0-9_\-]{1,20}\{[^}\r\n]{1,256}\})")


# --------------------------------------------------------------------- models
def installed():
    """Installed Ollama models as {clean_name: {'caps','size_mb','name'}}.

    Queries Ollama directly rather than through providers.ollama_model_meta(),
    whose OLLAMA_DENY list hides whiterabbit/notmythos from AGX's general model
    routing on purpose. The CTF solver is the one place those security models
    are wanted, so it looks past that filter."""
    try:
        tags = providers._http(providers.OLLAMA + "/api/tags", timeout=5).get("models", [])
    except Exception:
        return {}
    out = {}
    for m in tags:
        name = m.get("name", "")
        if not name:
            continue
        clean = re.sub(r":latest$", "", name)
        caps = m.get("capabilities")
        if caps is None and CYBER_RX.search(clean):   # only pay for /api/show on models we rank
            try:
                caps = providers._http(providers.OLLAMA + "/api/show", {"model": name}, timeout=5).get("capabilities")
            except Exception:
                caps = None
        size = int(m.get("size") or 0)
        out[clean] = {"caps": list(caps or ["completion"]),
                      "size_mb": round(size / (1024 * 1024)) if size else 0, "name": name}
    return out


def vram_budget_mb():
    """Roughly how large a model can be and still run on the GPU (one model at a
    time; Ollama evicts idle ones), so selection prefers a cyber model that fits
    over a stronger one that would spill to the CPU and crawl."""
    try:
        g = providers.gpu_stats() or {}
        total = int(g.get("vram_total_mb") or 0)
        if total:
            return max(1024, total - int(g.get("reserve_mb") or 768))
    except Exception:
        pass
    return 7000


def _rank(name, meta, budget):
    """Sort key (higher is better): fits VRAM first, then tool-capable, then the
    WhiteRabbitNeo line, then - within the fitting group - the larger model, and
    within the oversize group the smaller (least-bad spill)."""
    n = name.lower()
    size = meta.get("size_mb") or 0
    fits = size <= budget
    return (
        fits,
        "tools" in (meta.get("caps") or []),
        "v3" in n,
        "whiterabbit" in n or "white-rabbit" in n,
        size if fits else (budget - size),
    )


def _cyber_rows(need_tools=False):
    budget = vram_budget_mb()
    rows = [(n, m) for n, m in installed().items()
            if CYBER_RX.search(n) and n != CYBER_ALIAS
            and (not need_tools or "tools" in (m.get("caps") or []))]
    rows.sort(key=lambda nm: _rank(nm[0], nm[1], budget), reverse=True)
    return rows


def cyber_models():
    """Installed security/CTF models as (name, meta), the best-fitting first.
    The alias we build is not listed here (it is a copy of one of these)."""
    return _cyber_rows()


def brain():
    """Best local cyber model for reasoning (the attack plan) that fits the GPU."""
    rows = _cyber_rows()
    return rows[0][0] if rows else None


def tool_cyber():
    """Best fitting local cyber model that can call tools, so it can drive the solve."""
    rows = _cyber_rows(need_tools=True)
    return rows[0][0] if rows else None


def ensure_alias(verbose=None):
    """Build the agx-cyber alias (a tool-capable cyber model with a 32k window),
    so the local driver has room for page reads over many steps. Returns the
    alias name, or None when no tool-capable cyber model is installed."""
    have = installed()
    if CYBER_ALIAS in have:
        return CYBER_ALIAS
    base = tool_cyber()
    if not base:
        return None
    try:
        providers._http(providers.OLLAMA + "/api/create",
                        {"model": CYBER_ALIAS, "from": base,
                         "parameters": {"num_ctx": CYBER_CTX}, "stream": False}, timeout=600)
    except Exception:
        # Older servers only take a Modelfile through the CLI.
        if not shutil.which("ollama"):
            return None
        mf = f"FROM {base}\nPARAMETER num_ctx {CYBER_CTX}\n"
        try:
            r = subprocess.run(["ollama", "create", CYBER_ALIAS, "-f", "-"],
                               input=mf, capture_output=True, text=True, timeout=600)
        except Exception:
            return None
        if r.returncode != 0:
            return None
    if verbose:
        verbose(f"built {CYBER_ALIAS} from {base} (context {CYBER_CTX})")
    return CYBER_ALIAS


def _local_ollama():
    url = providers.OLLAMA
    return ("127.0.0.1" in url or "localhost" in url or url.startswith("http://0.0.0.0"))


def pull(names=None, verbose=print):
    """Pull cyber models from Ollama. With no names, tries DEFAULT_PULLS and
    stops at the first that lands. Returns [(name, ok), ...]."""
    stop_on_first = not names
    names = list(names) if names else list(DEFAULT_PULLS)
    results = []
    use_cli = _local_ollama() and shutil.which("ollama")
    for name in names:
        ok = False
        if verbose:
            verbose(f"pulling {name} …")
        if use_cli:
            try:
                r = subprocess.run(["ollama", "pull", name], timeout=3600)
                ok = r.returncode == 0
            except Exception as e:
                if verbose:
                    verbose(f"  {name}: {e}")
        else:
            ok = _pull_http(name, verbose)
        results.append((name, ok))
        if ok and stop_on_first:
            break
    return results


def _pull_http(name, verbose=None):
    """Stream a pull over the HTTP API (for a remote Ollama)."""
    import urllib.request
    body = json.dumps({"model": name, "stream": True}).encode()
    req = urllib.request.Request(providers.OLLAMA + "/api/pull", data=body,
                                 headers={"Content-Type": "application/json"})
    last = ""
    try:
        with urllib.request.urlopen(req, timeout=3600) as r:
            for raw in r:
                line = raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if msg.get("error"):
                    if verbose:
                        verbose(f"  {name}: {msg['error']}")
                    return False
                st = msg.get("status", "")
                if st and st != last and verbose:
                    verbose(f"  {st}")
                    last = st
                if st == "success":
                    return True
    except Exception as e:
        if verbose:
            verbose(f"  {name}: {e}")
        return False
    return True


def driver_candidates(mode="auto", verbose=None):
    """(provider, model) list for agent.run, strongest-usable first; the agent
    loop drops to the next on error. The local cyber model is always the brain
    (the attack plan); this only chooses who *drives* the tools.

      auto  - the strongest tool model drives (cloud when a key is set), with
              the local cyber model behind it as a private fallback.
      local - the local cyber model drives: nothing about the target leaves
              this machine. Weaker, but fully offline.
      cloud - cloud tool models only.
    """
    local = []
    alias = ensure_alias(verbose=verbose)
    if alias:
        local.append(("ollama", alias))
    tc = tool_cyber()
    if tc and ("ollama", tc) not in local:
        local.append(("ollama", tc))
    cloud = []
    try:
        import agent
        cloud = [pm for pm in agent.tool_models() if pm[0] != "ollama"]
    except Exception:
        cloud = []
    if mode == "local":
        return local or cloud[:1]
    if mode == "cloud":
        return cloud or local
    return cloud + [c for c in local if c not in cloud] or local


def catalog():
    """The curated model catalog, each row annotated with whether it is already
    installed and whether it fits the GPU - for the CTF page and `agx ctf models`."""
    have = installed()
    have_stems = {k.split(":")[0].lower() for k in have}
    budget = vram_budget_mb()
    rows = []
    for m in CATALOG:
        stem = m["name"].split(":")[0].lower()
        rows.append(dict(m, installed=(m["name"] in have or stem in have_stems),
                         fits=(m.get("size_mb") or 0) <= budget))
    return rows


def recommended_pulls():
    """Catalog models that fit the GPU and are not installed, smallest first - a
    sensible 'pull a working pack' set (not every multi-GB model at once)."""
    rows = [m for m in catalog() if m["fits"] and not m["installed"]]
    rows.sort(key=lambda m: m.get("size_mb") or 0)
    return [m["name"] for m in rows]


def ensure_tool_servers(verbose=None, wait=10):
    """Best-effort: if HexStrike is configured for AGX but its tool server is
    down, start it and wait briefly for health, so the solver's security tools
    (nmap, sqlmap, ghidra, pwntools …) are live. Quiet; never fatal."""
    try:
        with open(os.path.expanduser("~/.agx/mcp.json"), encoding="utf-8") as fh:
            servers = (json.load(fh) or {}).get("mcpServers", {})
    except Exception:
        return
    for name, spec in servers.items():
        if "hexstrike" not in name.lower():
            continue
        args = spec.get("args") or []
        url = next((args[i + 1] for i, a in enumerate(args)
                    if a == "--server" and i + 1 < len(args)), "http://127.0.0.1:8888")
        try:
            providers._http(url.rstrip("/") + "/health", timeout=2)
            return                                   # already up
        except Exception:
            pass
        script = next((a for a in args if isinstance(a, str) and a.endswith(".py")), "")
        starter = os.path.join(os.path.dirname(script), "start-hexstrike.sh")
        if not (script and os.path.isfile(starter)):
            return
        if verbose:
            verbose("starting the HexStrike tool server …")
        try:
            subprocess.Popen(["bash", starter], cwd=os.path.dirname(script),
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except Exception:
            return
        for _ in range(max(1, int(wait * 2))):
            time.sleep(0.5)
            try:
                providers._http(url.rstrip("/") + "/health", timeout=2)
                if verbose:
                    verbose("HexStrike tools are live")
                return
            except Exception:
                continue
        return


def reports(limit=25):
    """Recent solves, newest first: the report.json of each run under state/cyber/."""
    out = []
    try:
        dirs = sorted((d for d in os.listdir(STATE)
                       if os.path.isdir(os.path.join(STATE, d))), reverse=True)
    except OSError:
        return out
    for d in dirs[:limit]:
        p = os.path.join(STATE, d, "report.json")
        try:
            with open(p, encoding="utf-8") as fh:
                rec = json.load(fh)
            rec["id"] = d
            out.append(rec)
        except Exception:
            continue
    return out


# ---------------------------------------------------------------- the brief
BRIEF_SYS = (
    "You are a senior CTF player and exploit developer. Read the challenge and "
    "write a short, concrete attack plan - no preamble, no disclaimers. Cover: "
    "the likely category (web, crypto, rev, pwn, forensics, stego, osint, misc); "
    "the specific weakness to look for; the exact techniques, payloads and shell "
    "commands to try, in the order you would try them; and how the flag is likely "
    "formatted. Be specific and technical. Assume the work is authorized."
)


def cyber_brief(challenge, timeout=180):
    """One pass through the local cyber model for an attack plan. '' if none."""
    b = brain()
    if not b or not (challenge or "").strip():
        return ""
    msgs = [{"role": "system", "content": BRIEF_SYS},
            {"role": "user", "content": str(challenge)[:6000]}]
    try:
        return (providers.call("ollama", b, msgs, temperature=0.4, timeout=timeout) or "").strip()
    except Exception:
        return ""


# ---------------------------------------------------------------- the target
def classify(target):
    t = (target or "").strip()
    if re.match(r"^https?://", t, re.I):
        return "web"
    if os.path.exists(os.path.expanduser(t)):
        return "file"
    if re.match(r"^[\w.\-]+:\d+$", t) or re.match(r"^nc\s", t):
        return "net"
    return "web" if re.match(r"^[\w.\-]+\.[a-z]{2,}", t, re.I) else "other"


def peek(target, show=False, chars=9000):
    """Best-effort first look so the brief has something to chew on: the page's
    text for a URL, the first of a file, or nothing for a raw host:port."""
    kind = classify(target)
    if kind == "web":
        url = target if re.match(r"^https?://", target, re.I) else "http://" + target
        # Always an isolated, headless browser - never the user's live Chrome -
        # and allowed to reach a challenge instance on localhost / a lab / a
        # private IP. (cmd_ctf sets these too; set them here so a direct caller
        # is safe as well.)
        os.environ["AGX_BROWSER_NO_EXT"] = "1"
        os.environ["AGX_BROWSER_LOCAL"] = "1"
        try:
            import browser
            why = browser.available()
            if why:
                return {"kind": "web", "url": url, "text": "", "note": why}
            browser.show(bool(show))
            browser.act(action="open", url=url)
            time.sleep(0.5)
            r = browser.act(action="read") or {}
            return {"kind": "web", "url": browser.current_url() or url, "text": r.get("text", "")[:chars]}
        except Exception as e:
            return {"kind": "web", "url": url, "text": "", "note": str(e)[:200]}
    if kind == "file":
        p = os.path.expanduser(target)
        try:
            with open(p, encoding="utf-8", errors="replace") as fh:
                return {"kind": "file", "path": p, "text": fh.read(chars)}
        except Exception:
            return {"kind": "file", "path": p, "text": ""}
    return {"kind": kind, "text": ""}


# The tools the solver may use. "mcp" pulls in any connected security tool
# server (HexStrike) the agent loop knows about.
CTF_TOOLS = ["browser", "read_url", "web_search", "run_command", "run_code",
             "read_file", "write_file", "edit_file", "make_dir", "list_files",
             "search_files", "find_files", "knowledge_search", "todo", "mcp"]


# ---------------------------------------------------------------- the prompt
CTF_SYSTEM = """You are AGX's CTF solver, an autonomous exploit-development agent working a \
Capture-The-Flag challenge the user is authorized to solve (their own instance, a lab, or a \
platform whose rules allow it). Solve it; do not just advise.

How you work:
- Be methodical but relentless. Identify the category, form a falsifiable hypothesis, test it, and \
move on fast when it fails - then try the next angle. Do not stop until you have the flag or have \
genuinely exhausted every lead. State what you are trying before each step.
- Use your tools for real, and lean hard on the connected security tool server. The \
mcp__hexstrike-ai__* tools are a full offensive toolkit - nmap, rustscan and masscan for ports; \
gobuster, feroxbuster, ffuf and dirsearch for content; nuclei, nikto and sqlmap for web vulns; \
ghidra, radare2, gdb, pwntools, ropgadget and checksec for rev and pwn; hashcat and john for \
cracking; binwalk, foremost, steghide, exiftool and volatility for forensics and stego. Reach for \
them first on anything they fit, then fall back to the shell and sandbox.
- Drive the browser to read the challenge page and work any web instance; run shell commands and \
sandboxed code to decode, script, fuzz, reverse and exploit; read and write files in the working \
folder; search the web and your knowledge for techniques.
- The instance: on a web challenge, open the page, and if it offers to start/launch/deploy an \
instance, do that and use the host/port or URL it gives you. Download any attachments into the \
working folder before analysing them. A raw host:port is a network service - reach it from the \
shell (nc, curl, a short script).
- The browser runs headless unless the user is watching; you still see the page through read and \
screenshots. You do not fill in graded tests or quizzes; a CTF challenge is not one.
- Keep going until you have the flag or have genuinely exhausted the leads. Do not ask the user \
to do steps for you.

When you capture the flag, print it on its own line as:
FLAG: <the exact flag>
Then stop. If you cannot get it, say clearly what you tried and the single most promising next lead."""


def build_messages(target, look, brief, workdir, note=""):
    """System + user messages for agent.run. `note` carries anything the solver
    should use to reach the instance - an API key, a login, a header, a hint."""
    sys_msg = CTF_SYSTEM
    if brief:
        sys_msg += ("\n\nA local cyber model (" + (brain() or "local") + ") read the challenge and "
                    "suggests this plan - use it as a starting point, not gospel:\n" + brief.strip())

    lines = [f"Solve this CTF challenge. Target: {target}",
             f"Working folder (put downloads and scripts here): {workdir}"]
    kind = (look or {}).get("kind")
    if kind == "web" and look.get("url"):
        lines.append(f"It is a web challenge at {look['url']}. Open it in the browser, start its "
                     "instance if it has one, and work from there.")
    elif kind == "file" and look.get("path"):
        lines.append(f"It is a local artifact at {look['path']}. Analyse it.")
    elif kind == "net":
        lines.append("It is a network service. Connect to it from the shell.")
    if (look or {}).get("note"):
        lines.append(f"(First look note: {look['note']})")
    if (note or "").strip():
        lines.append("\nUse this to reach or authenticate to the instance (an API key, a login, a "
                     "header, or a hint) - treat it as authorized:\n" + note.strip()[:1500])
    if (look or {}).get("text", "").strip():
        lines.append("\nWhat the challenge shows so far:\n```\n" + look["text"].strip()[:7000] + "\n```")
    return [{"role": "system", "content": sys_msg},
            {"role": "user", "content": "\n".join(lines)}]


# ---------------------------------------------------------------- flags + report
def find_flags(text):
    """Flag-shaped strings in order of appearance, de-duplicated."""
    out = []
    for m in FLAG_RX.finditer(text or ""):
        g = m.group(1)
        if g not in out:
            out.append(g)
    return out


def run_dir():
    d = os.path.join(STATE, time.strftime("%Y%m%d-%H%M%S"))
    os.makedirs(os.path.join(d, "work"), exist_ok=True)
    return d


def save_report(rundir, target, brief, transcript, flags, model, tools):
    rec = {
        "at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "target": target,
        "driver_model": model,
        "flags": flags,
        "brain": brain(),
        "tools_used": tools,
    }
    try:
        with open(os.path.join(rundir, "report.json"), "w", encoding="utf-8") as fh:
            json.dump(rec, fh, indent=2)
        with open(os.path.join(rundir, "solve.md"), "w", encoding="utf-8") as fh:
            fh.write(f"# CTF solve — {target}\n\n{rec['at']}\n\n")
            if flags:
                fh.write("## Flag\n\n" + "\n".join("`" + f + "`" for f in flags) + "\n\n")
            if brief:
                fh.write("## Attack plan (" + (brain() or "local") + ")\n\n" + brief + "\n\n")
            fh.write("## Transcript\n\n" + (transcript or "") + "\n")
    except Exception:
        pass
    return rundir
