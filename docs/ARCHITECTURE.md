# Architecture of AGX

This document describes the software architecture of AGX, the responsibilities of each module, and how requests flow through the system.

## System overview

AGX is an operations system and unified interface for coding agents and free AI model tiers. It combines:
1. A multi-model inference backend providing chat, vision, and image generation using free cloud tiers and local models.
2. Three front-end interfaces sharing this backend: a terminal client, a browser dashboard, and an OpenAI-compatible HTTP API.
3. An autonomous crew system where Claude Code and Antigravity (`agy`) collaborate on projects via scheduled meetings and discrete task execution.

### Module map

The Python code is in `src/`, the web app in `web/`, the crew's shell scripts in `crew/`. Your chats, keys and settings stay in the AGX folder itself (`state/`, `config.env`, `settings.json`).

| File | Primary responsibility |
|---|---|
| `providers.py` | Model registry, capability tracking, health checks, cooldown timers, latency recording, and streaming chat calls. |
| `workspace.py` | Backend logic for the dashboard workspace: key management, chat state assembly, and image action routing. |
| `images.py` | Image generation engine orchestration, prompt rewriting, prompt remixing, and local image/metadata storage. |
| `api.py` | OpenAI-compatible endpoint handlers (`/v1`), model name resolution, SSRF-safe request cleaning, and SSE formatting. |
| `dashboard.py` | HTTP server (`:8765`), gatekeeper authentication, static asset delivery, NDJSON streaming, and crew action dispatch. |
| `agx.py` | Terminal interface for interactive chat, one-shot queries, image generation, gallery inspection, and crew status. |
| `agxui.py` | Terminal UI rendering components: text-based wordmark, shimmer status indicator, and Markdown output layout. |
| `web/app.js` | Single-page browser application: state management, real-time polling, NDJSON stream parsing, and project views. |
| `router.py` | Task classification and lightweight execution script for backlog maintenance using free-tier models. |
| `crew/run.sh` | Execution harness for an individual agent run on a single project backlog task. |
| `crew/meet.sh` | Three-round planning meeting script between Claude and Antigravity. |

---

## Architectural diagram

```
                           +-----------------------------------------------+
                           |                  Front ends                   |
                           +-----------------------------------------------+
                           | 1. Terminal CLI (agx.py)                      |
                           | 2. Web UI (web/app.js via dashboard.py)       |
                           | 3. HTTP Client (/v1 via api.py)               |
                           +-----------------------+-----------------------+
                                                   |
                                                   v
+--------------------------------------------------------------------------------------------------+
|                                    Dashboard server (dashboard.py)                               |
|                                                                                                  |
|   _gate(): Host validation (DNS rebinding check), Tailscale check, Token & HMAC session check   |
|                                                                                                  |
|   Routes:                                                                                        |
|     GET  /                 -> index_page() (web/index.html + injected token)                     |
|     GET  /app.js, /app.css -> Static assets                                                      |
|     GET  /media/<file>     -> images.path_for() -> image binary                                  |
|     POST /action           -> do_action() -> workspace.py ACTIONS or shell runners              |
|     POST /stream           -> _stream_chat() -> workspace.chat_stream() (NDJSON)                |
|     GET|POST /v1/*         -> api.py handlers (OpenAI-compatible)                                |
+------------------------+------------------------------------+------------------------------------+
                         |                                    |
                         v                                    v
+------------------------------------+   +------------------------------------+
|         api.py (OpenAI API)        |   |       workspace.py (Web app)       |
|                                    |   |                                    |
|   clean(): SSRF filter, image URLs |   |   _resolve(): body parsing         |
|   route(): model name mapping      |   |   chat_stream(): NDJSON generator  |
|   stream() / completion()          |   |   make_image(): calls images.py    |
+-----------------+------------------+   +-----------------+------------------+
                  |                                        |
                  +-------------------+--------------------+
                                      |
                                      v
+--------------------------------------------------------------------------------------------------+
|                                  Core routing and inference                                      |
|                                                                                                  |
|   providers.py:                                    images.py:                                    |
|     PROVIDERS registry (13 providers)                ENGINES (flux-fast, pollinations, etc.)     |
|     ORDER & RECOMMEND routing tables                 AUTO fallback sequence                      |
|     pick() & candidates() filtering                  generate() & remix()                        |
|     cooling() & resting() backoff timers             enhance() prompt expander                   |
|     note_latency() & SLOW_TTFT skips                 _save() image binary + JSON sidecar         |
|     chat_stream() fallback loop                                                                  |
|     opencode CLI provider & sandbox                                                              |
+-------------------+----------------------------------------------------+-------------------------+
                    |                                                    |
                    v                                                    v
+---------------------------------------+    +-----------------------------------------------------+
|           Inference backends          |    |                    state/ storage                   |
+---------------------------------------+    +-----------------------------------------------------+
| * Cloud APIs: NVIDIA, OpenRouter,     |    | * token (0600 secret auth token)                    |
|   GitHub, Hugging Face, Gemini,       |    | * latency.json (EMA TTFT measurements)              |
|   Z.ai, Groq, Cerebras, Mistral,      |    | * model-rest.json (model error backoffs)            |
|   ChatAnywhere                        |    | * provider-rest.json (provider 429/auth backoffs)   |
| * Anonymous Cloud: Kilo, OVHcloud     |    | * images/ (image binaries + JSON sidecars)          |
| * Local Daemon: Ollama (:11434)       |    | * cli-chats/ (persisted terminal sessions)          |
| * CLI Runner: opencode (sandboxed)    |    | * opencode-chat.json, opencode.json, etc.           |
+---------------------------------------+    +-----------------------------------------------------+

+--------------------------------------------------------------------------------------------------+
|                                     Crew subsystem (automation)                                  |
+--------------------------------------------------------------------------------------------------+
|   Systemd Timers / cycle.sh / team.sh                                                            |
|       |                                                                                          |
|       +--> meet.sh <proj>                                                                        |
|       |      Round 1: Claude proposes 4 tasks                                                    |
|       |      Round 2: agy reviews with AGREE / CHANGE / REJECT                                   |
|       |      Round 3: Claude synthesizes agreed task list -> .agent-team/backlog.md              |
|       |                                                                                          |
|       +--> run.sh <claude|agy|free> <proj>                                                       |
|              flock queue/lock -> pick backlog item -> assemble prompt (PLAN.md, PROGRESS.md,     |
|              code graph) -> execute agent -> verify commit -> update PROGRESS.md & graph memory  |
+--------------------------------------------------------------------------------------------------+
```

