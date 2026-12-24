# Models and routing in AGX

AGX connects free cloud provider tiers and local models into a single unified routing system. It requires no paid subscriptions and incurs no per-token charges: operations either run through a cloud provider's free allowance, execute locally through Ollama, or run through OpenCode Zen via its command-line interface.

The model registry and routing logic are implemented in `providers.py`, and consumed by `router.py`, `dashboard.py`, `api.py`, and `agx.py`.

---

## Model providers

The `PROVIDERS` dictionary in `providers.py` registers 15 model providers.

### NVIDIA NIM

- **Free offering**: Access to frontier models on free API trial credits, including Nemotron 3 Ultra and Super, Qwen3 Coder 480B, Qwen 3.5 397B, GLM-5, Kimi K3, DeepSeek V4 Pro, and MiniMax M series.
- **Key required**: Yes.
- **Where and how to get the key**: Visit `https://build.nvidia.com`. Create or log in to an NVIDIA developer account, navigate to the API catalog or keys section in the developer console, generate a personal API key (which begins with the prefix `nvapi-`), and copy it.
- **Environment variable**: `NVIDIA_API_KEY`
- **Tier patterns in plain words**:
  - `big`: Prefers Nemotron 3 Ultra, followed by Qwen3 Coder 480B, Qwen 3.5 397B, GLM-5 / GLM-5.x, Kimi K series (such as K3), DeepSeek V4 Pro, MiniMax M series, Mistral Large 3, and Nemotron 3 Super.
  - `small`: Prefers Nemotron 3 Super, followed by OpenAI gpt-oss 20B, Qwen3 Next 80B, Qwen 2.5 Coder 32B, Nemotron 3.5 Lightning, GLM-5 Flash, and DeepSeek V4 Flash.
  - `vision`: Prefers Google Gemma 4 31B IT, followed by Nemotron Nano 12B v2 VL, Qwen 3.5 397B, MiniMax M3, GLM-5 Flash, Kimi K3, and DeepSeek V4.1 Flash.

### OpenRouter

- **Free offering**: Access to dozens of models tagged `:free` with an allowance of 50 requests per day without purchasing credits. AGX filters the remote model catalog using `free_only: True`, requiring both prompt and completion pricing to be zero.
- **Key required**: Yes.
- **Where and how to get the key**: Visit `https://openrouter.ai/keys`. Sign up or log in, create a new API key (which begins with the prefix `sk-or-`), and copy the key string.
- **Environment variable**: `OPENROUTER_API_KEY`
- **Tier patterns in plain words**:
  - `big`: Prefers Nemotron 3 Ultra free variants, followed by Poolside Laguna S free variants, and Nemotron 3 Super free variants. (Free Inkling is explicitly omitted by the pattern because OpenRouter restricts it to specific listed agent applications and returns HTTP 403 to other callers).
  - `small`: Prefers Nemotron 3.5 Lightning free, followed by Cohere North Mini Code free, Poolside Laguna XS free, and Google Gemma 4 26B free.
  - `vision`: Prefers Google Gemma 4 31B IT free, followed by Nemotron 3 Nano Omni free.

### GitHub Models

- **Free offering**: Free inference on models hosted through GitHub Models, including GPT-4.1, GPT-4o, DeepSeek R1 and V3, Llama 3.3 70B, Llama 4 Maverick, Mistral Large, and Phi-4. Because GitHub's model catalog endpoint lives on a separate path, AGX maintains a static list of verified free model identifiers.
- **Key required**: Yes (a GitHub personal access token).
- **Where and how to get the key**: Visit `https://github.com/settings/personal-access-tokens/new` while signed into GitHub. Create a personal access token (classic or fine-grained) with the `models:read` scope (or model inference permissions), and copy the generated token.
- **Environment variable**: `GITHUB_TOKEN`
- **Tier patterns in plain words**:
  - `big`: Matches GPT-4.1, DeepSeek R1, Llama 4 Maverick, DeepSeek V3, GPT-4o, Llama 3.3 70B, and Mistral Large.
  - `small`: Matches GPT-4.1 Mini, GPT-4o Mini, and Phi-4.
  - `vision`: Matches GPT-4o, GPT-4.1, and Llama 4 Maverick.

### Hugging Face

