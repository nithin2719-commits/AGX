#!/usr/bin/env python3
"""Model providers for AGX: free cloud tiers and local Ollama in one registry.

Used by router.py (direct model calls), run.sh and meet.sh (the opencode
worker's model) and dashboard.py (the providers panel).

A tier is what the work needs:
  small   fast and cheap - classifying tasks, docs, short edits
  big     strongest reasoning - questions, planning, the opencode worker
  vision  understands images - screenshots, diagrams, UI reviews

Nothing here spends money. Cloud providers are used on their free tiers only
(add a key and that provider joins in), Ollama runs on this machine, and
OpenCode Zen's free models are reached through the opencode CLI with no key.

Commands
  providers.py status [--json]   what is configured and what each tier uses
  providers.py pick <tier>       the provider/model a tier resolves to now
  providers.py test <provider>   one tiny call to check a key works
  providers.py opencode-model    best model for the opencode worker
  providers.py opencode-config   write state/opencode.json, print its path
  providers.py ollama-setup      create AGX model aliases with a usable context
"""
import base64, json, os, queue, re, socket, subprocess, sys, threading, time, urllib.error, urllib.parse, urllib.request

from agx_env.core.config import atomic_write_json, set_config_env_value
from agx_env.core.paths import state_dir as _resolve_state_dir
from agx_env.core.resilience import CircuitBreaker as _CoreCircuitBreaker, LimitLearner
from agx_env.platforms import gpu as _plat_gpu

from agx_env.core.paths import home as _agx_home

BASE = _agx_home()
STATE = os.environ.get("AGX_STATE_DIR") or (
    _resolve_state_dir(BASE)
    if ("site-packages" in BASE or "dist-packages" in BASE or not os.access(BASE, os.W_OK))
    else os.path.join(BASE, "state")
)
CONFIG = os.environ.get("AGX_CONFIG_FILE") or os.path.join(BASE, "config.env")
SETTINGS = os.path.join(BASE, "settings.json")
TIERS = ("small", "big", "vision")
LIMIT_LEARNER = LimitLearner()