---

## Three front ends sharing one backend

AGX exposes three separate user interfaces that communicate through the same underlying provider and storage modules.

1. **Terminal client (`agx.py`)**:
   Runs locally or connects remotely via `AGX_URL` and `AGX_TOKEN`. When running locally, it instantiates `Local()`, importing `api.py`, `images.py`, and `providers.py` directly without network overhead. It supports interactive REPL sessions with Rich UI formatting (`agxui.py`), one-shot streaming questions (`agx "question"`), piped input, image generation (`agx img`), image querying (`agx see`), image remixing (`agx remix`), and crew monitoring (`agx crew`).

2. **Web console (`web/app.js` and `dashboard.py`)**:
   A single-page application served from `:8765`. It presents tabs for interactive chat, image creation and gallery review, API documentation, and autonomous crew management. User actions POST to `/action` (handled by `workspace.py`), while chat responses stream over `/stream` using newline-delimited JSON (NDJSON).

3. **OpenAI-compatible HTTP API (`api.py` and `dashboard.py`)**:
   Serves endpoints under `/v1` (`/v1/models`, `/v1/chat/completions`, `/v1/images/generations`, `/v1/images/edits`, `/v1/images`, `/v1/health`). Standard HTTP clients, SDKs (Python `openai`, Node.js), and external CLI agents (such as `opencode`) authenticate with `Authorization: Bearer <token>` and access the exact same model routing and fallback logic.

All three front ends share `providers.py` for model selection and execution, `images.py` for image operations, and the filesystem state inside `state/`.

---

## Model providers and routing logic (providers.py)

`providers.py` serves as the central registry and driver for all text and multimodal inference.

### Provider registry (`PROVIDERS`)