- **Free offering**: Access to over 100 models via an OpenAI-compatible router endpoint (`https://router.huggingface.co/v1`) using a free recurring monthly credit allowance.
- **Key required**: Yes.
- **Where and how to get the key**: Visit `https://huggingface.co/settings/tokens`. Sign up or log in to Hugging Face, create a new user access token with read permissions (the token string starts with `hf_`), and copy it.
- **Environment variable**: `HF_TOKEN`
- **Tier patterns in plain words**:
  - `big`: Matches GLM-5 full releases, Moonshot Kimi K series, DeepSeek V series (excluding Flash variants), Qwen 3 large models, and Meta Llama 3.3 70B.
  - `small`: Matches GLM-5 Flash, DeepSeek Flash variants, Meta Llama 3.1 8B, and Google Gemma 4 31B.
  - `vision`: Matches Qwen 3 multimodal releases, Google Gemma 4 31B, and Qwen 2.5 VL.

### ChatAnywhere (GPT)

- **Free offering**: Free proxy forwarding to OpenAI models (GPT-4o Mini, GPT-4.1 Mini, GPT-3.5 Turbo) and DeepSeek models (DeepSeek R1 and V3) under daily request quotas. Uses a static list of supported models.
- **Key required**: Yes.
- **Where and how to get the key**: Visit the project repository at `https://github.com/chatanywhere/GPT_API_free`. Follow the account verification and token claiming procedure described in the repository instructions (which binds a free API token starting with `sk-` to your account), and copy the token.
- **Environment variable**: `CHATANYWHERE_API_KEY`
- **Tier patterns in plain words**:
  - `big`: Matches GPT-4.1 Mini, DeepSeek R1, DeepSeek V3, and GPT-4o Mini.
  - `small`: Matches GPT-4o Mini and GPT-3.5 Turbo.
  - `vision`: Matches GPT-4o Mini.

### Kilo (free)

- **Free offering**: Kilo's gateway answers its `:free` models without an account, up to 200 requests an hour for each internet address ([its own pages](https://kilo.ai/docs/gateway/usage-and-billing), read 23 December 2026). This is what AGX talks to when nothing is set up. The models are Nemotron 3 Ultra, Nemotron 3.5 Super VL and Lightning; tool calls came back in one to two seconds when we tried them.
- **What happens to what you send**: These models run on trial terms. Kilo says not to send personal or confidential data, and that NVIDIA logs the use to improve its products. The page tells a new user the same in one line. Your own key, or a model on your own computer, comes first as soon as there is one.
- **Key required**: No.
- **Environment variable**: None.
- **Tier patterns in plain words**:
  - `big`: Matches Nemotron 3 Ultra and Nemotron 3.5 Super VL, then Kilo's own choice of a free model.
  - `small`: Matches Nemotron 3.5 Lightning and Solar Mini, then Kilo's own choice.
  - `vision`: Matches Nemotron 3.5 Super VL and Nemotron 3 Nano Omni.

### OVHcloud (free)

- **Free offering**: Completely free and anonymous European public AI endpoints (`anon: True`). Hosts open models including Qwen 3.5 397B, Qwen 3 Coder 30B, Meta Llama 3.3 70B, gpt-oss 120B and 20B, and Qwen 2.5 VL 72B. The service requires no authentication, but response times can be slow.
- **Key required**: No.
- **Where and how to get the key**: No key or registration is needed. The signup URL `https://www.ovhcloud.com/en/public-cloud/ai-endpoints/` provides documentation about the underlying infrastructure.
- **Environment variable**: None.
- **Tier patterns in plain words**:
  - `big`: Matches Qwen 3.5 397B, Qwen 3 Coder 30B, gpt-oss 120B, Qwen 3.8 27B, and Meta Llama 3.3 70B.
  - `small`: Matches Qwen 3.5 9B, Mistral Small 3, gpt-oss 20B, and Mistral Nemo.
  - `vision`: Matches Qwen 2.5 VL 72B, Qwen 3.8 27B, and Qwen 3.6 27B.

### Google Gemini