def load_config():
    """Read API keys from config.env without executing it.

    The dashboard runs as a systemd service that never sources config.env, so
    the registry loads it itself. Variables already in the environment win.
    """
    try:
        with open(CONFIG, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return
    for line in lines:
        m = re.match(r"\s*(?:export\s+)?([A-Z][A-Z0-9_]*)=(['\"]?)(.*)\2\s*$", line)
        if m and m.group(1) != "AGX_NAME" and m.group(3) and not os.environ.get(m.group(1)):      # the name may change while AGX runs
            os.environ[m.group(1)] = m.group(3)


load_config()


def _ollama_url():
    h = os.environ.get("OLLAMA_HOST", "").strip() or "127.0.0.1:11434"
    if "://" not in h:
        h = "http://" + h
    return h.replace("://0.0.0.0", "://127.0.0.1").rstrip("/")


def _localai_url():
    h = (os.environ.get("AGX_LOCALAI_URL") or os.environ.get("LOCALAI_URL") or "").strip() or "127.0.0.1:8080"
    if "://" not in h:
        h = "http://" + h
    h = h.replace("://0.0.0.0", "://127.0.0.1").rstrip("/")
    return h[:-3] if h.endswith("/v1") else h


OLLAMA = _ollama_url()
LOCALAI = _localai_url()

# Installed models AGX never picks on its own: abliterated or "uncensored"
# fine-tunes and tools sold for writing malware. Autonomous workers have shell
# access, so they run on mainstream models only.
OLLAMA_DENY = re.compile(r"wormgpt|abliterat|uncen|whiterabbit|notmythos", re.I)

# AGX aliases: the same weights with a context window agents can use. Ollama
# serves API calls with 4096 tokens by default, which silently truncates an
# agent's prompt. Only "agent" aliases are offered to the opencode worker: a
# 7B model cannot follow its tool protocol and loops until the timeout.
ALIASES = {
    "agx-coder": {"bases": ["qwen3-coder:30b", "gpt-oss:20b", "qwen3:30b", "qwen3:32b"],
                  "ctx": 32768, "agent": True},
    "agx-coder-fast": {"bases": ["qwen2.5-coder:7b", "qwen3:8b", "llama3.2:latest"],
                       "ctx": 16384, "agent": False},
    "agx-vision": {"bases": ["qwen3-vl:8b", "llama3.2-vision:11b", "gemma3:12b"],
                   "ctx": 16384, "agent": False},
}

# Each tier lists model patterns, best first. Patterns are regular expressions
# matched against the provider's live model list; when several models match one
# pattern the newest version wins, so glm-5.3 beats glm-5.2 without an edit.
PROVIDERS = {
    "nvidia": {
        "label": "NVIDIA NIM",
        "url": "https://integrate.api.nvidia.com/v1",
        "env": "NVIDIA_API_KEY", "prefix": "nvapi-",
        "signup": "https://build.nvidia.com",
        "blurb": "Nemotron 3 Ultra, Nemotron 3.5 (vision, fast tools) on free credits",
        # Ordered by what answers on the free tier. Benchmarked 2026-10-22:
        # Nemotron 3 Ultra 0.6-1.4 s, Nemotron 3.5 Super VL (sees images, calls
        # tools) ~2 s, Nemotron 3.5 Lightning calls tools in ~0.7 s; Nemotron 3
        # Super is gone (404); GLM-5.3, DeepSeek V4.1 flash, Gemma 4 and
        # gpt-oss-20b did not start within 25 s. Slow starters are also skipped
        # at run time once they are measured, see slow().
        "tiers": {
            "big": [r"^nvidia/nemotron-3-ultra-", r"^nvidia/nemotron-3\.5-super-vl-", r"^qwen/qwen3-coder-480b",
                    r"^qwen/qwen3\.5-397b", r"^z-ai/glm-5(\.\d+)?$", r"^moonshotai/kimi-k\d",
                    r"^deepseek-ai/deepseek-v4-pro-\d+$", r"^minimaxai/minimax-m\d",
                    r"^mistralai/mistral-large-4", r"^mistralai/mistral-large-3",
                    r"^nvidia/nemotron-3-super-"],
            "small": [r"^nvidia/nemotron-3\.5-lightning-", r"^nvidia/nemotron-3\.5-bolt-",
                      r"^nvidia/nemotron-3-nano-omni-", r"^nvidia/nemotron-3-super-",
                      r"^openai/gpt-oss-20b$", r"^qwen/qwen3-next-80b",
                      r"^qwen/qwen2\.5-coder-32b", r"^nvidia/nemotron-3\.5-lightning",
                      r"^z-ai/glm-5(\.\d+)?-flash$", r"^deepseek-ai/deepseek-v4(\.\d+)?-flash$"],
            "vision": [r"^nvidia/nemotron-3\.5-super-vl-", r"^nvidia/nemotron-3-nano-omni-",
                       r"^google/gemma-4-31b-it$", r"^nvidia/nemotron-nano-12b-v2-vl$",
                       r"^qwen/qwen3\.5-397b", r"^minimaxai/minimax-m3$",
                       r"^z-ai/glm-5(\.\d+)?-flash$", r"^moonshotai/kimi-k3",
                       r"^deepseek-ai/deepseek-v4\.1-flash$"],
        },
    },
    "openrouter": {
        "label": "OpenRouter",
        "url": "https://openrouter.ai/api/v1",
        "env": "OPENROUTER_API_KEY", "prefix": "sk-or-",
        "signup": "https://openrouter.ai/keys",
        "blurb": "dozens of :free models, 50 requests/day without credits",
        "free_only": True,
        "tiers": {
            # Free Inkling only serves the agent apps OpenRouter lists, so it is
            # left out: every other caller gets a 403.
            "big": [r"nemotron-3-ultra.*:free$", r"nemotron-3\.5-super-vl.*:free$",
                    r"^poolside/laguna-s-.*:free$", r"nemotron-3-super.*:free$"],
            "small": [r"nemotron-3\.5-lightning:free$", r"^cohere/north-mini-code:free$",
                      r"^poolside/laguna-xs-.*:free$", r"^google/gemma-4-26b.*:free$"],
            "vision": [r"nemotron-3\.5-super-vl.*:free$", r"^google/gemma-4-31b-it:free$",
                       r"nemotron-3-nano-omni.*:free$"],
        },
    },
    "github": {
        "label": "GitHub Models",
        "url": "https://models.github.ai/inference",
        "env": "GITHUB_TOKEN", "prefix": "",
        "signup": "https://github.com/settings/personal-access-tokens/new",
        "blurb": "free GPT-4.1, DeepSeek, Llama and more with a GitHub token (models:read)",
        # GitHub's catalog lives on a different path, so list the stable free
        # ids here. A renamed one just rests and routing falls back.
        "static": ["openai/gpt-4.1", "openai/gpt-4o", "openai/gpt-4.1-mini",
                   "openai/gpt-4o-mini", "deepseek/DeepSeek-R1-0528", "deepseek/DeepSeek-V3-0324",
                   "meta/Llama-3.3-70B-Instruct", "meta/Llama-4-Maverick-17B-128E-Instruct-FP8",
                   "mistral-ai/Mistral-Large-2411", "microsoft/Phi-4"],
        "tiers": {
            "big": [r"gpt-4\.1$", r"deepseek-r1", r"llama-4-maverick", r"deepseek-v3",
                    r"gpt-4o$", r"llama-3\.3-70b", r"mistral-large"],
            "small": [r"gpt-4\.1-mini$", r"gpt-4o-mini$", r"phi-4$"],
            "vision": [r"gpt-4o$", r"gpt-4\.1$", r"llama-4-maverick"],
        },
    },
    "huggingface": {
        "label": "Hugging Face",
        "url": "https://router.huggingface.co/v1",
        "env": "HF_TOKEN", "prefix": "hf_",
        "signup": "https://huggingface.co/settings/tokens",
        "blurb": "OpenAI-compatible router to 100+ models; a small free monthly credit",
        "tiers": {
            "big": [r"Qwen/Qwen4-", r"mistralai/Mistral-Large-4", r"zai-org/GLM-5\.\d+$",
                    r"moonshotai/Kimi-K\d", r"deepseek-ai/DeepSeek-V\d(?!.*Flash)",
                    r"Qwen/Qwen3\.\d+-\d+B$", r"meta-llama/Llama-3\.3-70B"],
            "small": [r"zai-org/GLM-5\.\d+-Flash", r"deepseek-ai/DeepSeek-V\d.*-Flash",
                      r"meta-llama/Llama-3\.1-8B", r"google/gemma-4-31"],
            "vision": [r"Qwen/Qwen3\.\d+-\d+B$", r"google/gemma-4-31", r"Qwen/Qwen2\.5-VL"],
        },
    },
    "chatanywhere": {
        "label": "ChatAnywhere (GPT)",
        "url": "https://api.chatanywhere.tech/v1",
        "env": "CHATANYWHERE_API_KEY", "prefix": "sk-",
        "signup": "https://github.com/chatanywhere/GPT_API_free",
        "blurb": "free GPT-4o-mini and GPT-3.5 proxy; register a token on their GitHub",
        "static": ["gpt-4o-mini", "gpt-4.1-mini", "gpt-3.5-turbo", "deepseek-r1", "deepseek-v3"],
        "tiers": {
            "big": [r"^gpt-4\.1-mini$", r"^deepseek-r1$", r"^deepseek-v3$", r"^gpt-4o-mini$"],
            "small": [r"^gpt-4o-mini$", r"^gpt-3\.5-turbo$"],
            "vision": [r"^gpt-4o-mini$"],
        },
    },
    "kilo": {
        "label": "Kilo (free)",
        "url": "https://api.kilo.ai/api/gateway",
        "env": "", "prefix": "",
        "signup": "https://kilo.ai/docs/gateway/models-and-providers",
        "blurb": "no key needed: Nemotron 3 Ultra and Super VL, quick, 200 requests an hour. It may keep what you send",
        # Its free models answer without an account; the limit is per address (kilo.ai/docs/gateway/authentication and
        # usage-and-billing, read 2026-12-23). Tool calls tried the same day: Ultra, Super VL and Lightning in 1-2 s.
        "anon": True, "hourly": 200, "free_only": True,
        "tiers": {
            "big": [r"^nvidia/nemotron-3-ultra.*:free$", r"^nvidia/nemotron-3\.5-super-vl.*:free$", r"^kilo-auto/free$"],
            "small": [r"^nvidia/nemotron-3\.5-lightning.*:free$", r"^upstage/solar-mini-.*free$", r"^kilo-auto/free$"],
            "vision": [r"^nvidia/nemotron-3\.5-super-vl.*:free$", r"^nvidia/nemotron-3-nano-omni-.*:free$"],
        },
    },
    "ovh": {
        "label": "OVHcloud (free)",
        "url": "https://oai.endpoints.kepler.ai.cloud.ovh.net/v1",
        "env": "", "prefix": "",
        "signup": "https://www.ovhcloud.com/en/public-cloud/ai-endpoints/",
        "blurb": "no key needed: Qwen 397B, Llama 70B, gpt-oss and a vision model, EU-hosted but slow",
        "anon": True,
        "tiers": {
            "big": [r"Qwen3\.5-397B", r"Qwen3-Coder-30B", r"gpt-oss-120b",
                    r"Qwen3\.8-27B", r"Meta-Llama-3_3-70B"],
            "small": [r"Qwen3\.5-9B", r"Mistral-Small-3", r"gpt-oss-20b", r"Mistral-Nemo"],
            "vision": [r"Qwen2\.5-VL-72B", r"Qwen3\.8-27B", r"Qwen3\.6-27B"],
        },
    },
    "gemini": {
        "label": "Google Gemini",
        "url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "env": "GEMINI_API_KEY", "prefix": "AIza",
        "signup": "https://aistudio.google.com/apikey",
        "blurb": "Gemini Flash free tier, strong with images",
        "tiers": {
            "big": [r"^gemini-flash-latest$", r"^gemini-\d+(\.\d+)?-flash$"],
            "small": [r"^gemini-flash-lite-latest$", r"^gemini-\d+(\.\d+)?-flash-lite$"],
            "vision": [r"^gemini-flash-latest$", r"^gemini-\d+(\.\d+)?-flash$"],
        },
    },
    "zai": {
        "label": "Z.ai (GLM)",
        "url": "https://api.z.ai/api/paas/v4",
        "env": "ZHIPU_API_KEY", "prefix": "",
        "signup": "https://z.ai",
        "blurb": "GLM direct; the -flash models are free",
        # Z.ai has no model listing endpoint, and only these are free.
        "static": ["glm-4.7-flash", "glm-4.5-flash", "glm-4.6v-flash"],
        "tiers": {
            "big": [r"^glm-4\.\d+-flash$"],
            "small": [r"^glm-4\.\d+-flash$"],
            "vision": [r"^glm-4\.\d+v-flash$"],
        },
    },
    "groq": {
        "label": "Groq",
        "url": "https://api.groq.com/openai/v1",
        "env": "GROQ_API_KEY", "prefix": "gsk_",
        "signup": "https://console.groq.com/keys",
        "blurb": "fastest replies, free tier with per-minute limits",
        "tiers": {
            "big": [r"^openai/gpt-oss-120b$", r"^qwen/qwen3\.\d+-27b$",
                    r"^llama-3\.3-70b-versatile$"],
            "small": [r"^openai/gpt-oss-20b$", r"^llama-3\.1-8b-instant$"],
            "vision": [r"^qwen/qwen3\.\d+-27b$"],
        },
    },
    "cerebras": {
        "label": "Cerebras",
        "url": "https://api.cerebras.ai/v1",
        "env": "CEREBRAS_API_KEY", "prefix": "csk-",
        "signup": "https://cloud.cerebras.ai",
        "blurb": "very fast gpt-oss-120b, free daily token allowance",
        "tiers": {
            "big": [r"^gpt-oss-120b$", r"^qwen-3\.\d+-27b$"],
            "small": [r"^gpt-oss-120b$"],
            "vision": [r"^qwen-3\.\d+-27b$"],
        },
    },
    "mistral": {
        "label": "Mistral",
        "url": "https://api.mistral.ai/v1",
        "env": "MISTRAL_API_KEY", "prefix": "",
        "signup": "https://console.mistral.ai/api-keys",
        "blurb": "Devstral coding models on the free experiment tier",
        "tiers": {
            "big": [r"^devstral-latest$", r"^devstral-medium-latest$",
                    r"^mistral-medium-latest$"],
            "small": [r"^devstral-small-latest$", r"^mistral-small-latest$"],
            "vision": [r"^mistral-medium-latest$", r"^pixtral-large-latest$"],
        },
    },
    "opencode": {
        "label": "OpenCode Zen (free)",
        "url": "", "env": "", "prefix": "",
        "signup": "https://opencode.ai",
        "blurb": "no key: OpenCode's free models (Big Pickle, Nemotron 3 Ultra, MiMo, Step-5 …) "
                 "run through the opencode CLI, about 5-10 s a reply",
        # Zen's free tier only answers requests made by OpenCode itself, so
        # these models are reached by running `opencode run` with its built-in
        # read-only plan agent in an empty folder, never by calling Zen directly.
        "cli": True,
        "tiers": {
            "big": [r"^nemotron-3-ultra-free$", r"^nemotron-3\.5-super-vl-free$",
                    r"^deepseek-v4\.\d+-flash-free$", r"^flint-\d+b-free$",
                    r"^big-pickle$", r"^step-\d.*-free$",
                    r"^longcat-.*-free$", r"^muse-spark.*-free$", r"^mimo-.*-free$"],
            "small": [r"^nemotron-3\.5-lightning-free$", r"^hy4-flash-free$",
                      r"^space-bunny-free$", r"^mimo-.*-flash-free$", r"^cat-jam-free$"],
            "vision": [r"^nemotron-3\.5-super-vl-free$", r"^mimo-.*-free$",
                       r"^step-\d.*-free$", r"^space-bunny-free$", r"^muse-spark.*-free$"],
        },
    },
    "ollama": {
        "label": "Ollama (local)",
        "url": OLLAMA + "/v1",
        "env": "", "prefix": "",
        "signup": "https://ollama.com/download",
        "blurb": "runs on this machine: private, no key, no rate limit",
        "local": True,
        "tiers": {
            "big": [r"^agx-coder$", r"^qwen3-coder:30b$", r"^gpt-oss:20b$",
                    r"^qwen3:3[02]b$", r"^deepseek-r1:32b$"],
            "small": [r"^agx-coder-fast$", r"^qwen2\.5-coder:7b$", r"^qwen3:8b$",
                      r"^llama3\.2$"],
            "vision": [r"^agx-vision$", r"^qwen3-vl:8b$", r"^llama3\.2-vision:11b$",
                       r"^nemotron3:33b$"],
        },
    },
    "localai": {
        "label": "LocalAI (local)",
        "url": LOCALAI + "/v1",
        "env": "LOCALAI_API_KEY", "prefix": "",
        "signup": "https://localai.io",
        "blurb": "runs locally with OpenAI-compatible chat, audio TTS/STT and embeddings",
        "local": True,
        "openai_local": True,
        "tiers": {
            "big": [r"(?:coder|qwen3|deepseek|llama-?3\.[1-3]|gpt-oss|mistral|gemma|phi)", r".*"],
            "small": [r"(?:fast|mini|small|tiny|nano|light|flash|[1-9]b\b)", r".*"],
            "vision": [r"(?:vision|vl|llava|pixtral|minicpm|gemma-?3|multimodal)"],
        },
    },
}

# Provider order per tier. Big work goes to the strongest free models first,
# small work to the fastest. Pictures go to NVIDIA's Nemotron 3.5 Super VL first
# (about 2 s, against ~30 s for the local vision model); cyber work still keeps
# to this machine first (RECOMMEND["cyber"]["order"]).
ORDER = {
    "big": ["nvidia", "groq", "cerebras", "kilo", "opencode", "openrouter", "github", "gemini", "huggingface", "zai",
            "mistral", "chatanywhere", "ovh", "ollama", "localai"],
    "small": ["groq", "cerebras", "nvidia", "gemini", "github", "kilo", "opencode", "openrouter",
              "huggingface", "mistral", "zai", "chatanywhere", "ovh", "ollama", "localai"],
    "vision": ["nvidia", "ollama", "localai", "gemini", "kilo", "opencode", "github", "huggingface", "ovh", "zai",
               "openrouter", "groq", "mistral"],
}

# What are you using the model for? Each kind of work prefers different models
# than the plain small/big/vision tiers. A task lists model-name patterns in
# order of fitness, matched across every ready provider; the first live match
# wins, and the tier is the fallback when none match. `order` overrides which
# providers are tried first (cyber work goes local first, so nothing about a
# target leaves the machine).
RECOMMEND = {
    "code": {
        "label": "Code", "tier": "big",
        "blurb": "Writing, refactoring and fixing code",
        "prefer": [r"qwen3?-coder-480b", r"north-mini-code", r"devstral", r"nemotron-3-ultra",
                   r"gpt-4\.1$", r"glm-5(?!.*flash)", r"laguna-s", r"kimi-k\d",
                   r"llama-4-maverick", r"gpt-oss", r"qwen3?-?coder(?!.*fast)", r"agx-coder(?!-fast)"],
    },
    "reason": {
        "label": "Reasoning", "tier": "big",
        "blurb": "Hard problems, maths and multi-step planning",
        "prefer": [r"deepseek-r\d", r"nemotron-3-ultra", r"glm-5(?!.*flash)",
                   r"gpt-4\.1$", r"kimi-k\d", r"deepseek-v\d(?!.*flash)", r"qwen3:3\d",
                   r"nemotron-3-super"],
    },
    "vision": {
        "label": "Images", "tier": "vision",
        "blurb": "Reading screenshots, diagrams and photos",
        "prefer": [],                       # the vision tier already ranks these
    },
    "cyber": {
        "label": "Cyber / CTF", "tier": "big",
        "order": ["ollama", "localai", "nvidia", "opencode", "openrouter", "github", "gemini", "zai", "groq",
                  "cerebras", "mistral"],
        "blurb": "Security analysis, reverse engineering and CTF, kept local first "
                 "so nothing about a target leaves this machine",
        "prefer": [r"agx-cyber",     # the CTF solver's local cyber alias, when it fits VRAM
                   r"agx-coder(?!-fast)", r"deepseek-r\d", r"qwen3-coder",
                   r"glm-5(?!.*flash)", r"nemotron-3-ultra", r"kimi-k\d", r"deepseek-v\d(?!.*flash)"],
    },
    "quick": {
        "label": "Quick", "tier": "small",
        "blurb": "Short answers, classifying and quick edits",
        "prefer": [],                       # the small tier is already the fast pick
    },
    "write": {
        "label": "Writing", "tier": "big",
        "blurb": "Docs, summaries and plain-language explanations",
        "prefer": [r"gpt-4\.1$", r"glm-5(?!.*flash)", r"kimi-k\d", r"nemotron-3-ultra",
                   r"gpt-4o$", r"gpt-oss", r"llama3"],
    },
}


# The opencode worker's model, best first, matched against `opencode models`.
# Keyed providers lead because they are stronger; opencode's own free models
# need no key at all, and the local alias is the last resort.
OPENCODE_PREFS = [
    r"^nvidia/z-ai/glm-5(\.\d+)?$",
    r"^nvidia/moonshotai/kimi-k\d$",
    r"^nvidia/qwen/qwen3-coder-480b",
    r"^nvidia/qwen/qwen3\.5-397b",
    r"^zai/glm-4\.\d+-flash$",
    r"^openrouter/nvidia/nemotron-3-ultra.*:free$",
    r"^openrouter/poolside/laguna-s-.*:free$",
    r"^opencode/big-pickle$",
    r"^opencode/glm-5(\.\d+)?-free$",
    r"^opencode/nemotron-3-ultra-free$",
    r"^opencode/deepseek-v\d.*-free$",
    r"^opencode/laguna-s-.*-free$",
    r"^opencode/north-mini-code-free$",
    r"^opencode/.*-free$",
    r"^ollama/agx-coder$",
]


class ProviderError(Exception):
    """A provider could not serve this call; the caller tries the next one."""


class RateLimited(ProviderError):
    """Too many requests. daily: the free requests of a longer time (a day, or Kilo's hour) are used up, so retry_after is
    when they are back and no model of this provider is worth asking before."""

    def __init__(self, msg, retry_after=60, daily=False, guess=False):
        super().__init__(msg)
        self.retry_after = retry_after
        self.daily = daily
        self.guess = guess                              # the provider did not say when; retry_after is only the usual minute


_CB_LOCK = threading.Lock()
_BREAKERS = {}


def provider_breaker(prov):
    """Per-provider CircuitBreaker backed by agx_env.core.resilience (keyed by STATE + provider)."""
    key = (STATE, str(prov or ""))
    with _CB_LOCK:
        cb = _BREAKERS.get(key)
        if cb is None:
            cb = _CoreCircuitBreaker(str(prov), failure_threshold=3, recovery_timeout=60.0)
            _BREAKERS[key] = cb
        return cb


def circuit_open(prov):
    """True when provider circuit is OPEN right now (does not consume half-open probe)."""
    cb = provider_breaker(prov)
    st = getattr(cb.state, "value", str(cb.state))
    return str(st) == "open"


def reset_circuit_breakers():
    """Clear all in-memory provider circuit breakers."""
    with _CB_LOCK:
        _BREAKERS.clear()



# ------------------------------------------------------------------ state
def _state(name):
    os.makedirs(STATE, exist_ok=True)
    return os.path.join(STATE, name)


def _load(name, default):
    try:
        with open(_state(name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _save(name, data):
    atomic_write_json(_state(name), data, indent=1, private=True)


def cooling(prov):
    """Seconds left on a provider's rest after a 429 or a rejected key."""
    left = _load("provider-rest.json", {}).get(prov, 0) - time.time()
    return max(0, int(left))


def cool(prov, seconds):
    d = _load("provider-rest.json", {})
    d[prov] = time.time() + seconds
    _save("provider-rest.json", d)


def cool_after(prov, e):
    """Rest a provider that said "too many requests" for as long as it asked: at least half a minute, at most an hour,
    or until tomorrow's requests when today's are used up."""
    secs = min(max(e.retry_after, 30), 24 * 3600 if getattr(e, "daily", False) else 3600)
    cool(prov, secs)
    return secs


# A provider's model list says what it offers, not what answers. A model that
# returns 404 is listed but not served; one that sends nothing back is queued
# out on the free tier. Either one rests so the next model is tried instead,
# and comes back on its own when the rest runs out.
DEAD_REST = 24 * 3600
STUCK_REST = 30 * 60
BUSY_REST = 5 * 60            # the model's own host is rate limiting
HICCUP_REST = 60              # one failed start: four times as long for each more in a row, up to STUCK_REST
_STRIKES = {}                 # (provider, model) -> failures in a row; a restart forgives them


def resting(prov, model):
    """Seconds left on a model's rest after it failed to answer."""
    left = _load("model-rest.json", {}).get(f"{prov}/{model}", 0) - time.time()
    return max(0, int(left))


_REST_LOCK = threading.Lock()


def rest_model(prov, model, seconds):
    with _REST_LOCK:          # parallel probes fail together
        now = time.time()
        d = {k: v for k, v in _load("model-rest.json", {}).items() if v > now}
        d[f"{prov}/{model}"] = now + seconds
        try:
            _save("model-rest.json", d)
        except OSError:
            pass              # another process is writing it; the next failure retries


def never_answered(prov, model):
    """True for a model that was asked at least eight times here and failed every time."""
    rec = (_load("usage.json", {}).get("by_model") or {}).get(f"{prov}/{model}") or {}
    return rec.get("requests", 0) >= 8 and rec.get("errors", 0) >= rec["requests"]


def rest_after(prov, model, err):
    """Rest a model that failed, for as long as what went wrong deserves, and return the seconds. One 503 or one slow
    start is a hiccup and costs a minute; only a model that keeps failing is left alone for half an hour, and one that
    has never answered for a day. 0: the failure says nothing about this model (a refused key, a closed connection)."""
    s = str(err)
    gone = re.search(r"HTTP (404|410)\b", s) or (re.search(r"HTTP 403\b", s) and model in s)
    upstream = re.search(r"HTTP 429 in stream|Provider returned error|busy upstream", s)
    if not (gone or upstream or re.search(r"timed out|HTTP 5\d\d\b|empty|in stream|DEGRADED", s)):
        return 0
    n = _STRIKES[prov, model] = _STRIKES.get((prov, model), 0) + 1
    if gone:                                       # one that answered here in the last hours may be back soon
        secs = 3600 if n == 1 and latency(prov, model) else DEAD_REST
    elif never_answered(prov, model):
        secs = DEAD_REST
    else:
        secs = BUSY_REST if upstream else min(STUCK_REST, HICCUP_REST * 4 ** (n - 1))
    rest_model(prov, model, secs)
    return secs


def failed(prov, model, e):
    """A call failed: leave alone what is at fault. A provider that says "too many requests" or refuses the key is
    skipped altogether; a request this model cannot take (too long, an argument it does not know) says nothing about the
    next one; anything else rests the model."""
    s = str(e)
    if isinstance(e, RateLimited):
        return cool_after(prov, e)
    if re.search(r"HTTP 40[12]\b", s) or (re.search(r"HTTP 403\b", s) and model not in s):
        cool(prov, 3600)
        return 3600
    if re.search(r"HTTP (400|413|422)\b|^circuit '", s):
        return 0
    secs = rest_after(prov, model, e)
    if not secs:
        secs = HICCUP_REST
        rest_model(prov, model, secs)
    return secs


def short_error(e):
    """What went wrong, in a few plain words."""
    s = str(e).lower()
    if "402" in s or "credit" in s:
        return "out of free credits on this tier"
    if getattr(e, "daily", False):
        return "today's free requests are used up" if e.retry_after > 3600 else "this hour's free requests are used up"
    if "429" in s or "rate" in s:
        return "rate limited right now"
    if "404" in s or "410" in s:
        return "model not available"
    if "timed out" in s or "timeout" in s:
        return "took too long to start"
    if "403" in s or "401" in s:
        return "the key was refused"
    if re.search(r"http 5\d\d", s):
        return "its server has a problem"
    return str(e)[:90]


# How fast each model starts answering, learned from real use. A chat skips a
# model that took longer than SLOW_TTFT to say its first word in the last few
# hours, unless nothing quicker is free; the record fades so it is retried.
SLOW_TTFT = 20.0
LAT_KEEP = 4 * 3600
_LAT_LOCK = threading.Lock()


def latency(prov, model):
    rec = _load("latency.json", {}).get(f"{prov}/{model}") or {}
    return rec if rec.get("t", 0) > time.time() - LAT_KEEP else {}


def note_latency(prov, model, ttft):
    if ttft < SLOW_TTFT:                           # it answers (again)
        _STRIKES.pop((prov, model), None)
        _LOST.pop((prov, model), None)
    with _LAT_LOCK:
        d = _load("latency.json", {})
        key, now = f"{prov}/{model}", time.time()
        old = d.get(key) or {}
        prev = old.get("ttft") if old.get("t", 0) > now - LAT_KEEP else None
        d[key] = {"ttft": round(ttft if prev is None else 0.5 * prev + 0.5 * ttft, 2),
                  "n": int(old.get("n", 0)) + 1, "t": now}
        try:
            _save("latency.json", {k: v for k, v in d.items() if v.get("t", 0) > now - 7 * 86400})
        except OSError:
            pass


def slow(prov, model):
    return latency(prov, model).get("ttft", 0) > SLOW_TTFT


def patience(prov, model):
    """Seconds to wait for this model's first word before another one is asked as well: longer than it usually needs."""
    return min(8.0, max(3.0, 2 * latency(prov, model).get("ttft", 2.0)))


def natkey(s):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s.lower())]


def key_for(prov):
    env = PROVIDERS[prov]["env"]
    return os.environ.get(env, "").strip() if env else ""


def key_hint(prov):
    k = key_for(prov)
    return f"{k[:6]}…{k[-4:]}" if len(k) > 12 else ("set" if k else "")


# ------------------------------------------------------------------ http
def _request(url, payload=None, key="", stream=False):
    # Shared provider networking boundary: offline mode refuses every non-loopback endpoint here,
    # including "local"/custom providers whose URL actually points at a remote host.
    from agx_env.core.net import offline_block_reason
    why = offline_block_reason(url)
    if why:
        raise ProviderError(why)
    data = json.dumps(payload).encode() if payload is not None else None
    # Cloudflare-fronted APIs (Groq among them) answer Python's default
    # User-Agent with 403 "error code: 1010" before looking at the key.
    headers = {"Content-Type": "application/json", "User-Agent": "AGX/1.0",
               "HTTP-Referer": "https://localhost/agx", "X-Title": "AGX"}
    if stream:
        headers["Accept"] = "text/event-stream"
    if key:
        headers["Authorization"] = f"Bearer {key}"
    return urllib.request.Request(url, data=data, headers=headers)


def _http_error(e):
    text = e.read(20000).decode(errors="replace")
    body = text[:300]
    if e.code == 429:
        if "PROMOTION_MODEL_LIMIT_REACHED" in text:      # Kilo: this address has used its requests of the hour
            return RateLimited(f"rate limited: {body}", 1800, daily=True)
        if re.search(r"rate-limited upstream|Provider returned error", text):
            return ProviderError(f"HTTP 429: busy upstream: {body}")      # that model's own host is full, not this provider
        if re.search(r"per[- ]day|\bdaily\b|requests today", text, re.I):
            m = re.search(r'X-RateLimit-Reset"?\s*:\s*"?(\d{13})', text)      # OpenRouter says when, in milliseconds
            left = int(m.group(1)) / 1000 - time.time() if m else 86400 - time.time() % 86400
            return RateLimited(f"rate limited: {body}", int(max(60, min(left, 86400))), daily=True)
        try:
            wait = int(float(e.headers.get("Retry-After") or ""))
        except ValueError:                              # it did not say: free limits are by the minute
            return RateLimited(f"rate limited: {body}", 60, guess=True)
        return RateLimited(f"rate limited: {body}", wait)
    return ProviderError(f"HTTP {e.code}: {body}")


def _nobody_there(url):
    """True when nothing listens at an address on this computer. A closed port answers at once on Linux; Windows takes two
    seconds each time, and one status report asks many times, so it is found out here once, quickly."""
    u = urllib.parse.urlsplit(url)
    if (u.hostname or "") not in ("127.0.0.1", "localhost", "::1"):
        return False
    memo = getattr(_PROBE_SNAPSHOT, "memo", None)
    at = (u.hostname, u.port or (443 if u.scheme == "https" else 80))
    if memo is None or at not in memo:
        try:
            socket.create_connection(at, timeout=0.5).close()
            shut = False
        except OSError:
            shut = True
        if memo is None:
            return shut
        memo[at] = shut
    return memo[at]


def _http(url, payload=None, key="", timeout=180):
    if _nobody_there(url):
        raise ProviderError("unreachable: nothing is listening there")
    try:
        with urllib.request.urlopen(_request(url, payload, key), timeout=timeout) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise _http_error(e)
    except Exception as e:  # timeouts, DNS, refused connections
        raise ProviderError(f"unreachable: {e}")


def _stream_iter(url, payload, key, idle):
    """POST a chat request with stream=True and yield answer text as it arrives.

    The timeout applies to each wait for data, not to the whole reply: a model
    that never starts fails after `idle` seconds, while a long answer that keeps
    arriving is never cut off. Reasoning deltas are dropped. <think> blocks are
    stripped only when the reply is collected (not mid-stream)."""
    started, t0 = False, time.time()
    try:
        with urllib.request.urlopen(_request(url, dict(payload, stream=True), key, True),
                                    timeout=idle) as r:
            if "event-stream" not in r.headers.get("Content-Type", ""):
                yield _text(json.loads(r.read().decode())["choices"][0]["message"]["content"])
                return
            for raw in r:
                # OpenRouter sends ": PROCESSING" keep-alives while a model is
                # queued; they keep the socket busy but are not an answer.
                if not started and time.time() - t0 > idle:
                    raise ProviderError(f"timed out: no answer started in {idle}s")
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                except ValueError:
                    continue
                if chunk.get("error"):
                    err = chunk["error"]
                    code = err.get("code") if isinstance(err, dict) else None
                    raise ProviderError(f"HTTP {code} in stream: {json.dumps(err)[:200]}")
                for ch in chunk.get("choices") or []:
                    delta = ch.get("delta") or {}
                    piece = delta.get("content") or ""
                    started = started or bool(piece) or any(
                        delta.get(k) for k in ("reasoning", "reasoning_content"))
                    if piece:
                        yield piece
    except urllib.error.HTTPError as e:
        raise _http_error(e)
    except ProviderError:
        raise
    except (KeyError, IndexError, TypeError) as e:
        raise ProviderError(f"unexpected reply: {e}")
    except Exception as e:  # timeouts, DNS, refused connections
        raise ProviderError(f"unreachable: {e}")


class Stopped(ProviderError):
    """The caller no longer needs this answer; nothing is wrong with the model."""


def stream_turn(url, payload, key="", quiet=45, limit=400, heard=None, stopped=None):
    """One whole model turn with its tool calls, read while it is being written: a message like the one a plain request
    returns, and the token counts. A model that says nothing for `quiet` seconds has failed. One that goes on writing (or
    thinking aloud) is waited for, up to `limit` seconds. heard() is called at its first word; when stopped() is true the
    connection is closed, which also ends the work at the provider's side."""
    t0, begun, text, think, calls, use = time.time(), False, [], [], {}, {}
    queued = 0                                          # OpenRouter's ": PROCESSING" lines: someone is there, but busy
    try:
        with urllib.request.urlopen(_request(url, dict(payload, stream=True, stream_options={"include_usage": True}), key, True),
                                    timeout=quiet) as r:
            if "event-stream" not in r.headers.get("Content-Type", ""):
                whole = json.loads(r.read().decode())
                if not whole.get("choices"):
                    raise ProviderError(f"no answer: {json.dumps(whole)[:200]}")
                return whole["choices"][0].get("message") or {}, whole.get("usage") or {}
            for raw in r:
                if stopped and stopped():
                    raise Stopped("not needed any more")
                spent = time.time() - t0
                if spent > limit or (not begun and spent > quiet * (3 if queued else 1)):
                    raise ProviderError(f"timed out: {'still writing' if begun else 'no answer started'} after {int(spent)}s")
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    queued += line.startswith(":")
                    continue
                if line[5:].strip() == "[DONE]":
                    break
                try:
                    chunk = json.loads(line[5:])
                except ValueError:
                    continue
                if chunk.get("error"):
                    err = chunk["error"]
                    raise ProviderError(f"HTTP {err.get('code') if isinstance(err, dict) else None} in stream: {json.dumps(err)[:200]}")
                use = chunk.get("usage") or use
                for ch in chunk.get("choices") or []:
                    delta = ch.get("delta") or {}
                    said, thought = delta.get("content") or "", delta.get("reasoning_content") or delta.get("reasoning") or ""
                    text.append(said if isinstance(said, str) else "".join(p.get("text", "") for p in said if isinstance(p, dict)))
                    think.append(thought if isinstance(thought, str) else "")
                    for n, tc in enumerate(delta.get("tool_calls") or []):
                        at = tc.get("index")
                        call = calls.setdefault(n if at is None else at, {"name": "", "arguments": ""})
                        fn = tc.get("function") or {}
                        if fn.get("name") and fn["name"] != call["name"]:      # sent once, in pieces, or again with every piece
                            call["name"] += fn["name"]
                        args = fn.get("arguments")
                        call["arguments"] += args if isinstance(args, str) else json.dumps(args) if args else ""
                    if not begun and (said or thought or delta.get("tool_calls")):
                        begun = True
                        if heard:
                            heard()
    except urllib.error.HTTPError as e:
        raise _http_error(e)
    except ProviderError:
        raise
    except (KeyError, IndexError, TypeError, AttributeError) as e:
        raise ProviderError(f"unexpected reply: {e}")
    except Exception as e:                              # timeouts, DNS, refused and dropped connections
        raise ProviderError(f"unreachable: {e}")
    if not begun:
        raise ProviderError("no answer: the reply was empty")
    return {"content": "".join(text), "reasoning_content": "".join(think),
            "tool_calls": [{"function": calls[k]} for k in sorted(calls)]}, use


def _stream(url, payload, key, idle):
    """Collect a streamed reply into one string (think-blocks stripped)."""
    return _text("".join(_stream_iter(url, payload, key, idle)))


# ------------------------------------------------------------------ ollama
def ollama_up():
    try:
        _http(OLLAMA + "/api/version", timeout=3)
        return True
    except ProviderError:
        return False


_SHOW_CACHE = {}


_PROBE_SNAPSHOT = threading.local()


class _probe_snapshot:
    """Within one status() report, fetch the Ollama inventory once instead of once per
    model and tier check. Scoped to the calling thread and the `with` block, so every
    other caller still sees a live answer."""

    def __enter__(self):
        self._outer = getattr(_PROBE_SNAPSHOT, "memo", None)
        if self._outer is None:
            _PROBE_SNAPSHOT.memo = {}
        return self

    def __exit__(self, *exc):
        if self._outer is None:
            _PROBE_SNAPSHOT.memo = None
        return False


def ollama_model_meta(fetch_show=False):
    """Installed Ollama models as {name: {'caps', 'size_mb', 'params', 'quant', 'context_length'}}."""
    memo = getattr(_PROBE_SNAPSHOT, "memo", None)
    if memo is None:
        return _ollama_model_meta_live(fetch_show)
    key = (_ollama_url(), bool(fetch_show))
    if key not in memo:
        memo[key] = _ollama_model_meta_live(fetch_show)
    return {name: dict(meta) for name, meta in memo[key].items()}


def _ollama_model_meta_live(fetch_show=False):
    base_url = _ollama_url()
    try:
        tags = _http(base_url + "/api/tags", timeout=5).get("models", [])
    except ProviderError:
        return {}
    out = {}
    for m in tags:
        name = m.get("name", "")
        if not name or OLLAMA_DENY.search(name):
            continue
        clean = re.sub(r":latest$", "", name)
        size_bytes = int(m.get("size") or 0)
        ck = (base_url, clean, size_bytes)
        cached = _SHOW_CACHE.get(ck) or {}
        caps = m.get("capabilities")
        ctx_len = cached.get("context_length")
        if caps is None:
            caps = cached.get("caps")
        if caps is None or (fetch_show and ctx_len is None):
            try:
                show = _http(base_url + "/api/show", {"model": name}, timeout=5)
                if caps is None:
                    caps = show.get("capabilities", ["completion"])
                for k, v in (show.get("model_info") or {}).items():
                    if str(k).endswith("context_length") and isinstance(v, (int, float)) and v > 0:
                        ctx_len = int(v)
                        break
            except ProviderError:
                if caps is None:
                    caps = ["completion"]
            _SHOW_CACHE[ck] = {"caps": list(caps or ["completion"]), "context_length": ctx_len}
        if ctx_len is None and clean in ALIASES:
            ctx_len = int(ALIASES[clean].get("ctx") or 0) or None
        details = m.get("details") or {}
        out[clean] = {
            "caps": list(caps or ["completion"]),
            "size_mb": round(size_bytes / (1024 * 1024)) if size_bytes > 0 else 0,
            "params": str(details.get("parameter_size") or ""),
            "quant": str(details.get("quantization_level") or ""),
            "context_length": ctx_len,
        }
    return out


def ollama_models():
    """Installed models as {name: capabilities}, minus the deny list."""
    return {k: list(v.get("caps") or ["completion"]) for k, v in ollama_model_meta().items()}


def ollama_setup(verbose=True):
    """Create the AGX aliases: same weights, a context window agents can use."""
    have = ollama_models()
    made = []
    for alias, spec in ALIASES.items():
        bases, ctx = spec["bases"], spec["ctx"]
        base = next((b for b in bases if re.sub(r":latest$", "", b) in have), None)
        if not base:
            if verbose:
                print(f"  {alias}: skipped, none of {', '.join(bases)} is installed")
            continue
        try:
            _http(OLLAMA + "/api/create",
                  {"model": alias, "from": base, "parameters": {"num_ctx": ctx},
                   "stream": False}, timeout=300)
        except ProviderError:
            # Older servers only accept a Modelfile through the CLI.
            mf = f"FROM {base}\nPARAMETER num_ctx {ctx}\n"
            r = subprocess.run(["ollama", "create", alias, "-f", "-"], input=mf,
                               capture_output=True, text=True)
            if r.returncode != 0:
                if verbose:
                    print(f"  {alias}: failed - {r.stderr.strip()[:200]}")
                continue
        made.append(alias)
        if verbose:
            print(f"  {alias} <- {base}  (context {ctx})")
    return made


# ------------------------------------------------------------------ localai
_LOCALAI_NONCHAT_RE = re.compile(r"(?:whisper|piper|tts|bark|kokoro|coqui|xtts|stable-diffusion|stablediffusion|sdxl|flux|all-minilm|bge-|nomic-embed|bert-embeddings)", re.I)


def localai_up():
    """True if a LocalAI instance responds on LOCALAI (/readyz or /v1/models)."""
    if _nobody_there(LOCALAI):
        return False
    for path in ("/readyz", "/v1/models"):
        try:
            with urllib.request.urlopen(_request(LOCALAI + path, key=key_for("localai")), timeout=2) as r:
                if r.status < 400:
                    return True
        except Exception:
            continue
    return False


def localai_models(include_audio=False):
    """Models served by LocalAI as a list of model IDs."""
    try:
        data = _http(LOCALAI + "/v1/models", key=key_for("localai"), timeout=5).get("data", [])
    except ProviderError:
        return []
    out = []
    for m in data:
        mid = (m.get("id") or "").strip()
        if not mid or OLLAMA_DENY.search(mid):
            continue
        if not include_audio and _LOCALAI_NONCHAT_RE.search(mid):
            continue
        out.append(mid)
    return out


def localai_embeddings(texts, model=""):
    """Request embeddings from LocalAI /v1/embeddings when reachable; else []."""
    if isinstance(texts, str):
        texts = [texts]
    if not texts:
        return []
    m = model or next((mid for mid in localai_models(include_audio=True)
                       if re.search(r"embed|bge|minilm|nomic|bert", mid, re.I)), "")
    if not m:
        return []
    try:
        res = _http(LOCALAI + "/v1/embeddings", {"model": m, "input": list(texts)},
                    key=key_for("localai"), timeout=15)
        rows = sorted(res.get("data") or [], key=lambda d: d.get("index", 0))
        return [r.get("embedding") or [] for r in rows]
    except ProviderError:
        return []


def _is_local_provider(prov, cfg=None):
    """True for strictly local/loopback model backends (never cloud HTTP/CLI providers)."""
    c = cfg if isinstance(cfg, dict) else (PROVIDERS.get(prov) or {})
    if c.get("custom"):
        if c.get("local") or c.get("openai_local"):
            return True
        try:
            from urllib.parse import urlparse
            host = (urlparse(str(c.get("url") or "")).hostname or "").lower()
            return host in ("127.0.0.1", "localhost", "::1")
        except Exception:
            return False
    return bool(c.get("local") or c.get("openai_local")) and not bool(c.get("cli"))


# ------------------------------------------------------------------ catalog
def ready(prov):
    cfg = PROVIDERS[prov]
    if is_offline() and not _is_local_provider(prov, cfg):
        return False
    if cfg.get("custom"):
        if cfg.get("env") and not key_for(prov):
            return False
        if cfg.get("static"):
            return True
        try:
            _http(cfg["url"] + "/models", key=key_for(prov), timeout=2)
            return True
        except ProviderError:
            return False
    if cfg.get("openai_local"):
        return localai_up()
    if cfg.get("local"):
        return ollama_up()
    if cfg.get("cli"):            # driven through the opencode CLI
        return bool(opencode_bin())
    if cfg.get("anon"):           # a free endpoint that takes no key
        return True
    return bool(key_for(prov))


def _can_talk(prov, cfg):
    """Whether this provider is enough to work with: it is set up, and one whose word that is not (a local server, a
    shared free endpoint) really has models."""
    if cfg.get("anon") and not key_for(prov) and (not cfg.get("hourly") or cooling(prov)):
        return False                                # OVH without a key allows a handful of questions
    try:
        return ready(prov) and (not (_is_local_provider(prov, cfg) or cfg.get("hourly")) or bool(models(prov)))
    except ProviderError:
        return False


def guest():
    """True while there is no key, no opencode and no local model, only an endpoint that serves everybody without a key."""
    able = [p for p, cfg in PROVIDERS.items() if _can_talk(p, cfg)]
    return bool(able) and all(PROVIDERS[p].get("hourly") and not key_for(p) for p in able)


def first_steps():
    """What an installation still needs before it can talk, or "" once there is a key, opencode, a local model or an
    endpoint that needs none of them."""
    if any(_can_talk(prov, cfg) for prov, cfg in PROVIDERS.items()):
        return ""
    if is_offline():
        return "AGX is in offline mode and no local model is running: start Ollama, or turn offline mode off."
    rest = [left for left in (cooling(p) for p, cfg in PROVIDERS.items() if cfg.get("anon") and not key_for(p)) if left]
    if rest:
        return (f"The free models that everybody shares are used up on your internet connection for now. They are back in about "
                f"{max(1, round(min(rest) / 60))} min. With a free key of your own you do not have to wait: run `agx key nvidia` "
                "in a terminal, or open Models & keys in the dashboard.")
    return ("AGX has no model it can use right now. Get a free key at build.nvidia.com or console.groq.com, then run `agx key` "
            "in a terminal or open Models & keys in the dashboard. (opencode and Ollama work without a key.)")


LIST_KEEP = 7 * 86400          # an older list is not used while a new one is fetched
_LISTS = {}                    # file name -> (lock of whoever fetches it, when that last began)
_NO_WAIT = threading.local()


class dont_wait:
    """Inside this block a model list that is not there yet is empty, and fetched meanwhile: for status checks."""

    def __enter__(self):
        _NO_WAIT.on = True

    def __exit__(self, *exc):
        _NO_WAIT.on = False


def _model_list(name, fresh, fetch, refresh=False, sig=""):
    """The list of models kept in the state file `name`, fetched again every `fresh` seconds. Nobody waits for that: the
    old list serves until the new one is there. Only without any (or with another `sig`: the keys changed) does the
    caller wait, and callers that ask at the same time share one fetch."""
    lock, began = _LISTS.setdefault(name, (threading.Lock(), 0.0))

    def read():
        c = _load(name, {})
        return (c["ids"], c.get("t", 0)) if c.get("ids") and c.get("sig", "") == sig else (None, 0)

    def get():
        ids = fetch()
        if ids:
            _save(name, {"t": time.time(), "sig": sig, "ids": ids})
        return ids

    def later():
        if time.time() - _LISTS[name][1] < 60 or not lock.acquire(blocking=False):
            return                                  # it is being fetched, or that failed a moment ago
        _LISTS[name] = (lock, time.time())

        def work():
            try:
                get()
            except Exception:
                pass                                # the old list stays; the next caller after a minute tries again
            finally:
                lock.release()
        threading.Thread(target=work, name=f"list {name}", daemon=True).start()

    ids, at = read()
    if not refresh:
        if ids and time.time() - at < LIST_KEEP:
            if time.time() - at > fresh:
                later()
            return ids
        if getattr(_NO_WAIT, "on", False):
            later()
            return ids or []
    asked = time.time()
    with lock:
        ids, at = read()
        return ids if ids and at >= asked else get()


def models(prov, refresh=False):
    """Model ids a provider serves for free right now (kept for six hours)."""
    cfg = PROVIDERS[prov]
    if is_offline() and not _is_local_provider(prov, cfg):
        raise ProviderError(f"offline mode active: cloud provider '{prov}' is disabled")
    if cfg.get("custom"):
        if cfg.get("static"):
            return list(cfg["static"])
    elif cfg.get("openai_local"):
        return localai_models()
    elif cfg.get("local"):
        return list(ollama_models())
    elif cfg.get("cli"):
        return [m.split("/", 1)[1] for m in opencode_models(refresh) if m.startswith("opencode/")]
    elif "static" in cfg:
        return list(cfg["static"])
    return _model_list(f"models-{prov}.json", 6 * 3600, lambda: _fetch_models(prov, cfg), refresh)


def _fetch_models(prov, cfg):
    data = _http(cfg["url"] + "/models", key=key_for(prov), timeout=30).get("data", [])
    ids = []
    for m in data:
        mid = re.sub(r"^models/", "", m.get("id", ""))
        if not mid:
            continue
        if cfg.get("free_only"):
            p = m.get("pricing") or {}
            try:
                if float(p.get("prompt", 1)) or float(p.get("completion", 1)):
                    continue
            except (TypeError, ValueError):
                continue
            # music and picture models cannot chat, and "contributor" ones exist to collect what people send
            if set((m.get("architecture") or {}).get("output_modalities") or ["text"]) != {"text"} or "contributor" in mid:
                continue
        ids.append(mid)
    return ids


def candidates(prov, tier, avail=None):
    """A provider's models for a tier that are not resting, best first."""
    if avail is None:
        try:
            avail = models(prov)
        except ProviderError:
            return []
    cfg = PROVIDERS[prov]
    caps = ollama_models() if (cfg.get("local") and not cfg.get("openai_local") and not cfg.get("custom")) else None
    out = []
    for pat in cfg["tiers"][tier]:
        hits = [m for m in avail if re.search(pat, m, re.I)]
        if caps is not None:
            need = "vision" if tier == "vision" else "completion"
            hits = [m for m in hits if need in caps.get(m, [])]
        hits = [m for m in hits if not resting(prov, m) and m not in out]
        if hits:
            out.append(sorted(hits, key=natkey, reverse=True)[0])
    return out


def resolve(prov, tier, avail=None):
    """The best model of one provider for a tier, or None."""
    c = candidates(prov, tier, avail)
    return c[0] if c else None


def _limit_blocked(prov, model):
    fact = LIMIT_LEARNER.get(f"{prov}/{model}")
    if not fact:
        return None
    if fact.action in ("wait", "wait_long") and (time.time() - fact.updated_at) < fact.cooldown_s:
        return fact.action
    return None


def pick(tier, exclude=(), fast=False):
    """(provider, model) for a tier: first ready provider that can serve it.
    Honors offline mode (`is_offline()`), circuit breakers, LimitLearner cooldowns, VRAM safety (`vram_budget_ok`), and latency."""
    forced_p = os.environ.get("ROUTER_PROVIDER", "").strip().lower()
    forced_m = os.environ.get("ROUTER_MODEL", "").strip()
    if forced_p in PROVIDERS and forced_m and forced_p not in exclude:
        return forced_p, forced_m
    offline = is_offline()
    fallback = (None, None)
    for prov in ORDER[tier]:
        if prov in exclude or (forced_p and prov != forced_p):
            continue
        if offline and not PROVIDERS[prov].get("local"):
            continue
        if not ready(prov) or cooling(prov) or circuit_open(prov):
            continue
        cands = candidates(prov, tier)
        if fast and len(cands) > 1:
            cands = sorted(cands, key=lambda m: (1 if slow(prov, m) else 0, latency(prov, m).get("ttft", 99.0)))
        for m in cands:
            if _limit_blocked(prov, m):
                if not fallback[0]:
                    fallback = (prov, m)
                continue
            if PROVIDERS[prov].get("local") and not vram_budget_ok(m):
                if not fallback[0]:
                    fallback = (prov, m)
                continue
            if not (fast and slow(prov, m)):
                return prov, m
            if not fallback[0]:
                fallback = (prov, m)
            if not fast:
                break
    return fallback


def _where(prov):
    return "on this machine" if PROVIDERS[prov].get("local") else f"via {PROVIDERS[prov]['label']}"


def recommend(task, exclude=()):
    """The model to use for a kind of work, as (provider, model, reason).

    Matches the task's preferred model names across every ready provider in
    order, skipping resting models and open circuits, and falls back to the task's
    tier when nothing matches. reason is a short sentence for the person."""
    spec = RECOMMEND.get(task)
    if not spec:
        return None, None, ""
    offline = is_offline()
    tier = spec["tier"]
    order = spec.get("order") or ORDER[tier]
    for prov in order:
        if prov in exclude or prov not in PROVIDERS or (offline and not PROVIDERS[prov].get("local")):
            continue
        if not ready(prov) or cooling(prov) or circuit_open(prov):
            continue
        try:
            avail = models(prov)
        except ProviderError:
            continue
        cfg = PROVIDERS[prov]
        caps = ollama_models() if (cfg.get("local") and not cfg.get("openai_local") and not cfg.get("custom")) else None
        need = "vision" if tier == "vision" else "completion"
        for pat in spec["prefer"]:
            hits = [m for m in avail if re.search(pat, m, re.I)
                    and not resting(prov, m)
                    and (caps is None or need in caps.get(m, []))
                    and (not cfg.get("local") or vram_budget_ok(m))
                    and (task == "reason" or not slow(prov, m))]
            if hits:
                model = sorted(hits, key=natkey, reverse=True)[0]
                return prov, model, f"{spec['blurb']}. Runs {_where(prov)}."
    prov, model = pick(tier, exclude=exclude, fast=task != "reason")
    if not prov:
        return None, None, f"No model is free for {spec['label'].lower()} right now."
    return prov, model, f"{spec['blurb']}. Runs {_where(prov)}."


def model_profile(prov, model):
    """Return observed/verified capabilities, VRAM fit, context window (if known), latency, and usage.
    Never fabricates context lengths, pricing, or capabilities that were not observed."""
    cfg = PROVIDERS.get(prov) or {}
    clean = re.sub(r":latest$", "", str(model or ""))
    local = bool(cfg.get("local"))
    caps = ["completion"]
    size_mb = None
    ctx = None
    if local and not cfg.get("openai_local") and not cfg.get("custom"):
        meta = ollama_model_meta().get(clean)
        if meta:
            caps = list(meta.get("caps") or ["completion"])
            size_mb = meta.get("size_mb") or None
            ctx = meta.get("context_length")
    else:
        for pat in (cfg.get("tiers") or {}).get("vision", []):
            if re.search(pat, model or "", re.I):
                if "vision" not in caps:
                    caps.append("vision")
                break
    lat = latency(prov, model) or {}
    bm = (usage_summary().get("by_model") or {}).get(f"{prov}/{model}") or {}
    return {
        "provider": prov,
        "model": model,
        "local": local,
        "capabilities": caps,
        "size_mb": size_mb,
        "context_length": ctx,
        "vram_ok": vram_budget_ok(model) if local else True,
        "ttft_s": lat.get("ttft"),
        "slow": slow(prov, model),
        "resting": resting(prov, model),
        "requests": int(bm.get("requests", 0)),
        "errors": int(bm.get("errors", 0)),
        "last_latency_s": bm.get("last_latency_s"),
        "cost_usd": 0.0 if local else bm.get("cost_usd"),
    }


_TASK_ALIASES = {
    "coding": "code", "debug": "code", "debugging": "code", "code_review": "code",
    "reasoning": "reason", "research": "reason", "analysis": "reason", "architecture": "reason",
    "security": "cyber", "ctf": "cyber", "forensics": "cyber", "osint": "cyber", "linux_admin": "cyber",
    "docs": "write", "documentation": "write", "writing": "write",
    "fast": "quick", "simple": "quick", "general": "quick",
    "image": "vision", "vision": "vision",
}


def pick_for_task(task="general", prompt_chars=0, need_vision=False, agent_role=None, exclude=(), fast=None):
    """Intelligent model selector weighing agent preferences, vision/context needs, VRAM, latency, LimitLearner, and circuit health.
    Returns (provider, model, reason)."""
    if agent_role:
        pref = agent_model(agent_role) or {}
        if pref.get("provider") and pref.get("model"):
            p, m = pref["provider"], pref["model"]
            if p not in exclude and p in PROVIDERS and (not is_offline() or PROVIDERS[p].get("local")):
                if ready(p) and not cooling(p) and not circuit_open(p) and not resting(p, m) and not _limit_blocked(p, m):
                    if not PROVIDERS[p].get("local") or vram_budget_ok(m):
                        return p, m, f"Configured preference for agent '{agent_role}' ({_where(p)})."
        if pref.get("profile"):
            task = pref["profile"]

    norm = _TASK_ALIASES.get(str(task or "").strip().lower(), str(task or "quick").strip().lower())
    if need_vision:
        norm = "vision"

    # Estimate required context tokens conservatively (~3 chars/token)
    need_tokens = max(0, int(prompt_chars or 0) // 3)
    if norm in RECOMMEND:
        p, m, reason = recommend(norm, exclude=exclude)
        if p and m:
            if _limit_blocked(p, m):
                p2, m2 = pick("small" if norm in ("quick", "chat", "general") else "big", exclude=tuple(set(exclude) | {p}), fast=bool(fast))
                if p2 and m2 and not _limit_blocked(p2, m2):
                    return p2, m2, f"Rerouted around LimitLearner cooldown on {p}/{m} ({_where(p2)})."
            if PROVIDERS[p].get("local") and not vram_budget_ok(m):
                # Prefer a fitting local/small model over spilling 18GB+ into system RAM
                p2, m2 = pick("small", exclude=exclude, fast=True)
                if p2 and m2 and (not PROVIDERS[p2].get("local") or vram_budget_ok(m2)):
                    return p2, m2, f"Selected fitting model under 8GB VRAM budget ({_where(p2)})."
            prof = model_profile(p, m)
            fact = LIMIT_LEARNER.get(f"{p}/{m}")
            ctx_too_small = (need_tokens > 0 and prof.get("context_length") and prof["context_length"] < need_tokens)
            if ctx_too_small or (fact and fact.action == "shrink" and need_tokens > 4000):
                # Try cloud/big tier when local alias context window or learned limit is exceeded
                p2, m2 = pick("big", exclude=tuple(set(exclude) | {p}), fast=bool(fast))
                if p2 and m2:
                    return p2, m2, f"Escalated context window for ~{need_tokens} tokens ({_where(p2)})."
            return p, m, reason

    tier = "vision" if need_vision else ("big" if (norm in ("reason", "code", "cyber", "write") or need_tokens > 12000) else "small")
    use_fast = (tier == "small") if fast is None else bool(fast)
    p, m = pick(tier, exclude=exclude, fast=use_fast)
    if p and PROVIDERS[p].get("local") and not vram_budget_ok(m) and tier != "small":
        p2, m2 = pick("small", exclude=exclude, fast=True)
        if p2 and (not PROVIDERS[p2].get("local") or vram_budget_ok(m2)):
            return p2, m2, f"Downgraded tier to fit 8GB VRAM budget ({_where(p2)})."
    if not p and tier == "big":
        p, m = pick("small", exclude=exclude, fast=True)
    if not p:
        return None, None, f"No healthy model available for task '{norm}'."
    return p, m, f"Selected {p}/{m} for {norm} ({_where(p)})."


# ------------------------------------------------------------------ calls
def _text(content):
    if isinstance(content, list):
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    content, out, at = content or "", [], 0
    while True:                      # by hand: as a regular expression it took seconds on many openings without an end
        a = content.find("<think>", at)
        b = content.find("</think>", a) if a >= 0 else -1
        if b < 0:
            return "".join([*out, content[at:]]).strip()
        out.append(content[at:a])
        at = b + len("</think>")
        while content[at:at + 1].isspace():
            at += 1


def _ollama_chat(model, messages, temperature, timeout):
    # The native API lets each request set its context window; the
    # OpenAI-compatible one is stuck at the server default of 4096 tokens.
    msgs = []
    for m in messages:
        c = m["content"]
        if isinstance(c, list):
            mm = {"role": m["role"],
                  "content": "".join(p.get("text", "") for p in c if p.get("type") == "text")}
            imgs = [p["image_url"]["url"].split(",", 1)[-1]
                    for p in c if p.get("type") == "image_url"]
            if imgs:
                mm["images"] = imgs
            msgs.append(mm)
        else:
            msgs.append({"role": m["role"], "content": c})
    r = _http(OLLAMA + "/api/chat",
              {"model": model, "messages": msgs, "stream": False,
               "options": {"temperature": temperature, "num_ctx": 16384}},
              timeout=timeout)
    return _text((r.get("message") or {}).get("content"))


def _msg_chars(messages):
    total = 0
    for m in messages or []:
        c = m.get("content")
        total += len(c) if isinstance(c, str) else len(json.dumps(c or ""))
    return total


def call(prov, model, messages, temperature=0.2, timeout=None):
    """One chat call with usage/latency telemetry, circuit breaker protection, and intelligent failure cooling."""
    cfg = PROVIDERS[prov]
    if is_offline() and not _is_local_provider(prov, cfg):
        raise ProviderError(f"offline mode active: cloud provider '{prov}' is disabled")
    if cfg.get("cli"):
        return _text("".join(call_stream(prov, model, messages, temperature, timeout)))
    cb = provider_breaker(prov)
    try:
        cb.allow()
    except Exception as e:
        raise ProviderError(str(e))
    t0 = time.time()
    p_toks = max(1, _msg_chars(messages) // 4)
    try:
        if cfg.get("local") and not cfg.get("openai_local") and not cfg.get("custom"):
            out = _ollama_chat(model, messages, temperature, timeout or 900)
        else:
            t = timeout or (900 if (cfg.get("openai_local") or cfg.get("custom")) else 90)
            out = _stream(cfg["url"] + "/chat/completions",
                          {"model": model, "messages": messages, "temperature": temperature},
                          key_for(prov), t)
        cb.record_success()
        record_usage(prov, model, p_toks, max(1, len(out) // 4), cost_usd=0.0 if cfg.get("local") else None,
                     latency_s=time.time() - t0, ok=True)
        return out
    except RateLimited as e:
        record_usage(prov, model, p_toks, 0, latency_s=time.time() - t0, ok=False)
        if "Provider returned error" in str(e) or "HTTP 429 in stream" in str(e):
            rest_model(prov, model, BUSY_REST)
            raise ProviderError(f"model busy upstream: {str(e)[:160]}")
        cb.record_failure()
        raise
    except ProviderError as e:
        record_usage(prov, model, p_toks, 0, latency_s=time.time() - t0, ok=False)
        rest_after(prov, model, e)
        if re.search(r"timed out|HTTP 5\d\d\b|unreachable|HTTP 40[12]\b|connection|refused", str(e), re.I) \
                or (re.search(r"HTTP 403\b", str(e)) and model not in str(e)):
            cb.record_failure()
        raise


def _ollama_stream_iter(model, messages, temperature, timeout):
    """Yield text as a local Ollama model generates it (native streaming API)."""
    msgs = []
    for m in messages:
        c = m["content"]
        if isinstance(c, list):
            mm = {"role": m["role"],
                  "content": "".join(p.get("text", "") for p in c if p.get("type") == "text")}
            imgs = [p["image_url"]["url"].split(",", 1)[-1]
                    for p in c if p.get("type") == "image_url"]
            if imgs:
                mm["images"] = imgs
            msgs.append(mm)
        else:
            msgs.append({"role": m["role"], "content": c})
    body = {"model": model, "messages": msgs, "stream": True,
            "options": {"temperature": temperature, "num_ctx": 16384}}
    try:
        with urllib.request.urlopen(_request(OLLAMA + "/api/chat", body), timeout=timeout) as r:
            for raw in r:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    d = json.loads(raw)
                except ValueError:
                    continue
                piece = (d.get("message") or {}).get("content") or ""
                if piece:
                    yield piece
                if d.get("done"):
                    break
    except urllib.error.HTTPError as e:
        raise _http_error(e)
    except Exception as e:
        raise ProviderError(f"unreachable: {e}")


def call_stream(prov, model, messages, temperature=0.2, timeout=None):
    """Yield a reply token by token, resting the model on failure, updating breaker & recording usage."""
    cfg = PROVIDERS[prov]
    if is_offline() and not _is_local_provider(prov, cfg):
        raise ProviderError(f"offline mode active: cloud provider '{prov}' is disabled")
    cb = provider_breaker(prov)
    try:
        cb.allow()
    except Exception as e:
        raise ProviderError(str(e))
    t0 = time.time()
    p_toks = max(1, _msg_chars(messages) // 4)
    out_chars = 0
    completed = False
    try:
        if cfg.get("local") and not cfg.get("openai_local") and not cfg.get("custom"):
            it = _ollama_stream_iter(model, messages, temperature, timeout or 900)
        elif cfg.get("cli"):
            it = _opencode_stream_iter(model, messages, max(timeout or 0, 240))
        else:
            t = timeout or (900 if (cfg.get("openai_local") or cfg.get("custom")) else 90)
            it = _stream_iter(cfg["url"] + "/chat/completions",
                              {"model": model, "messages": messages,
                               "temperature": temperature}, key_for(prov), t)
        for piece in it:
            out_chars += len(piece or "")
            yield piece
        cb.record_success()
        completed = True
        record_usage(prov, model, p_toks, max(1, out_chars // 4),
                     cost_usd=0.0 if cfg.get("local") else None,
                     latency_s=time.time() - t0, ok=True)
    except RateLimited as e:
        completed = True
        record_usage(prov, model, p_toks, max(0, out_chars // 4), latency_s=time.time() - t0, ok=False)
        LIMIT_LEARNER.record_error(f"{prov}/{model}", str(e))
        if "Provider returned error" in str(e) or "HTTP 429 in stream" in str(e):
            rest_model(prov, model, BUSY_REST)
            raise ProviderError(f"model busy upstream: {str(e)[:160]}")
        cb.record_failure()
        raise
    except ProviderError as e:
        completed = True
        record_usage(prov, model, p_toks, max(0, out_chars // 4), latency_s=time.time() - t0, ok=False)
        LIMIT_LEARNER.record_error(f"{prov}/{model}", str(e))
        rest_after(prov, model, e)
        if re.search(r"timed out|HTTP 5\d\d\b|unreachable|HTTP 40[12]\b|connection|refused", str(e), re.I) \
                or (re.search(r"HTTP 403\b", str(e)) and model not in str(e)):
            cb.record_failure()
        raise
    finally:
        if not completed and hasattr(cb, "abort_probe"):
            cb.abort_probe()


FIRST_WORD = 45        # seconds an interactive chat waits for a model to start
RACE = 3               # models asked at the same time for one answer, at most
_LOST = {}             # (provider, model) -> answers in a row that another model gave first


def lost_race(prov, model):
    """Another model answered before this one said a word. Once is bad luck; from the second time in a row it rests like
    a model that failed, or every message would begin with a wait for it."""
    n = _LOST[prov, model] = _LOST.get((prov, model), 0) + 1
    if n > 1:
        rest_model(prov, model, min(STUCK_REST, HICCUP_REST * 4 ** (n - 2)))


def chat_stream(messages, tier="small", prefer=None, temperature=0.2):
    """Stream a reply from the best free model. Yields ('model', 'prov/model')
    once the answer starts, then ('delta', text) pieces, then ('done', '') or
    ('error', message).

    A model that is silent for longer than it usually needs gets company: the
    next one is asked as well, and whoever speaks first gives the answer. One
    that fails falls through to the next; once text has started, an error ends
    the stream. A model the user named (prefer) is waited for alone, and
    ('note', text) says so when another one had to answer for it."""
    seq, tried, errors, asked = [], [], [], []            # asked: (provider, model, when)
    note = ""
    if prefer and prefer[0] in PROVIDERS and ready(prefer[0]):
        seq.append(tuple(prefer))
    q, won, running = queue.Queue(), {"i": None}, set()

    def pump(i, prov, model):
        limit = None if _is_local_provider(prov, PROVIDERS.get(prov)) else FIRST_WORD
        try:
            for piece in call_stream(prov, model, messages, temperature, limit):
                if won["i"] not in (None, i):
                    return                                 # too late: leaving the loop hangs up
                q.put((i, "piece", piece))
            q.put((i, "end", None))
        except Exception as e:
            q.put((i, "raise", e))

    def ask():
        if len(asked) >= 8:
            return False
        if seq:
            prov, model = seq.pop(0)
        else:
            prov, model = pick(tier, exclude=tried, fast=True)
            if not prov:
                return False
            tried.append(prov)
        asked.append((prov, model, time.time()))
        running.add(len(asked) - 1)
        threading.Thread(target=pump, args=(len(asked) - 1, prov, model), name="chat-model", daemon=True).start()
        return True

    more = ask()
    try:
        while running:
            prov, model, t0 = asked[-1]
            company = won["i"] is None and more and len(running) < RACE and (prov, model) != tuple(prefer or ())
            try:
                i, kind, val = q.get(timeout=max(0.05, t0 + patience(prov, model) - time.time()) if company else None)
            except queue.Empty:
                more = ask()
                continue
            prov, model, t0 = asked[i]
            if won["i"] is None:
                if kind == "piece":
                    won["i"] = i
                    note_latency(prov, model, time.time() - t0)
                    for j in running - {i}:
                        if asked[j][2] < t0:                # it was asked earlier and still has nothing to say
                            lost_race(*asked[j][:2])
                    yield "model", f"{prov}/{model}"
                    if note:
                        yield "note", note
                    yield "delta", val
                    continue
                running.discard(i)
                if (prov, model) == tuple(prefer or ()):
                    note = f"{model} could not answer ({short_error(val or 'it sent nothing')}), so another model did."
                if kind == "end":
                    # Streamed nothing (a model that hung or sent only reasoning): rest
                    # it so the next pick lands on a different model, not this one again.
                    rest_after(prov, model, "empty")
                    errors.append(f"{prov}/{model}: empty")
                elif isinstance(val, RateLimited):
                    cool_after(prov, val)
                    errors.append(f"{prov}: rate limited")
                else:
                    if "timed out" in str(val):
                        note_latency(prov, model, max(FIRST_WORD, time.time() - t0))
                    errors.append(f"{prov}/{model}: {str(val)[:100]}")
                    if re.search(r"HTTP 40[123]\b", str(val)):
                        cool(prov, 3600)
                if not running:
                    more = ask()
            elif i != won["i"]:
                continue
            elif kind == "piece":
                yield "delta", val
            elif kind == "end":
                yield "done", ""
                return
            else:                                          # already streaming: stop here
                yield "error", f"the reply was cut off: {str(val)[:120]}"
                return
    finally:
        won["i"] = -1                                      # whoever still talks stops at its next word
    yield "error", first_steps() or "no model could answer (" + ("; ".join(errors[-3:]) or "none free") + ")"


def chat(messages, tier="small", temperature=0.2):
    """Run a chat on the best free model for the tier. A model that fails to
    answer rests and the same provider's next model is tried; a provider that
    is rate limited, rejects the key or is down is skipped for the next one.
    Returns (text, "provider/model")."""
    tried, errors, strikes = [], [], {}
    for _ in range(12):
        prov, model = pick(tier, exclude=tried)
        if not prov:
            break
        try:
            return call(prov, model, messages, temperature), f"{prov}/{model}"
        except RateLimited as e:
            cool_after(prov, e)
            errors.append(f"{prov}: rate limited")
            tried.append(prov)
        except ProviderError as e:
            errors.append(f"{prov}/{model}: {str(e)[:120]}")
            if resting(prov, model):
                continue                  # this model only: try the provider's next one
            if re.search(r"HTTP 40[123]\b", str(e)):
                cool(prov, 3600)          # rejected key or no credit: rest an hour
                tried.append(prov)
            else:
                # A dropped connection is retried once before the provider
                # is given up on for this call.
                strikes[prov] = strikes.get(prov, 0) + 1
                if strikes[prov] > 1:
                    tried.append(prov)
    detail = "; ".join(errors) or "no provider is configured for this tier"
    raise ProviderError(f"no {tier} model available ({detail})")


# ------------------------------------------------------------------ opencode
def opencode_bin():
    for p in (os.environ.get("OPENCODE_BIN", ""),
              os.path.expanduser("~/.opencode/bin/opencode")):
        if p and os.access(p, os.X_OK):
            return p
    from shutil import which
    return which("opencode") or ""


def opencode_models(refresh=False):
    """Models the opencode CLI can use with the keys present (kept for 10 minutes,
    and fetched anew whenever the keys or the generated config change)."""
    exe = opencode_bin()
    if not exe:
        return []
    cfg = opencode_config()
    sig = (",".join(sorted(p for p in PROVIDERS if key_for(p)))
           + f":{int(os.path.getmtime(cfg))}")

    def fetch():
        try:
            out = subprocess.run([exe, "models"], capture_output=True, text=True, timeout=90, stdin=subprocess.DEVNULL,
                                 env=dict(os.environ, OPENCODE_CONFIG=cfg)).stdout
        except (OSError, subprocess.TimeoutExpired):
            return _load("opencode-models.json", {}).get("ids", [])
        return [l.strip() for l in out.splitlines() if re.match(r"^[\w.-]+/\S+$", l.strip())]
    return _model_list("opencode-models.json", 600, fetch, refresh, sig)


OC_BOX = os.path.join(STATE, "opencode-chat")   # the empty folder chat replies run in
# Zen refuses a request whose agent has lost a tool, so bash stays listed but
# may only run `pwd`; reads stop at the folder. Verified: `cat /etc/hostname`
# and reading it directly are both blocked.
OC_DENY = dict({k: "deny" for k in ("edit", "webfetch", "websearch", "task", "question",
                                    "external_directory", "todowrite", "skill", "lsp")},
               bash={"*": "deny", "pwd": "allow"})


def opencode_chat_config():
    """Config for chat replies through opencode, and its path.

    Zen's free tier refuses custom agents, so the reply comes from OpenCode's
    own plan agent with every tool that could reach past the empty chat folder
    denied: it can only read what was attached."""
    cfg = {"$schema": "https://opencode.ai/config.json", "autoupdate": False,
           "share": "disabled", "permission": OC_DENY,
           "agent": {"plan": {"permission": OC_DENY}}}
    path = _state("opencode-chat.json")
    new = json.dumps(cfg, indent=2)
    try:
        with open(path, encoding="utf-8") as cf:
            same = cf.read() == new
    except OSError:
        same = False
    if not same:
        tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"   # parallel chats
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(new)
        os.replace(tmp, path)
    return path


def _oc_prompt(messages):
    """Fold a chat into the one message `opencode run` takes, and pull the
    images of the last turn out as (mime, bytes) for -f attachments."""
    def split(content):
        if not isinstance(content, list):
            return str(content or ""), []
        text = "".join(p.get("text", "") for p in content if p.get("type") == "text")
        imgs = []
        for p in content:
            m = re.match(r"^data:(image/[\w.+-]+);base64,(.*)$",
                         ((p.get("image_url") or {}).get("url") or "") if p.get("type") == "image_url" else "",
                         re.S)
            if m:
                imgs.append((m.group(1), base64.b64decode(m.group(2))))
        return text, imgs
    system = [split(m["content"])[0] for m in messages if m["role"] == "system"]
    turns = [m for m in messages if m["role"] in ("user", "assistant")]
    last, images = split(turns[-1]["content"]) if turns else ("", [])
    out = ["Answer the user's message below directly, in Markdown. Do not run tools or "
           "look for files: this folder is empty and nothing in it is relevant"
           + (", apart from the attached image." if images else ".")]
    if system:
        out.append("Instructions: " + " ".join(s for s in system if s))
    if len(turns) > 1:
        out.append("Conversation so far:\n" + "\n\n".join(
            f"{'User' if m['role'] == 'user' else 'Assistant'}: {split(m['content'])[0]}"
            for m in turns[:-1]))
    out.append("User's message:\n" + (last or "Describe the attached image."))
    return "\n\n".join(out)[-100000:], images


def _opencode_stream_iter(model, messages, timeout):
    """Yield a reply from one of OpenCode Zen's free models.

    opencode prints one JSON event per line; a text part arrives whole, so the
    reply comes in one or a few pieces rather than token by token."""
    import shutil, signal, tempfile, uuid
    exe = opencode_bin()
    if not exe:
        raise ProviderError("opencode is not installed")
    os.makedirs(OC_BOX, exist_ok=True)
    box = tempfile.mkdtemp(prefix="chat-", dir=OC_BOX)     # one empty folder per reply
    prompt, images = _oc_prompt(messages)
    files = []
    for mime, raw in images:
        f = os.path.join(box, f"attached-{uuid.uuid4().hex[:8]}.{mime.split('/')[1].replace('jpeg', 'jpg')}")
        with open(f, "wb") as fh:
            fh.write(raw)
        files.append(f)
    cmd = [exe, "run", "--agent", "plan", "--format", "json", "-m", f"opencode/{model}",
           "--title", "AGX chat"]
    for f in files:
        cmd += ["-f", f]
    cmd += ["--", prompt]
    err = tempfile.TemporaryFile()
    from agx_env.platforms.process import kill_tree, popen_kwargs
    proc = subprocess.Popen(cmd, cwd=box, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=err, text=True,
                            env=dict(os.environ, OPENCODE_CONFIG=opencode_chat_config()),
                            **popen_kwargs(hide_window=True, new_group=True))

    def kill():                       # the whole process tree: opencode starts helpers
        kill_tree(proc, timeout=2.0)
    killer = threading.Timer(timeout, kill)
    killer.start()
    sent = 0
    try:
        for line in proc.stdout:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("type") == "text":
                piece = (ev.get("part") or {}).get("text") or ""
                if piece:
                    yield ("\n\n" if sent else "") + piece
                    sent += 1
            elif ev.get("type") == "error":
                e = ev.get("error") or {}
                data = e.get("data") or {}
                code = data.get("statusCode") or 0
                msg = str(data.get("message") or e.get("name") or "opencode error")[:200]
                if code == 429:
                    raise RateLimited(f"rate limited: {msg}", 300)
                raise ProviderError(f"HTTP {code}: {model}: {msg}" if code else msg)
        proc.wait(timeout=10)
        if not killer.is_alive() and not sent:
            raise ProviderError(f"timed out: opencode gave no answer in {timeout}s")
        if proc.returncode and not sent:
            err.seek(0)
            tail = err.read().decode(errors="replace").strip().splitlines()[-1:] or [""]
            raise ProviderError(f"opencode exited {proc.returncode}: {tail[0][:160]}")
    finally:
        killer.cancel()
        if proc.poll() is None:
            kill()
        err.close()
        shutil.rmtree(box, ignore_errors=True)


def settings():
    try:
        with open(SETTINGS, encoding="utf-8") as sf:
            return json.load(sf)
    except (OSError, ValueError):
        return {}


def opencode_pick():
    """The dashboard's choice if it is still available, else the best one."""
    avail = opencode_models()
    chosen = (settings().get("model_opencode") or "").strip()
    if chosen and chosen in avail:
        return chosen
    if chosen and avail:
        print(f"model_opencode '{chosen}' is not available, choosing one",
              file=sys.stderr)
    for pat in OPENCODE_PREFS:
        hits = [m for m in avail if re.search(pat, m)]
        if hits:
            return sorted(hits, key=natkey, reverse=True)[0]
    return ""


def opencode_config():
    """Write the opencode worker's config and return its path.

    Permissions come from opencode.base.json (destructive commands are denied
    even under --auto). The Ollama provider lists only the agent aliases: plain
    models would run with a truncated 4096-token context.
    """
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "opencode.base.json"), encoding="utf-8") as bf:
            cfg = json.load(bf)
    except (OSError, ValueError):
        cfg = {"$schema": "https://opencode.ai/config.json"}
    have = ollama_models() if ollama_up() else {}
    local = {a: {"name": f"{a} (local)", "limit": {"context": s["ctx"], "output": 8192}}
             for a, s in ALIASES.items()
             if s["agent"] and a in have and "tools" in have[a]}
    if local:
        cfg.setdefault("provider", {})["ollama"] = {
            "npm": "@ai-sdk/openai-compatible",
            "name": "Ollama (local)",
            "options": {"baseURL": OLLAMA + "/v1"},
            "models": local,
        }
    path = _state("opencode.json")
    new = json.dumps(cfg, indent=2)
    try:
        with open(path, encoding="utf-8") as pf:
            same = pf.read() == new
    except OSError:
        same = False
    if not same:
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            f.write(new)
        os.replace(path + ".tmp", path)
    return path


# ------------------------------------------------------------------ hardware / profiles / custom / usage
_GPU_CACHE = {"at": 0.0, "data": None}
_GPU_LOCK = threading.Lock()
_VRAM_ALLOCATIONS = {}
_USAGE_LOCK = threading.Lock()

PROFILES = {
    "balanced": {"label": "Balanced", "tier": "big", "task": "", "max_local_b": 14},
    "fast": {"label": "Fast / Low-latency", "tier": "small", "task": "quick", "max_local_b": 9},
    "coding": {"label": "Coding", "tier": "big", "task": "code", "max_local_b": 14},
    "reasoning": {"label": "Reasoning", "tier": "big", "task": "reason", "max_local_b": 14},
    "vision": {"label": "Vision", "tier": "vision", "task": "vision", "max_local_b": 12},
    "local": {"label": "Local First", "tier": "big", "task": "cyber", "local_only": True, "max_local_b": 14},
    "low_vram": {"label": "Low VRAM (<=8GB safe)", "tier": "small", "task": "quick", "local_only": True, "max_local_b": 8},
}


def gpu_reserve_mb():
    """Configured GPU VRAM headroom (MiB) reserved to prevent OOM on RTX 3070 Ti 8GB systems."""
    raw = os.environ.get("AGX_GPU_RESERVE_MB", "").strip()
    if raw:
        try:
            return max(256, int(raw))
        except ValueError:
            pass
    try:
        return max(256, int((settings() or {}).get("gpu_reserve_mb", 768)))
    except (TypeError, ValueError):
        return 768


def gpu_stats(ttl=5.0):
    """Inspect NVIDIA GPU VRAM/utilization/temp (Windows & Linux safe) with thread-safe TTL cache."""
    now = time.time()
    with _GPU_LOCK:
        if ttl > 0 and (now - _GPU_CACHE["at"]) < ttl and _GPU_CACHE["data"] is not None:
            info = dict(_GPU_CACHE["data"])
            info["reserve_mb"] = gpu_reserve_mb()
            info["tracked_voice_mb"] = sum(
                int(v.get("est_mb") or 0) for v in _VRAM_ALLOCATIONS.values() if v.get("device") == "cuda"
            )
            return info
    raw_info = _plat_gpu.gpu_stats()
    if not raw_info:
        return None
    info = dict(raw_info)
    with _GPU_LOCK:
        _GPU_CACHE["at"] = time.time()
        _GPU_CACHE["data"] = dict(info)
        info["reserve_mb"] = gpu_reserve_mb()
        info["tracked_voice_mb"] = sum(
            int(v.get("est_mb") or 0) for v in _VRAM_ALLOCATIONS.values() if v.get("device") == "cuda"
        )
    return info


def register_vram_allocation(component, model, est_mb, device="cuda", unload_cb=None):
    """Track an active local resident model (e.g., voice_stt, voice_tts) under central GPU governance."""
    comp = str(component or "").strip()
    if not comp:
        return {}
    rec = {
        "component": comp,
        "model": str(model or ""),
        "est_mb": max(0, int(est_mb or 0)),
        "device": str(device or "cpu"),
        "unload_cb": unload_cb,
        "last_used": time.time(),
    }
    with _GPU_LOCK:
        _VRAM_ALLOCATIONS[comp] = rec
        _GPU_CACHE["at"] = 0.0
    return {k: v for k, v in rec.items() if k != "unload_cb"}


def release_vram_allocation(component):
    """Remove a tracked local model allocation and invalidate cached GPU free memory."""
    comp = str(component or "").strip()
    with _GPU_LOCK:
        removed = _VRAM_ALLOCATIONS.pop(comp, None)
        _GPU_CACHE["at"] = 0.0
    return removed is not None


def vram_allocations():
    """Return active non-Ollama + Ollama VRAM allocations without exposing callbacks."""
    with _GPU_LOCK:
        local_rows = {
            k: {
                "component": v["component"],
                "model": v["model"],
                "est_mb": v["est_mb"],
                "device": v["device"],
                "last_used": v["last_used"],
            }
            for k, v in _VRAM_ALLOCATIONS.items()
        }
    return {"components": local_rows, "ollama": ollama_loaded()}


def unload_ollama_model(model_name, wait_timeout=2.5):
    """Ask Ollama to unload a loaded model cleanly (keep_alive=0) and poll briefly for VRAM release."""
    clean = str(model_name or "").strip()
    if not clean:
        return False
    try:
        _http(OLLAMA + "/api/generate", {"model": clean, "keep_alive": 0, "stream": False}, timeout=5)
        deadline = time.monotonic() + max(0.0, float(wait_timeout or 0.0))
        while time.monotonic() < deadline:
            loaded = ollama_loaded()
            if not any(str(m.get("name") or "").strip() == clean for m in (loaded or [])):
                break
            time.sleep(0.2)
        with _GPU_LOCK:
            _GPU_CACHE["at"] = 0.0
        return True
    except ProviderError:
        return False


def ensure_vram_headroom(need_mb, exclude_components=(), allow_unload_ollama=True):
    """Verify or free sufficient RTX 3070 Ti VRAM before loading a CUDA component; recommend CPU fallback if tight."""
    need = max(0, int(need_mb or 0))
    reserve = gpu_reserve_mb()
    excl = set(exclude_components or ())
    gpu = gpu_stats(ttl=0)
    if not gpu:
        return {
            "ok": False, "gpu_present": False, "device_recommendation": "cpu",
            "free_mb": 0, "need_mb": need, "reserve_mb": reserve, "unloaded": [],
            "reason": "no NVIDIA GPU telemetry available",
        }
    total_mb = int(gpu.get("vram_total_mb") or 0)
    max_cap_env = os.environ.get("AGX_GPU_MAX_MB", "").strip()
    max_cap_mb = int(max_cap_env) if max_cap_env.isdigit() and int(max_cap_env) > 0 else 0

    def _effective_free(g):
        free = int((g or {}).get("vram_free_mb") or 0)
        if max_cap_mb > 0:
            free = min(free, max(0, max_cap_mb - int((g or {}).get("vram_used_mb") or 0)))
        return free

    effective_free = _effective_free(gpu)

    unloaded = []
    if effective_free < (need + reserve):
        # 1. Evict least-recently-used non-excluded resident voice components first
        with _GPU_LOCK:
            victims = sorted(
                (v for k, v in _VRAM_ALLOCATIONS.items() if k not in excl and v.get("device") == "cuda" and callable(v.get("unload_cb"))),
                key=lambda x: x.get("last_used", 0),
            )
        for v in victims:
            try:
                v["unload_cb"]()
                unloaded.append(f"{v['component']}:{v['model']}")
            except Exception:
                pass
            release_vram_allocation(v["component"])
            gpu = gpu_stats(ttl=0) or gpu
            effective_free = _effective_free(gpu)
            if effective_free >= (need + reserve):
                break

    if effective_free < (need + reserve) and allow_unload_ollama:
        # 2. Evict currently resident Ollama weights cleanly (Ollama reloads on next demand)
        for om in ollama_loaded():
            if unload_ollama_model(om["name"]):
                unloaded.append(f"ollama:{om['name']}")
                time.sleep(0.15)
                gpu = gpu_stats(ttl=0) or gpu
                effective_free = _effective_free(gpu)
                if effective_free >= (need + reserve):
                    break

    fits = (effective_free >= (need + reserve)) if total_mb > 0 else False
    return {
        "ok": fits,
        "gpu_present": True,
        "device_recommendation": "cuda" if fits else "cpu",
        "free_mb": effective_free,
        "total_mb": total_mb,
        "need_mb": need,
        "reserve_mb": reserve,
        "unloaded": unloaded,
        "reason": "" if fits else f"insufficient VRAM ({effective_free} MiB free < {need + reserve} MiB required incl. {reserve} MiB reserve)",
    }


def ollama_loaded():
    """Currently loaded Ollama models + VRAM footprint from /api/ps."""
    try:
        rows = _http(OLLAMA + "/api/ps", timeout=2).get("models") or []
    except ProviderError:
        return []
    out = []
    for m in rows:
        out.append({
            "name": re.sub(r":latest$", "", m.get("name") or m.get("model") or ""),
            "vram_mb": round((m.get("size_vram") or 0) / (1024 * 1024)),
            "size_mb": round((m.get("size") or 0) / (1024 * 1024)),
        })
    return out


def _model_param_billions(model_name):
    m = re.search(r"[:\-_](\d+(?:\.\d+)?)\s*b\b", str(model_name or "").lower())
    if m:
        return float(m.group(1))
    m2 = re.search(r"(\d+)b\b", str(model_name or "").lower())
    return float(m2.group(1)) if m2 else 0.0


def vram_budget_ok(model_name, min_headroom_mb=768):
    """Respect RTX 3070 Ti 8GB VRAM limits: inspect actual size_mb, loaded Ollama models, and resident voice allocations."""
    clean = re.sub(r":latest$", "", str(model_name or ""))
    loaded = ollama_loaded()
    if any(clean == m["name"] for m in loaded):
        return True
    reserve = max(int(min_headroom_mb or 0), gpu_reserve_mb())
    with _GPU_LOCK:
        voice_cuda_mb = sum(
            int(v.get("est_mb") or 0) for v in _VRAM_ALLOCATIONS.values() if v.get("device") == "cuda"
        )
    meta = ollama_model_meta().get(clean) or {}
    size_mb = int(meta.get("size_mb") or 0)
    gpu = gpu_stats()
    if size_mb > 0:
        est_need_mb = int(size_mb * 1.15)
        if not gpu:
            return len(loaded) == 0 and (size_mb + voice_cuda_mb) <= 7500
        return gpu.get("vram_free_mb", 0) >= (est_need_mb + reserve)
    b = _model_param_billions(model_name)
    if b <= 0 or b <= 8.5:
        if gpu and voice_cuda_mb > 0:
            est_small = int((b or 4.0) * 680)
            return gpu.get("vram_free_mb", 0) >= (est_small + reserve)
        return True
    if not gpu:
        return len(loaded) == 0 and voice_cuda_mb == 0
    est_need_mb = int(b * 680)
    return gpu.get("vram_free_mb", 0) >= (est_need_mb + reserve)


def is_offline():
    """True when AGX is explicitly in offline-only mode."""
    if os.environ.get("AGX_OFFLINE", "").strip().lower() in ("1", "true", "yes", "on"):
        return True
    return bool(settings().get("offline_mode"))


def set_offline(on):
    """Enable/disable offline routing mode cleanly in settings.json."""
    st = settings()
    st["offline_mode"] = bool(on)
    tmp = SETTINGS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=2)
    os.replace(tmp, SETTINGS)
    return {"ok": True, "offline_mode": bool(on)}


def _sync_custom_providers():
    rows = _load("custom-providers.json", {})
    if not isinstance(rows, dict):
        return {}
    for pid, spec in rows.items():
        if not isinstance(spec, dict) or not spec.get("url"):
            continue
        is_loc = bool(spec.get("local"))
        PROVIDERS[pid] = {
            "label": spec.get("label") or pid,
            "url": str(spec["url"]).rstrip("/"),
            "env": spec.get("env") or "",
            "prefix": spec.get("prefix") or "",
            "signup": spec.get("signup") or "",
            "blurb": spec.get("blurb") or "Custom OpenAI-compatible endpoint",
            "local": is_loc,
            "openai_local": is_loc,
            "anon": bool(spec.get("anon")) or (not spec.get("env")),
            "custom": True,
            "static": list(spec.get("models") or []),
            "tiers": spec.get("tiers") or {
                "big": [r".*"],
                "small": [r".*"],
                "vision": [r"vl|vision|gpt-4o|gemma"] if not spec.get("models") else [r".*"],
            },
        }
        for t in TIERS:
            if pid not in ORDER[t]:
                ORDER[t].insert(0 if is_loc else len(ORDER[t]), pid)
    return rows


_sync_custom_providers()


# Endpoints people commonly add. Only the address and a sample model are filled in: no key is stored here, and
# nothing is listed unless it speaks the OpenAI chat format (that is all a custom endpoint can be).
PRESETS = [
    {"id": "lmstudio", "label": "LM Studio (this computer)", "url": "http://127.0.0.1:1234/v1", "local": True, "models": []},
    {"id": "llamacpp", "label": "llama.cpp server (this computer)", "url": "http://127.0.0.1:8080/v1", "local": True, "models": []},
    {"id": "vllm", "label": "vLLM (this computer)", "url": "http://127.0.0.1:8000/v1", "local": True, "models": []},
    {"id": "together", "label": "Together AI", "url": "https://api.together.xyz/v1", "local": False, "env": "TOGETHER_API_KEY",
     "models": ["meta-llama/Llama-3.3-70B-Instruct-Turbo"]},
    {"id": "fireworks", "label": "Fireworks AI", "url": "https://api.fireworks.ai/inference/v1", "local": False, "env": "FIREWORKS_API_KEY",
     "models": ["accounts/fireworks/models/llama-v3p3-70b-instruct"]},
    {"id": "deepseek", "label": "DeepSeek", "url": "https://api.deepseek.com/v1", "local": False, "env": "DEEPSEEK_API_KEY",
     "models": ["deepseek-chat"]},
    {"id": "xai", "label": "xAI", "url": "https://api.x.ai/v1", "local": False, "env": "XAI_API_KEY", "models": []},
    {"id": "sambanova", "label": "SambaNova", "url": "https://api.sambanova.ai/v1", "local": False, "env": "SAMBANOVA_API_KEY",
     "models": ["Meta-Llama-3.3-70B-Instruct"]},
]


def presets():
    """The preset list, each marked with whether it is already set up and whether its key is in place."""
    have = custom_providers()
    out = []
    for p in PRESETS:
        row = dict(p)
        row["added"] = p["id"] in have
        row["key_ready"] = bool(p.get("local")) or bool(os.environ.get(p.get("env", ""), ""))
        out.append(row)
    return out


def add_preset(preset_id, api_key=""):
    """Register a preset as a custom endpoint, with the key if one was given."""
    p = next((x for x in PRESETS if x["id"] == str(preset_id or "")), None)
    if not p:
        return {"ok": False, "error": "no such preset"}
    return add_custom_provider(p["id"], p["label"], p["url"], env_name=p.get("env", ""), api_key=api_key,
                               models_list=p.get("models"), local=p["local"])


def custom_providers():
    """List user-registered custom OpenAI-compatible endpoints (without raw keys)."""
    rows = _load("custom-providers.json", {})
    return rows if isinstance(rows, dict) else {}


def add_custom_provider(pid, label, url, env_name="", api_key="", models_list=None, local=False):
    """Register a custom OpenAI-compatible endpoint safely (key written to config.env if supplied)."""
    clean_id = re.sub(r"[^a-z0-9_\-]", "", str(pid or "").strip().lower())
    clean_url = str(url or "").strip().rstrip("/")
    if not clean_id or clean_id in PROVIDERS and not PROVIDERS[clean_id].get("custom"):
        return {"ok": False, "error": "invalid or reserved provider id"}
    if not clean_url.startswith(("http://", "https://")):
        return {"ok": False, "error": "url must start with http:// or https://"}
    env = re.sub(r"[^A-Z0-9_]", "", str(env_name or "").strip().upper())
    if api_key and not env:
        env = f"AGX_CUSTOM_{clean_id.upper()}_KEY"
    if api_key and env:
        set_config_env_value(env, str(api_key).strip(), config_path=CONFIG, update_environ=True)
    rows = custom_providers()
    rows[clean_id] = {
        "label": str(label or clean_id)[:60],
        "url": clean_url,
        "env": env,
        "local": bool(local),
        "anon": not bool(env),
        "models": [str(m).strip() for m in (models_list or []) if str(m).strip()][:50],
    }
    _save("custom-providers.json", rows)
    _sync_custom_providers()
    return {"ok": True, "id": clean_id, "env": env}


def remove_custom_provider(pid):
    rows = custom_providers()
    if pid not in rows:
        return {"ok": False, "error": "custom provider not found"}
    del rows[pid]
    _save("custom-providers.json", rows)
    if pid in PROVIDERS and PROVIDERS[pid].get("custom"):
        del PROVIDERS[pid]
        for t in TIERS:
            if pid in ORDER[t]:
                ORDER[t].remove(pid)
    return {"ok": True, "id": pid}


def profiles():
    """Return available hardware/task model profiles plus per-agent overrides."""
    return {
        "profiles": PROFILES,
        "agent_models": _load("agent-models.json", {}),
        "offline_mode": is_offline(),
        "gpu": gpu_stats(),
        "gpu_reserve_mb": gpu_reserve_mb(),
        "vram_allocations": vram_allocations(),
    }


def agent_model(role):
    """Return optional per-agent configured (provider, model, profile)."""
    key = re.sub(r"[^a-z0-9_\-]", "", str(role or "").lower())
    cfg = (_load("agent-models.json", {}) or {}).get(key) or {}
    return cfg if isinstance(cfg, dict) else {}


def set_agent_model(role, prov="", model="", profile=""):
    key = re.sub(r"[^a-z0-9_\-]", "", str(role or "").lower())
    if not key:
        return {"ok": False, "error": "role required"}
    d = _load("agent-models.json", {})
    if not isinstance(d, dict):
        d = {}
    if not prov and not model and not profile:
        d.pop(key, None)
    else:
        d[key] = {"provider": str(prov or ""), "model": str(model or ""), "profile": str(profile or "")}
    _save("agent-models.json", d)
    return {"ok": True, "role": key, "config": d.get(key)}


def record_usage(prov, model, prompt_tokens=0, completion_tokens=0, cost_usd=None, latency_s=None, ok=True, estimated=True,
                 stopped=False):
    """Record token/latency/cost stats cleanly (keeps zero cost when free/unknown). stopped: AGX hung up itself (you
    pressed stop, or another model was quicker), which is no fault of the model's and not counted as an error."""
    key = f"{prov}/{model}" if prov and model else (prov or "unknown")
    with _USAGE_LOCK:
        d = _load("usage.json", {"totals": {"requests": 0, "errors": 0, "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0}, "by_model": {}})
        tot = d.setdefault("totals", {"requests": 0, "errors": 0, "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0})
        bm = d.setdefault("by_model", {}).setdefault(key, {"requests": 0, "errors": 0, "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0, "last_at": 0.0})
        pt, ct = max(0, int(prompt_tokens or 0)), max(0, int(completion_tokens or 0))
        tot["requests"] += 1
        bm["requests"] += 1
        if stopped:
            bm["stopped"] = int(bm.get("stopped", 0)) + 1
        elif not ok:
            tot["errors"] += 1
            bm["errors"] += 1
        tot["prompt_tokens"] += pt
        tot["completion_tokens"] += ct
        bm["prompt_tokens"] += pt
        bm["completion_tokens"] += ct
        if not estimated:                      # how many of these tokens the provider itself counted
            bm["counted_tokens"] = int(bm.get("counted_tokens", 0)) + pt + ct
        if cost_usd is not None:
            tot["cost_usd"] = round(float(tot.get("cost_usd", 0.0)) + float(cost_usd), 6)
            bm["cost_usd"] = round(float(bm.get("cost_usd", 0.0)) + float(cost_usd), 6)
        if latency_s is not None:
            bm["last_latency_s"] = round(float(latency_s), 3)
        bm["last_at"] = time.time()
        try:
            _save("usage.json", d)
        except OSError:
            pass
    return {"ok": True}


def usage_summary():
    """Return tracked token, request, error, and reported cost statistics with computed error rates."""
    d = _load("usage.json", {"totals": {"requests": 0, "errors": 0, "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0}, "by_model": {}})
    if not isinstance(d, dict):
        return {"totals": {}, "by_model": {}}
    tot = d.get("totals") or {}
    req = int(tot.get("requests", 0) or 0)
    err = int(tot.get("errors", 0) or 0)
    tot["error_rate"] = round(err / req, 4) if req > 0 else 0.0
    return d


def provider_health():
    """Return real per-provider circuit state, cooldown, and observed latency/usage metrics."""
    us = usage_summary().get("by_model") or {}
    out = {}
    for prov, cfg in PROVIDERS.items():
        cb = provider_breaker(prov)
        st = getattr(cb.state, "value", str(cb.state))
        reqs, errs, lats = 0, 0, []
        for k, bm in us.items():
            if k.startswith(f"{prov}/") or k == prov:
                reqs += int(bm.get("requests", 0) or 0)
                errs += int(bm.get("errors", 0) or 0)
                if bm.get("last_latency_s") is not None:
                    lats.append(float(bm["last_latency_s"]))
        out[prov] = {
            "provider": prov,
            "label": cfg["label"],
            "ready": ready(prov),
            "cooling_s": cooling(prov),
            "circuit": str(st),
            "retry_after_s": round(float(cb.retry_after()), 1),
            "requests": reqs,
            "errors": errs,
            "error_rate": round(errs / reqs, 4) if reqs > 0 else 0.0,
            "avg_last_latency_s": round(sum(lats) / len(lats), 3) if lats else None,
        }
    return out


def test_connection(prov):
    """Non-exiting provider health check returning structured status for CLI/UI."""
    if prov not in PROVIDERS:
        return {"ok": False, "provider": prov, "error": f"unknown provider: {prov}"}
    if not ready(prov):
        hint = (f"is {PROVIDERS[prov]['label'].split(' ')[0]} running?"
                if PROVIDERS[prov].get("local") else f"{PROVIDERS[prov]['env']} is not set")
        return {"ok": False, "provider": prov, "error": hint}
    try:
        avail = models(prov, refresh=True)
    except ProviderError as e:
        return {"ok": False, "provider": prov, "error": str(e)[:180]}
    model = resolve(prov, "small", avail) or resolve(prov, "big", avail) or (avail[0] if avail else "")
    if not model:
        return {"ok": False, "provider": prov, "error": f"no usable model among {len(avail)} models"}
    t0 = time.time()
    try:
        out = call(prov, model, [{"role": "user", "content": "Reply with OK"}])
        dt = round(time.time() - t0, 2)
        return {"ok": True, "provider": prov, "model": model, "latency_s": dt,
                "count": len(avail), "sample": (out or "")[:60]}
    except ProviderError as e:
        return {"ok": False, "provider": prov, "model": model, "error": str(e)[:180]}


# ------------------------------------------------------------------ status
def status():
    """Provider/model inventory for the dashboard, `/api/health` and `agx diagnose`."""
    with _probe_snapshot():
        return _status()


def _status():
    rows = []
    health = provider_health()
    local_meta = {}
    for prov, cfg in PROVIDERS.items():
        h = health.get(prov) or {}
        r = {"id": prov, "label": cfg["label"], "env": cfg["env"],
             "signup": cfg["signup"], "blurb": cfg["blurb"],
             "local": bool(cfg.get("local")), "custom": bool(cfg.get("custom")),
             "ready": ready(prov), "key": key_hint(prov), "cooling": cooling(prov),
             "circuit": h.get("circuit", "closed"),
             "retry_after_s": h.get("retry_after_s", 0.0),
             "error_rate": h.get("error_rate", 0.0),
             "models": {}, "error": ""}
        if r["ready"]:
            try:
                avail = models(prov)
                r["count"] = len(avail)
                for t in TIERS:
                    r["models"][t] = resolve(prov, t, avail) or ""
            except ProviderError as e:
                r["error"] = str(e)[:160]
        if cfg.get("local") and not cfg.get("openai_local") and not cfg.get("custom"):
            local_meta = ollama_model_meta() if r["ready"] else {}
            r["aliases"] = [a for a in ALIASES if a in local_meta]
            r["missing_aliases"] = [a for a, s in ALIASES.items()
                                    if a not in local_meta and any(
                                        re.sub(r":latest$", "", b) in local_meta
                                        for b in s["bases"])]
            r["vram_fit"] = {m: vram_budget_ok(m) for m in local_meta}
        rows.append(r)
    tiers = {}
    for t in TIERS:
        p, m = pick(t)
        tiers[t] = {"provider": p or "", "model": m or ""}
    oc = {"installed": bool(opencode_bin()), "model": "", "count": 0, "free": 0}
    if oc["installed"]:
        ids = opencode_models()
        oc.update(model=opencode_pick(), count=len(ids),
                  free=sum(1 for m in ids if m.startswith("opencode/")),
                  available=ids)
    return {
        "providers": rows,
        "tiers": tiers,
        "opencode": oc,
        "offline_mode": is_offline(),
        "gpu": gpu_stats(),
        "gpu_reserve_mb": gpu_reserve_mb(),
        "vram_allocations": vram_allocations(),
        "local_models": local_meta,
        "loaded_models": ollama_loaded() if local_meta else [],
        "usage": usage_summary().get("totals", {}),
        "health": health,
    }


def print_status():
    s = status()
    print(f"Providers{' [OFFLINE MODE]' if s.get('offline_mode') else ''}")
    for r in s["providers"]:
        mark = "ready " if r["ready"] else "  -   "
        extra = r["key"] or ("" if r["local"] else f"add {r['env']}  ({r['signup']})")
        if r["cooling"]:
            extra += f"  resting {r['cooling']}s"
        if r["error"]:
            extra += f"  ERROR {r['error'][:80]}"
        print(f"  {mark} {r['label']:16} {extra}")
        if r["ready"]:
            for t in TIERS:
                if r["models"].get(t):
                    print(f"           {t:6} {r['models'][t]}")
        if r.get("missing_aliases"):
            print(f"           run: providers.py ollama-setup  (creates "
                  f"{', '.join(r['missing_aliases'])})")
    if s.get("gpu"):
        g = s["gpu"]
        print(f"\nGPU: {g['name']} · {g['vram_used_mb']}/{g['vram_total_mb']} MiB VRAM · {g['temp_c']}°C")
    print("\nTiers right now")
    for t, v in s["tiers"].items():
        print(f"  {t:6} {v['provider'] + '/' + v['model'] if v['provider'] else 'nothing available'}")
    oc = s["opencode"]
    print("\nopencode worker")
    if not oc["installed"]:
        print("  not installed: curl -fsSL https://opencode.ai/install | bash")
    else:
        print(f"  model {oc['model'] or 'none available'}   "
              f"({oc['count']} models, {oc['free']} free without a key)")


def test(prov):
    res = test_connection(prov)
    if not res.get("ok"):
        sys.exit(f"{prov}: {res.get('error', 'failed')}")
    print(f"{prov}/{res['model']}: replied {res['sample']!r} in {res['latency_s']}s "
          f"({res['count']} models available)")


if __name__ == "__main__":
    a = sys.argv[1:]
    cmd = a[0] if a else ""
    if cmd == "status":
        if "--json" in a:
            print(json.dumps(status()))
        else:
            print_status()
    elif cmd == "pick" and len(a) > 1 and a[1] in TIERS:
        p, m = pick(a[1])
        print(f"{p}/{m}" if p else "")
    elif cmd == "test" and len(a) > 1:
        test(a[1])
    elif cmd == "opencode-model":
        print(opencode_pick())
    elif cmd == "opencode-config":
        print(opencode_config())
    elif cmd == "ollama-setup":
        if not ollama_up():
            sys.exit(f"Ollama is not running at {OLLAMA}")
        print("Creating AGX aliases (they share weights with the base model):")
        ollama_setup()
        opencode_config()
    else:
        sys.exit(__doc__)