The `PROVIDERS` dictionary defines 15 provider configurations covering four execution types:
- **Free cloud tiers requiring an API key**: `nvidia` (NVIDIA NIM), `openrouter` (OpenRouter `:free` models), `github` (GitHub Models via personal access token), `huggingface` (Hugging Face router), `gemini` (Google AI Studio), `zai` (Zhipu GLM), `groq` (GroqCloud), `cerebras` (Cerebras Cloud), `mistral` (Mistral experiment tier), and `chatanywhere` (free proxy).
- **Cloud endpoints without a key** (`anon: True`): `kilo` (Kilo's gateway, 200 requests an hour, enough to work with) and `ovh` (OVHcloud AI Endpoints, a handful of requests).
- **Local servers** (`local: True`): `ollama` on `127.0.0.1:11434` and `localai` on `127.0.0.1:8080`.
- **CLI-driven provider**: `opencode` (runs OpenCode Zen free models locally via subprocess, `cli: True`).

API keys are loaded from `config.env` by `load_config()` without shell evaluation. Environment variables already present take precedence.

### Tiers and priority orders

Models are categorized into three capability tiers:
- `small`: Fast, low-latency models for classifications, small diffs, and formatting.
- `big`: High-parameter reasoning models for complex questions, planning, and code implementation.
- `vision`: Multimodal models capable of ingesting base64 image inputs.

Each tier maintains a prioritized search order across providers in `ORDER`:
- `ORDER["big"]`: `["nvidia", "groq", "cerebras", "kilo", "opencode", "openrouter", "github", "gemini", "huggingface", "zai", "mistral", "chatanywhere", "ovh", "ollama", "localai"]`.
- `ORDER["small"]`: `["groq", "cerebras", "nvidia", "gemini", "github", "kilo", "opencode", "openrouter", "huggingface", "mistral", "zai", "chatanywhere", "ovh", "ollama", "localai"]`.
- `ORDER["vision"]`: `["nvidia", "ollama", "localai", "gemini", "kilo", "opencode", "github", "huggingface", "ovh", "zai", "openrouter", "groq", "mistral"]`.

### Task-based recommendations (`RECOMMEND`)

The `RECOMMEND` mapping defines specialized routing for six task types:
- `code`: Prefers coding specialists (such as `qwen3-coder-480b`, `devstral`, `nemotron-3-ultra`, `gpt-4.1`). Defaults to `big` tier.
- `reason`: Prefers deep reasoning models (such as `deepseek-r1`, `nemotron-3-ultra`, `glm-5`).
- `vision`: Delegates directly to the `vision` tier ranking.
- `cyber`: Prioritizes privacy by overriding provider order to place local Ollama first: `["ollama", "nvidia", "opencode", ...]`. Target and exploit details do not leave the host when Ollama is available.
- `quick`: Fast answers using the `small` tier.
- `write`: Documentation and clear writing (prefers `gpt-4.1`, `glm-5`, `kimi-k3`).

### Selection mechanism (`pick` and `candidates`)

When routing a request:
1. `models(prov)` fetches available model identifiers (cached on disk in `state/models-<prov>.json` for 6 hours). For static providers (`github`, `chatanywhere`, `zai`), hardcoded catalogs are returned.
2. `candidates(prov, tier, avail)` iterates regular expression patterns listed in `PROVIDERS[prov]["tiers"][tier]`. For each pattern matching available models, it sorts matches using natural version sorting (`natkey`), selects the highest version (e.g. `glm-5.3` over `glm-5.2`), and filters out any model currently resting.
3. For Ollama, `ollama_models()` checks installed model tags against `OLLAMA_DENY` (filtering out uncensored or malware-oriented models) and verifies required capabilities (`vision` vs `completion`).
4. `pick(tier, exclude=(), fast=False)` iterates `ORDER[tier]`. It skips providers that are unconfigured, cooling, or explicitly excluded. If `fast=True`, models flagged as `slow()` are bypassed unless no faster candidate exists.

### Resting and cooling

Failures trigger backoff timers stored on disk to avoid repeated failures:
- **Provider-level cooling (`cool` / `cooling`)**: Written to `state/provider-rest.json`. Triggered when a provider returns HTTP 429 (rate limited) or 401/402/403 (invalid key or exhausted quota). The entire provider is benched for the duration specified in the `Retry-After` header or 3600 seconds.
- **Model-level resting (`rest_model` / `resting`)**: Written to `state/model-rest.json` under the key `<provider>/<model>`. Durations vary by failure type:
  - `DEAD_REST` (24 hours): Triggered on HTTP 404/410, or 403 mentioning the model (model cataloged but unavailable to this account).
  - `STUCK_REST` (30 minutes): Triggered on timeouts, HTTP 5xx server errors, or empty responses.
  - `BUSY_REST` (5 minutes): Triggered when an upstream host returns 429 specifically for that model.

### Latency-aware routing (`SLOW_TTFT`)

`note_latency(prov, model, ttft)` measures the time to first token (TTFT) for every streaming request. It records an exponential moving average (EMA) in `state/latency.json`:
$$\text{TTFT}_{\text{new}} = 0.5 \times \text{TTFT}_{\text{prev}} + 0.5 \times \text{TTFT}_{\text{sample}}$$
Measurements older than 4 hours (`LAT_KEEP`) expire. Models with an average TTFT exceeding `SLOW_TTFT = 20.0` seconds are marked `slow()`. Interactive callers passing `fast=True` skip slow models during initial provider selection.

### Fallback loop (`chat_stream`)

`chat_stream(messages, tier, prefer, temperature)` manages resilient generation:
- Attempts up to 8 alternative provider/model pairings in sequence.
- If a preferred model is provided, it is attempted first; otherwise `pick(tier, exclude=tried, fast=True)` selects the next ready candidate.
- If a candidate times out before emitting its first token (threshold `FIRST_WORD = 45` seconds), returns empty text, or throws a provider error, the model or provider is rested, added to `tried`, and the loop cascades to the next candidate.
- Once the first token is received (`started = True`), routing locks in. If an error occurs mid-stream, the generator yields `("error", ...)` and closes to prevent stitched responses from disparate models.

### OpenCode CLI provider and sandbox

OpenCode Zen models (`opencode/*`) are accessed without API keys via the `opencode` binary:
- `opencode_chat_config()` generates a lockdown configuration at `state/opencode-chat.json`. Zen requires standard agent configurations, so AGX uses OpenCode's built-in `plan` agent while denying tools via `OC_DENY`:
  - `edit`, `webfetch`, `websearch`, `task`, `question`, `external_directory`, `todowrite`, `skill`, `lsp` are all set to `deny`.
  - `bash` permissions allow only `pwd`, denying all shell operations.
- `_opencode_stream_iter()` creates an isolated temporary directory in `state/opencode-chat/chat-<uuid>`.
- Any image parts in the user prompt are extracted from base64, written to disk inside the sandbox, and attached via `-f <file>`.
- The process is executed with `subprocess.Popen` inside its own process group (`start_new_session=True`). A watchdog thread (`threading.Timer`) enforces execution timeouts and terminates the entire process tree with `os.killpg(proc.pid, signal.SIGKILL)` on expiration.

---

## Image generation and remixing (images.py)

`images.py` coordinates text-to-image synthesis, prompt expansion, image remixing, and file storage.

### Engines and auto order

Ten free engines are configured in `ENGINES`, of three kinds:
1. `flux-fast`: FLUX.2 klein 4B on NVIDIA NIM (`black-forest-labs/flux.2-klein-4b`), 2-5 seconds. Requires `NVIDIA_API_KEY`.
2. Hugging Face Spaces (`flux2-dev`, `qwen-image`, `z-image`, `hf-flux`, `sd-turbo`, `krea`, `sd35`, `hidream`): the makers' own demos, through their Gradio API (queue the job, read the event stream, fetch the file). No key; `HF_TOKEN` counts runs against your own daily ZeroGPU quota.
3. `pollinations`: Pollinations.ai default model. Requires no API key.

`AUTO` defines the fallback sequence:
```python
AUTO = ["flux2-dev", "qwen-image", "z-image", "flux-fast", "hf-flux", "sd-turbo", "krea", "sd35",
        "hidream", "pollinations"]
```
When `engine="auto"` is requested, AGX tries the engines in `AUTO` order, leaves out those that are not configured or resting, and starts the next one beside an engine that is slow (`PATIENCE`); the first picture counts. `engine="quick"` puts the fast ones first, for a chat that is waiting.

### Dimensions and aspect ratios

`ASPECTS` maps ratios to fixed dimensions constrained to multiples of 64 and total pixel counts below 1,062,400 (FLUX.2 klein upper limit):
- `1:1`: 1024x1024
- `16:9`: 1344x768
- `9:16`: 768x1344
- `4:3`: 1152x896
- `3:4`: 896x1152
- `3:2`: 1216x832
- `2:3`: 832x1216

### Storage format

Images are persisted in `state/images/`:
- Image file: `<YYYYMMDD-HHMMSS>-<hex>.<png|jpg|webp>`
- Metadata sidecar: `<YYYYMMDD-HHMMSS>-<hex>.json`

The JSON sidecar stores:
```json
{
  "id": "20261015-093000-a1b2c3",
  "file": "20261015-093000-a1b2c3.jpg",
  "url": "/media/20261015-093000-a1b2c3.jpg",
  "width": 1344,
  "height": 768,
  "bytes": 284120,
  "at": "2026-10-15 09:30:00",
  "prompt": "a red fox in snow",
  "final_prompt": "a red fox standing in powdery snow...",
  "engine": "flux-fast",
  "engine_label": "FLUX.2 klein",
  "model": "nvidia/black-forest-labs/flux.2-klein-4b",
  "aspect": "16:9",
  "seed": 142857,
  "seconds": 2.8,
  "source": "web"
}
```

### Prompt enhancement and remixing

- `enhance(prompt)`: Uses a fast model from `providers.py` (`small` tier) to expand a raw concept into a vivid prompt covering subject, composition, style, lighting, and color (under 80 words).
- `remix(image, change, engine, aspect)`: Redraws an existing image with modifications. Because free endpoints do not support image-to-image inpainting, `remix()` converts the image to base64, passes it to a vision model (`tier="vision"`) along with the requested change, and prompts the model to generate a new standalone text-to-image prompt (under 110 words). This prompt is then passed to `generate()`.

---

## API layer (api.py)

`api.py` implements an OpenAI-compatible interface for third-party tools and SDKs.

### Route resolution (`route`)

Incoming model identifiers are mapped to internal routing parameters:
- `agx/auto` (or `auto`, `default`): Resolves to tier `vision` if an image is attached, else tier `big`.
- `agx/<tier>` (`agx/small`, `agx/big`, `agx/vision`): Forces the specified tier.
- `agx/<task>` (`agx/code`, `agx/reason`, `agx/cyber`, etc.): Resolves against `providers.RECOMMEND`. If no image is present, returns the task's tier and preferred model; if an image is present, forces `vision`.
- `<provider>/<model>`: Explicit model targeting (e.g., `opencode/big-pickle`). Verifies provider readiness and returns `(provider, model)`.

### Message cleaning and SSRF protection (`clean`)

`clean(messages)` converts standard OpenAI message payloads into the internal format expected by `providers.py`:
- Trims conversation length to the first 4 system/developer messages and the most recent 40 conversational turns.
- Injects the default AGX system prompt if none is provided.
- Validates total payload size (maximum 400,000 characters).
- Enforces image constraints (maximum 6 images per conversation, maximum 8 MB per image).
- Resolves image sources:
  - Base64 data URLs: Validated via regular expression and decoded to verify image format.
  - Internal gallery references: Paths starting with `/media/` are verified against `images.path_for()`.
  - External HTTP/HTTPS URLs: Fetched using `_fetch(url)`. To prevent Server-Side Request Forgery (SSRF), `_public(host)` resolves the hostname using `socket.getaddrinfo` and verifies that every resolved IP address is globally routable. Private networks (RFC 1918), loopback addresses, link-local addresses, and Carrier-Grade NAT / Tailscale ranges (`100.64.0.0/10`) are rejected. HTTP redirects are inspected manually (`_NoRedirect`) so that every intermediate hop is validated against `_public()`.

### Output formatting

- `stream(body)`: Yields Server-Sent Events (SSE) with `chat.completion.chunk` JSON objects ending with `data: [DONE]\n\n`.
- `completion(body)`: Collects streaming deltas into a single `chat.completion` response containing calculated token usages (`prompt_tokens`, `completion_tokens`, `total_tokens`).

---

## Dashboard server and access control (dashboard.py)

`dashboard.py` runs a multi-threaded HTTP server (`socketserver.ThreadingTCPServer`) on port 8765.

### Request gating and authentication (`_gate`)

Every request passes through `_gate(method)`:
1. **Local verification**: A request is considered local only if `Host` is `localhost` or `127.0.0.1` and no forwarding headers (`X-Forwarded-For`, `X-Forwarded-Host`, `X-Forwarded-Proto`, `Forwarded`, `Tailscale-User-Login`) are present. Local requests have access without entering credentials.
2. **DNS rebinding defense**: If `Host` does not match loopback or the verified Tailscale hostname, the request is rejected with HTTP 403.
3. **Remote access via Tailscale**:
   When published via `tailscale serve`, forwarding headers are present. The server reads allowed hostnames from `state/tailnet-host`. Remote requests must present:
   - A valid `agx_session` cookie (an HMAC-SHA256 signature generated from `TOKEN`), or
   - A valid token in `X-AGX-Token` or `Authorization: Bearer <token>`.
   Unauthenticated browser requests receive an HTTP 303 redirect to `/login`.
4. **Origin checking (`_origin_ok`)**: For POST requests, the `Origin` header must match permitted local or Tailscale hosts to prevent cross-site request forgery.

### Endpoints and dispatch

- `GET /`: Returns `web/index.html` with the session token interpolated into the `<meta name="agx-token">` tag.
- `GET /app.css`, `GET /app.js`: Serves web console assets.
- `GET /media/<file>`: Serves stored images from `state/images/` with immutable caching headers. `images.path_for()` ensures file requests cannot escape the image directory.
- `GET /api`: Emits JSON describing project statuses (`collect()`), available CLI models (`discover_models()`), and configuration settings.
- `POST /action`: Receives JSON commands carrying `X-AGX-Token`:
  - `ws_*`: Delegated to `workspace.ACTIONS` for key testing, key saving, image generation, or gallery management.
  - Crew commands: Dispatches background scripts (`run.sh`, `meet.sh`, `team.sh`, `cycle.sh`, `stop.sh`).
- `POST /stream`: Streams workspace chat replies using newline-delimited JSON (`application/x-ndjson`).
- `/v1/*`: Dispatches to `api.py` handlers.

---

## Persistent state directory (state/)

The `state/` directory maintains persistent runtime information across server restarts:

| Path | Format | Description |
|---|---|---|
| `state/token` | Text | 32-byte secret token generated on first run with permissions mode `0600`. Authenticates API calls and remote dashboard sessions. |
| `state/latency.json` | JSON | Exponential moving average time-to-first-token (TTFT) and sample counts indexed by `<provider>/<model>`. |
| `state/model-rest.json` | JSON | Expiration timestamps for models undergoing temporary backoff due to timeouts, 404s, or upstream rate limits. |
| `state/provider-rest.json` | JSON | Expiration timestamps for entire providers cooling down after account-level HTTP 429 or authentication errors. |
| `state/images/` | Binary & JSON | Stored generated and remixed images (`.png`, `.jpg`, `.webp`) alongside corresponding `.json` metadata sidecars. |
| `state/cli-chats/` | JSON | Saved interactive conversation logs from `agx.py` sessions. |
| `state/opencode.json` | JSON | Generated provider and model configuration passed to the `opencode` CLI worker. |
| `state/opencode-chat.json` | JSON | Restricted sandbox configuration denying tools during `opencode` chat completions. |
| `state/opencode-models.json` | JSON | Cache of models detected via `opencode models`. |
| `state/opencode-chat/` | Directory | Ephemeral scratch folders created for isolated OpenCode CLI chat executions. |
| `state/tailnet-host` | Text | Fully qualified domain name assigned by Tailscale when remote access is enabled. |
| `state/key-tests.json` | JSON | Cached outcomes of manual key test actions executed from the dashboard. |
| `state/models-<prov>.json` | JSON | Six-hour cached model catalogs fetched from provider `/models` endpoints. |

---

## Autonomous crew operations

The crew subsystem coordinates multi-agent autonomous engineering across local git repositories.

### Per-project memory structure (`.agent-team/`)

Every registered project contains an isolated `.agent-team/` directory within its own git repository:
- `PROJECT.md`: Project description and architectural notes.
- `PLAN.md`: Strategic instructions from the human owner. Takes precedence over agent suggestions.
- `PROGRESS.md`: Append-only history of every run, identifying the agent, the commit message, or failure details.
- `backlog.md`: List of tasks formatted as `- [ ]` (todo), `- [~]` (in progress), and `- [x]` (completed).
- `status-<agent>.json`: Live execution status, updated timestamp, process ID, and log file path for monitoring.
- `discussions/`: Markdown transcripts from planning meetings.
- `.lock`: File lock ensuring only one worker accesses the repository at a time.
- `.queue-<agent>`: Non-blocking queue lock preventing multiple runs of the same agent from piling up behind a single timer tick.
- `agents`: Optional allowlist restricting which agents may run on the project.
- `remote`: Pin file specifying the preferred git remote name.

### Worker execution harness (`run.sh`)

`run.sh <claude|agy|free> <project-dir>` manages a single unit of autonomous work:
1. **Concurrency and queue locks**:
   - `flock -n 8` on `.agent-team/.queue-$AGENT`: Exits immediately if a worker for that agent is already waiting.
   - `flock -w 900 9` on `.agent-team/.lock`: Waits up to 15 minutes for any active worker to release the project.
2. **Task acquisition**: Reads the first unfinished `(L)` or untagged task from `backlog.md` and updates `status-$AGENT.json` to state `working`.
3. **Context assembly**: Builds a unified prompt containing:
   - Project-specific rule files (`CLAUDE.md`, `AGENTS.md`, or `GEMINI.md`).
   - The owner's plan from `PLAN.md`.
   - Structural facts from the Neo4j graph memory (`crew/graph/memory.py context`).
   - Standard execution instructions: read `PROJECT.md` and `PROGRESS.md`, claim task by setting `- [~]`, edit code, execute tests, mark `- [x]`, append to `PROGRESS.md`, and commit.
4. **Safety enforcement**: System prompts and wrapper tools enforce strict rules:
   - Deletion commands (`rm`, `rm -rf`, `rmdir`, `shutil.rmtree`) are forbidden.
   - Destructive git actions (`git reset --hard`, `git clean`, force pushes) are forbidden.
   - Modifications outside the project root are prohibited.
   - Commit messages must be plain and imperative, with all AI attribution, co-author tags, and system tool watermarks forbidden.
5. **Tool scoping**:
   - Claude Code runs with an explicit tool allowlist (`--allowedTools` via `permissions.sh`), allowing file edits, project test commands, and git status/diff/commit.
   - `agy` runs with `--dangerously-skip-permissions` constrained by system prompts.
   - `free` worker executes `router.py do`, using free API models to fulfill small `(S)` tasks.
6. **Completion and verification**:
   - Compares git `HEAD` before and after execution.
   - If a new commit exists, appends the commit subject to `PROGRESS.md`, records the commit in the Neo4j graph memory, and records state `done`.
   - If no commit was generated, logs `(no commit)` and records state `nocommit`.
   - Commits any changes made to `PROGRESS.md` itself to maintain a clean working tree.

### Collaborative planning meetings (`meet.sh`)

`meet.sh <project-dir>` executes a three-round planning conference before new tasks are queued:
- **Round 1 (Claude proposes)**: Claude reviews the repository code, existing backlog, `PLAN.md`, and recent progress, then proposes 4 concrete tasks referencing real files.
- **Round 2 (Antigravity challenges)**: Antigravity inspects the actual code and Claude's proposal, responding to each item with `AGREE`, `CHANGE`, or `REJECT` along with technical justifications.
- **Round 3 (Claude concludes)**: Claude evaluates Antigravity's objections and produces a final agreed task list split into fine-grained units (aiming for 12-25 discrete tasks).
- **Output**: The complete debate transcript is archived in `.agent-team/discussions/<stamp>-meeting.md`, and agreed `- [ ]` tasks are appended to `.agent-team/backlog.md`.

### Systemd timer integration

Autonomous cycles are scheduled without human intervention via systemd user units:
- `agent-dashboard.service`: Keeps the web console and API server running continuously.
- `agent-cycle.timer`: Periodically activates `agent-cycle.service`, which runs `cycle.sh`. `cycle.sh` iterates through active repositories in `projects.conf`, triggers `meet.sh` on projects where work has run out, and executes `run.sh` for available workers.

---

## Request walk-throughs

### Walk-through: `agx "hi"`

The diagram below traces the execution of a simple one-shot CLI query:

```
User Shell              agx.py                api.py             providers.py             NVIDIA NIM
    |                     |                     |                     |                        |
    |  agx "hi"           |                     |                     |                        |
    +-------------------->|                     |                     |                        |
    |                     | Local() backend     |                     |                        |
    |                     | one_shot()          |                     |                        |
    |                     | new_chat("auto")    |                     |                        |
    |                     |                     |                     |                        |
    |                     | chat(msgs, "auto")  |                     |                        |
    |                     +-------------------->|                     |                        |
    |                     |                     | clean(messages)     |                        |
    |                     |                     | route("auto")       |                        |
    |                     |                     | -> tier="big"       |                        |
    |                     |                     |                     |                        |
    |                     |                     | chat_stream(msgs)   |                        |
    |                     |                     +-------------------->|                        |
    |                     |                     |                     | pick("big", fast=True) |
    |                     |                     |                     | -> "nvidia", "nemotron"|
    |                     |                     |                     |                        |
    |                     |                     |                     | POST /chat/completions |
    |                     |                     |                     +----------------------->|
    |                     |                     |                     |                        |
    |                     |                     |                     | HTTP 200 Stream        |
    |                     |                     |                     |<-----------------------+
    |                     |                     |                     | First chunk arrives    |
    |                     |                     |                     | note_latency() recorded|
    |                     |                     | yield ("model", m)  |                        |
    |                     |                     |<--------------------+                        |
    |                     | yield ("model", m)  |                     |                        |
    |                     |<--------------------+                     |                        |
    |                     |                     |                     |                        |
    |                     | Render Rich Shimmer |                     |                        |
    |                     |                     | yield ("delta", t)  |                        |
    |                     |                     |<--------------------+                        |
    |                     | yield ("delta", t)  |                     |                        |
    |                     |<--------------------+                     |                        |
    |                     |                     |                     |                        |
    |                     | Update live preview |                     |                        |
    |                     | ...                 | ...                 | ...                    |
    |                     |                     | yield ("done", "")  |                        |
    |                     |                     |<--------------------+                        |
    |                     | Render Markdown     |                     |                        |
    | Prints reply        |                     |                     |                        |
    |<--------------------+                     |                     |                        |
```

1. **Invocation**: The user executes `agx "hi"` in their shell.
2. **Argument parsing**: `agx.py:main()` parses command-line arguments. Flag `-m` defaults to `"auto"`. No subcommands (`img`, `see`, `run`) match, leaving `rest = ["hi"]`.
3. **Backend selection**: `backend(args)` checks for `--remote` and `AGX_URL`. Neither is present, so it instantiates `Local()`, referencing `api`, `images`, and `providers` directly in-process.
4. **Session initialization**: `one_shot()` checks standard input (detecting an interactive terminal with no piped data), creates a new chat structure `s = new_chat("auto")`, and appends the user turn. `messages_for(s)` generates the payload `[{"role": "user", "content": "hi"}]`.
5. **API dispatch**: `Local.chat()` calls `api.py:chat({"model": "auto", "messages": msgs})`.
6. **Request cleaning and routing**:
   - `api.clean()` validates the structure, confirms no image is attached (`has_image = False`), and prepends the standard AGX system prompt.
   - `api.route("auto", has_image=False)` maps `"auto"` without an image to the `big` tier, setting label `agx/auto` and `prefer = None`.
   - `api.chat()` yields metadata events (`"label"`, `"prompt_tokens"`) and delegates to `providers.chat_stream(msgs, tier="big", prefer=None, temperature=0.3)`.
7. **Provider resolution**:
   - `providers.chat_stream()` calls `pick("big", exclude=[], fast=True)`.
   - `pick()` inspects `ORDER["big"]`, finding `nvidia` as the first ready provider.
   - `candidates("nvidia", "big")` evaluates live models against `PROVIDERS["nvidia"]["tiers"]["big"]`. It filters out resting models and verifies that the top candidate is not flagged as `slow()` in `state/latency.json`.
   - `pick()` resolves to `("nvidia", "nvidia/nemotron-3-ultra-...")`.
8. **HTTP streaming**:
   - `call_stream()` sends an HTTP POST request to `https://integrate.api.nvidia.com/v1/chat/completions` with headers `Authorization: Bearer <key>` and `Accept: text/event-stream`.
   - The provider streams Server-Sent Events line by line.
   - On the first data chunk, `chat_stream()` calculates elapsed time, updates `state/latency.json` via `note_latency()`, and yields `("model", "nvidia/nemotron-3-ultra-...")`.
   - Subsequent SSE delta lines yield `("delta", text_chunk)`.
   - On receiving `data: [DONE]`, `chat_stream()` yields `("done", "")`.
9. **Terminal presentation**:
   - `agx.py:stream_reply()` receives the generator events.
   - It initializes `agxui.Shimmer()`, displaying an animated status line while waiting for the first token.
   - As `delta` tokens arrive, it appends them to a text buffer and refreshes a terminal-fitted Rich Markdown view at up to 24 frames per second.
   - When the stream closes, it prints the completed Markdown text, followed by an execution footer showing the model name, response duration, and token count.

---

### Walk-through: Web image mode

The diagram below traces an image generation request submitted from the web dashboard:

```
Browser (app.js)         dashboard.py          workspace.py            images.py               NVIDIA GenAI
       |                       |                     |                     |                        |
       | POST /action          |                     |                     |                        |
       | (ws_image, prompt)    |                     |                     |                        |
       +---------------------->|                     |                     |                        |
       |                       | _gate(): verify     |                     |                        |
       |                       | Host & X-AGX-Token  |                     |                        |
       |                       |                     |                     |                        |
       |                       | do_action()         |                     |                        |
       |                       +-------------------->|                     |                        |
       |                       |                     | make_image()        |                        |
       |                       |                     +-------------------->|                        |
       |                       |                     |                     | generate()             |
       |                       |                     |                     | AUTO: try "flux-fast"  |
       |                       |                     |                     |                        |
       |                       |                     |                     | POST /genai/flux...    |
       |                       |                     |                     +----------------------->|
       |                       |                     |                     |                        |
       |                       |                     |                     | HTTP 200 JSON (base64) |
       |                       |                     |                     |<-----------------------+
       |                       |                     |                     |                        |
       |                       |                     |                     | _save(): write disk    |
       |                       |                     |                     | .jpg and .json sidecar |
       |                       |                     | Returns meta dict   |                        |
       |                       |                     |<--------------------+                        |
       |                       | Returns JSON        |                     |                        |
       |                       |<--------------------+                     |                        |
       | HTTP 200 {ok, image}  |                     |                     |                        |
       |<----------------------+                     |                     |                        |
       |                       |                     |                     |                        |
       | Render card in chat   |                     |                     |                        |
       |                       |                     |                     |                        |
       | GET /media/<file>.jpg |                     |                     |                        |
       +---------------------->|                     |                     |                        |
       |                       | images.path_for()   |                     |                        |
       |                       | Streams raw bytes   |                     |                        |
       | Image binary display  |                     |                     |                        |
       |<----------------------+                     |                     |                        |
```

1. **User interaction**: On the web dashboard (`web/app.js`), the user sets the composer to "Image" mode, selects aspect ratio `16:9`, types `"a red lighthouse at dawn"`, and clicks Send.
2. **Client dispatch**: `web/app.js:wsSend()` detects image mode and calls `imgSend()`. It appends the user prompt and a placeholder pending card to `WS.log`, starts an elapsed-time ticker, and issues a `fetch` POST to `/action` with headers `Content-Type: application/json` and `X-AGX-Token: <token>`.
3. **Dashboard gatekeeper**:
   - `dashboard.py:do_POST()` intercepts the request.
   - `_gate("POST")` validates the connection. For local requests, it confirms loopback addressing; for remote requests, it validates forwarding headers and the active session cookie.
   - `_token_ok()` verifies the secret token against `state/token` via `hmac.compare_digest`.
   - `_origin_ok()` confirms the request originated from an allowed origin.
   - The JSON body is parsed and dispatched to `do_action(body)`.
4. **Workspace dispatch**: `do_action()` identifies prefix `ws_` and routes to `workspace.ACTIONS["ws_image"](body)` (`workspace.py:make_image`).
5. **Generation logic**:
   - `workspace.make_image()` notes that `remix` is null and invokes `images.py:generate(prompt="a red lighthouse at dawn", engine="auto", aspect="16:9", improve=False, source="web")`.
   - `images.generate()` resolves dimensions for `16:9` from `ASPECTS` (`1344x768`) and generates a random seed.
   - With `engine="auto"`, it goes through `AUTO`; in this example the Spaces before `flux-fast` are resting after a busy day.
   - It checks `ready("flux-fast")` (verifying `NVIDIA_API_KEY` is present) and confirms the engine is not resting in `state/model-rest.json`.
   - It calls `_draw("flux-fast", ...)` which invokes `_nvidia()`.
6. **Inference call**:
   - `_nvidia()` constructs an HTTP request to `https://ai.api.nvidia.com/v1/genai/black-forest-labs/flux.2-klein-4b` with the prompt, dimensions, and seed.
   - NVIDIA NIM executes inference and returns a JSON response containing base64-encoded image data in `artifacts[0].base64`.
   - `_nvidia()` decodes the payload into raw bytes.
7. **Storage to disk**:
   - `images._save()` receives the binary data.
   - It identifies the format as JPEG from the magic bytes (`\xff\xd8\xff`).
   - It generates a timestamped identifier (e.g. `20261015-093512-4f8a12`).
   - It writes `state/images/20261015-093512-4f8a12.jpg`.
   - It creates the metadata dictionary including prompt, aspect ratio, seed, byte count, dimensions, and generation duration, and writes `state/images/20261015-093512-4f8a12.json`.
8. **Action response**:
   - `images.generate()` returns the metadata object to `workspace.make_image()`.
   - `workspace.make_image()` returns `{"ok": True, "image": meta, "msg": "drawn by FLUX.2 klein in 3.1 s"}`.
   - `dashboard.py` serializes this result as JSON and returns HTTP 200 to the browser.
9. **UI update and media retrieval**:
   - `web/app.js:imgSend()` receives the response, clears the pending timer, updates the assistant card with the image URL (`/media/20261015-093512-4f8a12.jpg`), and saves the chat history.
   - The browser encounters `<img src="/media/20261015-093512-4f8a12.jpg">` and issues an HTTP GET to `/media/...`.
   - `dashboard.py:do_GET()` parses the `/media/` prefix and validates the filename against `images.path_for()`.
   - `images.path_for()` ensures the filename matches the strict naming pattern and exists inside `state/images/`.
   - `dashboard.py` returns HTTP 200 with `Content-Type: image/jpeg`, `Cache-Control: private, max-age=31536000, immutable`, and the raw image bytes.
   - The image renders in the browser chat thread and appears in the gallery view.

---

## AGX Modular Layer Architecture (`agx_env/`)

AGX introduces clean cross-platform architectural layers under `agx_env/` beside the modules in `src/`:

```
+-----------------------------------------------------------------------+
| Layer 6: Interfaces      (agx.py, agxui.py, web/, desktop_hud.py,     |
|                           voice_runtime.py, dashboard.py, api.py)     |
+-----------------------------------------------------------------------+
| Layer 5: Automation      (agx_env/automation/job_runner.py,           |
|                           routines.py, watchers.py, browser.py, mcp)  |
+-----------------------------------------------------------------------+
| Layer 4: Agent Env       (agx_env/agents/coding.py, agent.py,         |
|                           agentsys.py, workspaces_os.py)              |
+-----------------------------------------------------------------------+
| Layer 3: Intelligence    (agx_env/intelligence/{dag,workforce,        |
|                           knowledge_utils}.py, supervisor.py)         |
+-----------------------------------------------------------------------+
| Layer 2: AI Runtime      (providers.py, voice.py, images.py,          |
|                           CircuitBreaker, LimitLearner)               |
+-----------------------------------------------------------------------+
| Layer 1: AGX Core        (agx_env/core/{paths,config,net,locks,       |
|                           events,security,resilience,lifecycle}.py)   |
+-----------------------------------------------------------------------+
| Layer 7: Platform Adapt  (agx_env/platforms/{detect,process,system,   |
|                           gpu,audio,sandbox,desktop,windows_uia}.py)  |
+-----------------------------------------------------------------------+
```

- **Zero Core OS Assumptions**: Platform-specific APIs (`Win32JobObject`, `SendInput`, `bwrap`, `/proc/meminfo`, `GlobalMemoryStatusEx`, `SAPI.SpVoice`, `pw-record`) are strictly isolated inside `agx_env/platforms/`.
- **Central Security & Lifecycle**: `security.py`, `hud.py`, `api.py`, and `browser.py` delegate directly to `agx_env/core/` singletons (`check_tool_policy`, `validate_http_url`, `request_cancel`, `LIFECYCLE.health_report()`).