- **Free offering**: Free tier access to Gemini Flash and Gemini Flash-Lite models with standard free rate limits, notable for strong image reasoning.
- **Key required**: Yes.
- **Where and how to get the key**: Visit Google AI Studio at `https://aistudio.google.com/apikey`. Sign in with a Google account, create an API key in a project (begins with `AIza`), and copy it.
- **Environment variable**: `GEMINI_API_KEY`
- **Tier patterns in plain words**:
  - `big`: Matches `gemini-flash-latest` and versioned Gemini Flash models (e.g., `gemini-2.0-flash`).
  - `small`: Matches `gemini-flash-lite-latest` and versioned Gemini Flash-Lite models.
  - `vision`: Matches `gemini-flash-latest` and versioned Gemini Flash models.

### Z.ai (GLM)

- **Free offering**: Direct API access to Zhipu GLM models where the `-flash` variants (`glm-4.7-flash`, `glm-4.5-flash`, and `glm-4.6v-flash`) are free to use. Because Z.ai does not provide a public model catalog listing endpoint, AGX maintains these three IDs as a static list.
- **Key required**: Yes.
- **Where and how to get the key**: Visit `https://z.ai`. Register or sign in to the platform console, navigate to the API management section, create an API key, and copy it.
- **Environment variable**: `ZHIPU_API_KEY`
- **Tier patterns in plain words**:
  - `big`: Matches GLM-4 Flash models (`glm-4.x-flash`).
  - `small`: Matches GLM-4 Flash models (`glm-4.x-flash`).
  - `vision`: Matches GLM-4 vision Flash models (`glm-4.xv-flash`).

### Groq

- **Free offering**: High-speed inference powered by LPU hardware on open models including gpt-oss 120B, Qwen 3 27B, and Llama 3.3 70B Versatile, subject to per-minute rate limits.
- **Key required**: Yes.
- **Where and how to get the key**: Visit `https://console.groq.com/keys`. Sign up or log in, navigate to API Keys in the developer console, create an API key (starts with `gsk_`), and copy it.
- **Environment variable**: `GROQ_API_KEY`
- **Tier patterns in plain words**:
  - `big`: Matches OpenAI gpt-oss 120B, Qwen 3 27B, and Llama 3.3 70B Versatile.
  - `small`: Matches OpenAI gpt-oss 20B and Llama 3.1 8B Instant.
  - `vision`: Matches Qwen 3 27B.

### Cerebras

- **Free offering**: Fast inference for `gpt-oss-120b` and `qwen-3-27b` backed by wafer-scale engine clusters, with a daily free token quota.
- **Key required**: Yes.
- **Where and how to get the key**: Visit `https://cloud.cerebras.ai`. Sign up or log in, navigate to API Keys, generate a key (starts with `csk-`), and copy it.
- **Environment variable**: `CEREBRAS_API_KEY`
- **Tier patterns in plain words**:
  - `big`: Matches `gpt-oss-120b` and `qwen-3-27b`.
  - `small`: Matches `gpt-oss-120b`.
  - `vision`: Matches `qwen-3-27b`.

### Mistral

- **Free offering**: Free experiment tier providing access to Devstral coding models, Mistral Medium, Mistral Small, and Pixtral Large multimodal models.
- **Key required**: Yes.
- **Where and how to get the key**: Visit `https://console.mistral.ai/api-keys`. Sign up or sign in to the Mistral console, open the API keys tab, create a new key, and copy it.
- **Environment variable**: `MISTRAL_API_KEY`
- **Tier patterns in plain words**:
  - `big`: Matches Devstral latest, Devstral Medium latest, and Mistral Medium latest.
  - `small`: Matches Devstral Small latest and Mistral Small latest.
  - `vision`: Matches Mistral Medium latest and Pixtral Large latest.

### OpenCode Zen (free)

- **Free offering**: Completely free inference without an API key for multiple models: Big Pickle, Nemotron 3 Ultra Free, Step series, Longcat, Muse Spark, MiMo, Space Bunny, and Cat Jam. Each response typically takes 5 to 10 seconds to start.
- **Key required**: No API key is needed. Requires the `opencode` command-line executable installed on the local system.
- **Where and how to get the key**: No key is used. Install the CLI from `https://opencode.ai` (or run `curl -fsSL https://opencode.ai/install | bash`).
- **Environment variable**: None. If the binary is not in `PATH` or at `~/.opencode/bin/opencode`, its location can be set in `OPENCODE_BIN`.
- **Tier patterns in plain words**:
  - `big`: Matches Nemotron 3 Ultra free, Big Pickle, Step series free, Longcat free, Muse Spark free, and MiMo free.
  - `small`: Matches Nemotron 3.5 Lightning free, Space Bunny free, MiMo Flash free, and Cat Jam free.
  - `vision`: Matches MiMo free, Step series free, Space Bunny free, and Muse Spark free.

### Ollama (local)

- **Free offering**: Private, local model execution directly on the host machine. Has no external network calls, no rate limits, and requires no API keys.
- **Key required**: No.
- **Where and how to get the key**: No key required. Download and install Ollama from `https://ollama.com/download` and start the Ollama daemon.
- **Environment variable**: None. Host and port default to `127.0.0.1:11434` and can be customized with `OLLAMA_HOST`.
- **Tier patterns in plain words**:
  - `big`: Matches AGX alias `agx-coder`, Qwen 3 Coder 30B, gpt-oss 20B, Qwen 3 30B/32B, and DeepSeek R1 32B.
  - `small`: Matches AGX alias `agx-coder-fast`, Qwen 2.5 Coder 7B, Qwen 3 8B, and Llama 3.2.
  - `vision`: Matches AGX alias `agx-vision`, Qwen 3 VL 8B, Llama 3.2 Vision 11B, and Nemotron 3 33B.

---

## Routing architecture

### Capacity tiers

AGX defines three standard capacity tiers in `TIERS`:

- `small`: Lightweight, fast models used for short answers, classifying backlog tasks, writing documentation, and small edits.
- `big`: Frontier and large-parameter models with strong reasoning, used for complex questions, planning, and driving the autonomous coding worker.
- `vision`: Multimodal models capable of inspecting images, screenshots, and diagrams.

### Provider ordering per tier

The `ORDER` dictionary defines the sequence in which ready providers are evaluated for each tier:

```python
ORDER = {
    "big": [
        "nvidia", "groq", "cerebras", "kilo", "opencode",
        "openrouter", "github", "gemini", "huggingface", "zai",
        "mistral", "chatanywhere", "ovh", "ollama", "localai",
    ],
    "small": [
        "groq", "cerebras", "nvidia", "gemini", "github",
        "kilo", "opencode", "openrouter", "huggingface", "mistral",
        "zai", "chatanywhere", "ovh", "ollama", "localai",
    ],
    "vision": [
        "nvidia", "ollama", "localai", "gemini", "kilo",
        "opencode", "github", "huggingface", "ovh", "zai",
        "openrouter", "groq", "mistral",
    ],
}
```

- For `big` work, priority is given to the strongest free models (NVIDIA NIM, Groq, Cerebras), then to the ones that need no key.
- For `small` work, priority shifts to the fastest responding providers (Groq, Cerebras, NVIDIA NIM).
- For `vision` work, NVIDIA is asked first (about 2 seconds, against 30 for a local vision model) and a model on this computer second. Pick an Ollama model by name to keep a picture here.

### Auto follows the kind of work

On Auto the assistant tells from your words whether a question is short, writing, maths, code, security or other work in several steps, and asks the models that suit it first (`WORK_FIRST` and `kind_of_work` in `agent.py`; the table is in [ASSISTANT.md](ASSISTANT.md#models)). Models that are slow at the moment, and those the request is too long for, go last. Every other model that can use tools is still there to fall back on.

### Work-specific task recommendations

The `RECOMMEND` registry maps specialized categories of work to tuned model preference lists. When a task is specified, AGX iterates through providers in order, checking whether any available, non-resting model matches the task's `prefer` regex patterns. If a pattern matches, that model is chosen. If no specific pattern matches, routing falls back to the task's base tier.

The configured tasks are:

- `code` (base tier `big`): Writing, refactoring, and fixing code. Prefers `qwen3?-coder-480b`, `north-mini-code`, `devstral`, `nemotron-3-ultra`, `gpt-4.1$`, `glm-5(?!.*flash)`, `laguna-s`, `kimi-k\d`, `llama-4-maverick`, `gpt-oss`, `qwen3?-?coder(?!.*fast)`, and `agx-coder(?!-fast)`.
- `reason` (base tier `big`): Difficult logic, mathematics, and multi-step plans. Prefers `deepseek-r\d`, `nemotron-3-ultra`, `glm-5(?!.*flash)`, `gpt-4.1$`, `kimi-k\d`, `deepseek-v\d(?!.*flash)`, `qwen3:3\d`, and `nemotron-3-super`.
- `vision` (base tier `vision`): Inspecting screenshots, diagrams, and photos. Has an empty `prefer` list because the `vision` tier ordering already ranks vision models.
- `cyber` (base tier `big`): Security analysis, reverse engineering, and CTF challenges. Overrides provider order to `["ollama", "nvidia", "opencode", "openrouter", "github", "gemini", "zai", "groq", "cerebras", "mistral"]`. Ollama is placed first so target details and artifacts do not leave the local machine. Prefers `agx-coder(?!-fast)`, `deepseek-r\d`, `qwen3-coder`, `glm-5(?!.*flash)`, `nemotron-3-ultra`, `kimi-k\d`, and `deepseek-v\d(?!.*flash)`.
- `quick` (base tier `small`): Short answers, classification, and quick edits. Has an empty `prefer` list because the `small` tier already selects the fastest available model.
- `write` (base tier `big`): Documentation, prose, summaries, and explanations. Prefers `gpt-4.1$`, `glm-5(?!.*flash)`, `kimi-k\d`, `nemotron-3-ultra`, `gpt-4o$`, `gpt-oss`, and `llama3`.

### Model resolution and candidate selection

1. `models(prov)` returns the list of model IDs available from a provider. For static providers, it returns the fixed list; for local Ollama, it inspects installed models; for OpenCode CLI, it queries `opencode models`; for cloud providers, it fetches and caches the `/models` response for 6 hours.
2. `candidates(prov, tier, avail=None)` filters the provider's models against the regular expressions in `PROVIDERS[prov]["tiers"][tier]`. For each pattern:
   - Matches are filtered against Ollama model capabilities if the provider is local.
   - Any model currently in a resting state is skipped.
   - When multiple models match a single pattern, they are sorted in descending order using natural numerical sort keys (`natkey`) so that newer releases take precedence (for example, `glm-5.3` is selected over `glm-5.2`).
3. `resolve(prov, tier)` returns the top candidate for a single provider and tier, or `None`.
4. `pick(tier, exclude=(), fast=False)` determines the `(provider, model)` pair to serve a request:
   - Checks if `ROUTER_PROVIDER` and `ROUTER_MODEL` environment variables force a specific selection.
   - Iterates through `ORDER[tier]`, skipping excluded providers, unready providers (missing keys or daemon stopped), and providers currently undergoing cooldown (`cooling(prov) > 0`).
   - Retrieves `candidates(prov, tier)`. When `fast=True` (used in interactive chat), models marked as slow are bypassed if a faster candidate is available.
   - Returns the first matching pair.

---

## Resting and cooling mechanisms

To prevent repeated failures and unnecessary latency, AGX maintains two persistent state files in `state/`: `model-rest.json` for individual models and `provider-rest.json` for entire providers.

### Model resting (`model-rest.json`)

When an individual model fails while its parent provider remains functional, that specific model rests while other models from the same provider remain available. The remaining rest duration is checked with `resting(prov, model)`.

Failures trigger three specific rest durations defined in `providers.py`:

- `DEAD_REST = 24 * 3600` (24 hours / 86,400 seconds): Applied when a model is listed in a provider's catalog but cannot actually be served. Triggered by HTTP 404, HTTP 410, or an HTTP 403 error message referencing the model name.
- `STUCK_REST = 30 * 60` (30 minutes / 1,800 seconds): Applied when a model hangs, times out waiting for the first token, encounters an HTTP 5xx server error, or terminates an event stream without producing any output text.
- `BUSY_REST = 5 * 60` (5 minutes / 300 seconds): Applied when an upstream model host returns rate limiting (such as an HTTP 429 within a streamed response or a "Provider returned error" message indicating that the upstream provider host is congested).

When the rest period elapses, the model automatically returns to the candidate pool on the next check.

### Provider cooling (`provider-rest.json`)

When an entire provider is unreachable, out of credits, or rate-limited at the account level, the entire provider is cooled. During this time, `cooling(prov)` returns the seconds remaining, and `pick()` skips the provider completely.

- **Rate limits (HTTP 429)**: Cooled for `min(max(retry_after, 30), 3600)` seconds, parsing the `Retry-After` HTTP header when present (defaulting to 120 seconds).
- **Authentication and quota failures (HTTP 401, 402, 403)**: When an API key is rejected or an account runs out of credit, the provider is cooled for 3,600 seconds (1 hour). This prevents constant failed retries against an uncredited or invalid account.

---

## Latency-aware routing

AGX measures real-world Time To First Token (TTFT) during chat streams to prevent interactive sessions from hanging on congested models.

- `FIRST_WORD = 45`: The maximum number of seconds an interactive chat stream waits for a model to emit its first token before considering it stuck and falling back to the next provider.
- `SLOW_TTFT = 20.0`: The latency threshold in seconds. Any model with an average TTFT exceeding 20 seconds is classified as slow (`slow(prov, model) == True`).
- `LAT_KEEP = 4 * 3600` (4 hours): Latency observations are retained for 4 hours. Measurements older than 4 hours expire so models that were temporarily congested are re-tested.
- `latency.json`: Persists TTFT metrics as `{"ttft": <float>, "n": <int>, "t": <timestamp>}`. New measurements are combined with previous measurements using an exponential moving average: `0.5 * previous + 0.5 * new`. Entries older than 7 days are automatically pruned.

When `pick(..., fast=True)` runs (such as in `chat_stream`), slow models are skipped as long as another ready provider offers a candidate. If every candidate across all ready providers is slow, the first fallback is preserved and used.

---

## OpenCode Zen CLI provider

The OpenCode Zen provider (`opencode`) offers free access to models such as Big Pickle, Nemotron 3 Ultra Free, MiMo, and Step-5. It is handled differently from standard cloud providers:

1. **Why it runs through the CLI**: OpenCode Zen's free tier accepts requests only from the OpenCode client itself, authenticating via OpenCode's internal mechanism. It rejects direct API calls made to its endpoints from external HTTP clients.
2. **Agent restrictions**: Zen's free tier rejects custom agent definitions, and rejects standard agents if tools are removed from their declared definitions.
3. **Sandboxed execution**:
   - For every chat completion, AGX creates an isolated temporary directory under `state/opencode-chat/` (`box = tempfile.mkdtemp(prefix="chat-", dir=OC_BOX)`).
   - AGX executes OpenCode using its built-in read-only `plan` agent:
     ```bash
     opencode run --agent plan --format json -m opencode/<model> --title "AGX chat" [-- -f <image>] -- <prompt>
     ```
   - AGX writes a locked-down configuration file (`opencode-chat.json`) passed via `OPENCODE_CONFIG`. Under this configuration, file editing, web fetching, search, task management, and LSP tools are explicitly set to `deny`. The `bash` tool is restricted so that all commands are denied except `pwd`.
   - Any images in the prompt are extracted from base64 data URLs, written as temporary image files inside the temporary directory, and passed using the `-f` flag.
   - The process is executed in its own process group (`start_new_session=True`). A watchdog timer kills the entire process group if execution exceeds the timeout. Output JSON stream events are parsed, and the temporary directory is deleted upon completion.

---

## Ollama local aliases

When Ollama handles OpenAI-compatible API calls, it defaults to a 4,096-token context window. This default causes silent prompt truncation during agent tool loops, project planning, or multi-turn chats.

AGX defines custom model aliases in `ALIASES`:

```python
ALIASES = {
    "agx-coder": {
        "bases": ["qwen3-coder:30b", "gpt-oss:20b", "qwen3:30b", "qwen3:32b"],
        "ctx": 32768,
        "agent": True,
    },
    "agx-coder-fast": {
        "bases": ["qwen2.5-coder:7b", "qwen3:8b", "llama3.2:latest"],
        "ctx": 16384,
        "agent": False,
    },
    "agx-vision": {
        "bases": ["qwen3-vl:8b", "llama3.2-vision:11b", "gemma3:12b"],
        "ctx": 16384,
        "agent": False,
    },
}
```

- **Weight sharing**: Aliases point to the underlying weights of an installed base model (`FROM <base>`) and increase the context window parameter (`PARAMETER num_ctx <ctx>`) to 32,768 or 16,384 tokens without duplicating disk space.
- **Worker compatibility (`agent: True`)**: Only aliases flagged with `agent: True` are exposed to autonomous coding agents (such as the `opencode` worker). A 7B parameter model cannot reliably follow complex tool protocols and will loop until timeout.
- **Safety filtering (`OLLAMA_DENY`)**: AGX inspects local model tags and denies models matching `wormgpt|abliterat|uncen|whiterabbit|notmythos`. Autonomous workers operate with shell access, so they are restricted to mainstream models.
- **Setup command**: Running `python3 src/providers.py ollama-setup` inspects installed Ollama models, matches them against the candidate bases in `ALIASES`, and creates the aliases via Ollama's `/api/create` endpoint or the `ollama create` CLI.

---

## How to pin a model

You can bypass automatic routing and pin execution to a specific model across the dashboard, terminal client, and HTTP API.

### Dashboard picker

In the web dashboard at `http://localhost:8765`:

1. Open the **Workspace** tab.
2. In the chat options bar, locate the model selector dropdown (`#wsmodel`).
3. The dropdown displays all models from ready providers, grouped by provider label (e.g., `NVIDIA NIM (9)`, `OpenCode Zen (free) (10)`), with resting times indicated when applicable.
4. Selecting an entry pins requests to that exact model using the `provider|model` format.
5. Selecting **Follow the kind of work** or clicking one of the task chips (such as **Code**, **Reasoning**, or **Auto**) unpins the model and restores automatic routing.

### Terminal client (`agx -m`)

The `agx` CLI accepts the `-m` or `--model` flag:

```bash
# Pin to an exact provider and model
agx -m opencode/big-pickle "Explain the bug in auth.py"
agx -m nvidia/qwen/qwen3-coder-480b "Refactor this function"

# Pin to a capacity tier
agx -m big "Draft the migration architecture"
agx -m small "Summarize these release notes"
agx -m vision "Inspect this screenshot"

# Pin to a task profile
agx -m code "Write a unit test for this parser"
agx -m cyber "Analyze this binary decompilation"
agx -m reason "Solve this scheduling constraint problem"
agx -m write "Improve the wording of the introduction"
agx -m quick "What is the exit code for SIGSEGV?"
```

You can also set the default model globally for terminal sessions by exporting `AGX_MODEL` (e.g., `export AGX_MODEL="code"`).

### OpenAI-compatible `/v1` model names

Clients sending requests to `POST /v1/chat/completions` pass the model name in the standard `model` JSON field:

- `agx/auto` (or `auto`, `default`, `""`): Automatic routing based on content. Routes to `vision` if any message contains an image, otherwise routes to `big`.
- `agx/<tier>`: Routes to a capacity tier (`agx/small`, `agx/big`, `agx/vision`).
- `agx/<task>`: Routes to a task profile (`agx/code`, `agx/reason`, `agx/cyber`, `agx/quick`, `agx/write`).
- `<provider>/<model>`: Pins to an exact model from a ready provider (for example, `opencode/big-pickle` or `nvidia/qwen/qwen3-coder-480b`). If the provider lacks credentials or is offline, the endpoint returns an HTTP 400 error.

If an image is attached to any message in a request targeting `agx/auto`, `agx/<tier>`, or `agx/<task>`, AGX automatically upgrades the tier to `vision`.

For direct backend scripting, setting the environment variables `ROUTER_PROVIDER` and `ROUTER_MODEL` forces `providers.pick()` to return that specific provider and model.

---

## Which key first?

If you are setting up keys for AGX, configure them in this order:

1. **NVIDIA NIM (`NVIDIA_API_KEY`)**: Provides free credits granting access to frontier-class reasoning, coding, and multimodal models, including Nemotron 3 Ultra and Super, GLM-5, Kimi K3, and Qwen3 Coder 480B.
2. **OpenRouter (`OPENROUTER_API_KEY`)**: Provides access to dozens of free models (such as Nemotron, Laguna, North Mini Code, and Gemma) with an allowance of 50 free requests per day without purchasing credits.
3. **Groq (`GROQ_API_KEY`)**: Provides the fastest response times on LPU hardware, with a free tier subject to per-minute limits for rapid code edits and small tasks.
