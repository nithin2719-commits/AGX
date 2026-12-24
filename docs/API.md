# AGX HTTP API reference

AGX provides an OpenAI-compatible HTTP API served by `dashboard.py` under the `/v1` prefix. The API acts as a gateway that routes requests to local models (such as Ollama) and free-tier cloud providers, handling model selection, fallback, image generation, and multimodal chat.

## Base URL and authentication

### Base URL

By default, the server listens on loopback port `8765`:

```
http://127.0.0.1:8765/v1
```

The port can be overridden by setting the `AGX_PORT` environment variable before starting `dashboard.py`.

When connecting locally without forwarding headers, the `Host` header must resolve to `localhost` or `127.0.0.1`. Requests presenting any other host name are rejected with HTTP 403 to prevent DNS rebinding attacks.

### Remote access over Tailscale

Remote access is supported over Tailscale via `scripts/tailnet.sh`, which runs `tailscale serve` to proxy `https://<machine>.<tailnet>.ts.net` to the local port.

When proxying:
- `tailscale serve` injects forwarding headers (`X-Forwarded-Host`, `X-Forwarded-Proto`, `Forwarded`, `Tailscale-User-Login`).
- The server reads permitted hostnames from `state/tailnet-host`.
- If the incoming forwarded host does not match an entry in `state/tailnet-host`, the server denies the request with HTTP 403 (`{"ok": false, "msg": "host not allowed"}`).
- The base URL for remote API access is:

```
https://<machine>.<tailnet>.ts.net/v1
```

### Authentication

All endpoints under `/v1` require authentication using the AGX token. The token is generated on initial setup, stored in `state/token` with mode `0600`, and contains a minimum of 32 characters.

Clients may send the token in either of two headers:

1. Standard HTTP Authorization header:
   ```http
   Authorization: Bearer <token>
   ```
2. Custom AGX header:
   ```http
   X-AGX-Token: <token>
   ```

Requests with missing or invalid tokens receive an HTTP 401 response:

```json
{
  "error": {
    "message": "send the AGX token as 'Authorization: Bearer <token>'",
    "type": "invalid_api_key"
  }
}
```

## Model naming scheme

The API accepts virtual alias models, task-specific aliases, tier names, and explicit provider-qualified model identifiers.

| Model identifier | Target / behavior |
|---|---|
| `agx/auto` (or `auto`, `default`, `""`) | Selects the best free model. Routes to `vision` tier if images are present, otherwise routes to `big` tier. |
| `agx/<tier>` | Routes to a specific capacity tier: `agx/small`, `agx/big`, or `agx/vision`. |
| `agx/<task>` | Routes to a task profile defined in `RECOMMEND`: `agx/code`, `agx/reason`, `agx/cyber`, `agx/quick`, `agx/write`. |
| `<provider>/<model>` | Targets a specific model from a ready provider (for example, `opencode/big-pickle` or `nvidia/qwen/qwen3-coder-480b`). |

### Virtual tiers

AGX organizes text models into three tiers:

- `small`: Fast models for short answers, classifications, and small edits. Prioritizes providers like Groq, Cerebras, NVIDIA, Gemini, and GitHub Models.
- `big`: High-capacity models for complex reasoning, planning, and coding. Prioritizes providers like NVIDIA NIM, OpenCode Zen, OpenRouter, GitHub Models, Gemini, and Hugging Face.
- `vision`: Multimodal models capable of inspecting images, diagrams, and screenshots. Prioritizes Ollama (local), NVIDIA, Gemini, OpenCode, and GitHub Models.

### Task aliases

Task aliases match requests against priority patterns across active providers:

- `agx/code`: Uses the `big` tier, preferring models such as Qwen Coder, North Mini Code, Devstral, Nemotron 3 Ultra, GPT-4.1, and GLM-5.
- `agx/reason`: Uses the `big` tier, preferring reasoning models such as DeepSeek R1, Nemotron 3 Ultra, GLM-5, GPT-4.1, and Kimi.
- `agx/cyber`: Uses the `big` tier for security analysis, reverse engineering, and CTF tasks. Prioritizes local execution first (`ollama`) so sensitive target data does not leave the host.
- `agx/quick`: Uses the `small` tier for fast responses.
- `agx/write`: Uses the `big` tier, preferring models tuned for prose, documentation, and summaries (such as GPT-4.1, GLM-5, Kimi, and GPT-4o).

### Image override rule

If a request to `agx/auto`, `agx/<tier>`, or `agx/<task>` contains an image in any user message, AGX automatically overrides the requested tier to `vision`.

### Pinned provider models

Any model returned by `GET /v1/models` in the format `<provider>/<model>` can be targeted directly. If the provider is not ready (missing API key or offline), the server returns HTTP 400:

```json
{
  "error": {
    "message": "<Provider Label> is not ready (no key, or not running)",
    "type": "invalid_request_error",
    "code": 400
  }
}
```

If an unknown model name is requested, the server returns HTTP 404:

```json
{
  "error": {
    "message": "unknown model '<name>'; GET /v1/models lists them",
    "type": "model_not_found",
    "code": 404
  }
}
```

## Endpoints

### List models

Returns all models available through the gateway, including virtual aliases, ready provider models, and image generation engines.

- **Method**: `GET`
- **Path**: `/v1/models`
- **Headers**: `Authorization: Bearer <token>`

#### Response

```json
{
  "object": "list",
  "data": [
    {
      "id": "agx/auto",
      "object": "model",
      "created": 0,
      "owned_by": "agx",
      "description": "best free model for the job, with automatic fallback"
    },
    {
      "id": "agx/small",
      "object": "model",
      "created": 0,
      "owned_by": "agx",
      "description": "the small tier"
    },
    {
      "id": "agx/big",
      "object": "model",
      "created": 0,
      "owned_by": "agx",
      "description": "the big tier"
    },
    {
      "id": "agx/vision",
      "object": "model",
      "created": 0,
      "owned_by": "agx",
      "description": "the vision tier"
    },
    {
      "id": "agx/code",
      "object": "model",
      "created": 0,
      "owned_by": "agx",
      "description": "Writing, refactoring and fixing code"
    },
    {
      "id": "opencode/big-pickle",
      "object": "model",
      "created": 0,
      "owned_by": "opencode",
      "tiers": ["big"]
    },
    {
      "id": "flux-fast",
      "object": "model",
      "created": 0,
      "owned_by": "agx-images",
      "description": "FLUX.2 klein image engine (fast, 2-5 s)",
      "ready": true
    }
  ]
}
```

---

### Chat completions

Generates a model response for a list of conversation messages. Supports text, image inputs, streaming via Server-Sent Events (SSE), and automatic fallback across providers.

- **Method**: `POST`
- **Path**: `/v1/chat/completions`
- **Headers**:
  - `Authorization: Bearer <token>`
  - `Content-Type: application/json`

#### Request body parameters

| Parameter | Type | Default | Description |
|---|---|---|---|
| `messages` | array | Required | A non-empty list of message objects. |
| `model` | string | `"agx/auto"` | Model identifier, alias, or provider model. |
| `stream` | boolean | `false` | When `true`, streams partial message deltas using SSE. |
| `temperature` | number | `0.3` | Sampling temperature, passed to the model. |
| `tools` | array | none | Functions of your own that the model may call; see [your own tools](#your-own-tools). |
| `tool_choice` | string \| object | `"auto"` | `"auto"`, `"none"`, `"required"`, or one function by its name. |
| `stream_options` | object | none | `{"include_usage": true}` adds a last event with the token counts. |

#### Your own tools

Send `tools` the way OpenAI's API takes them. AGX asks a free model that can use tools, and falls back to the next one when it is busy. The model's calls come back to you as `tool_calls`; you run them and send the results as `role: "tool"` messages. AGX runs none of them, and its own tools (web search, files and so on) are not mixed in. Up to 128 functions, and the last 400 messages of a chat are kept.

This is what coding tools need, so they can use AGX as their model. For [opencode](https://opencode.ai), save this as `opencode.json` in your project or in `~/.config/opencode/`, put your token in, and run `opencode run -m agx/agx/auto "..."`:

```json
{
  "$schema": "https://opencode.ai/config.json",
  "provider": {
    "agx": {
      "npm": "@ai-sdk/openai-compatible",
      "name": "AGX",
      "options": {"baseURL": "http://127.0.0.1:8765/v1", "apiKey": "the text in ~/agx/state/token"},
      "models": {"agx/auto": {"name": "AGX auto", "tool_call": true}}
    }
  }
}
```

Other tools that take an "OpenAI-compatible" address and key work the same way.

#### Message formatting and filtering

Each message must be a JSON object containing:
- `role`: One of `"system"`, `"developer"`, `"user"`, `"assistant"` or `"tool"`. Developer messages are normalized to `"system"`. A tool result needs the assistant message with its call before it; one without is left out. Any other role is ignored.
- `content`: Either a string or an array of content parts.

Input filtering rules applied by the server:
- Instructions are retained: up to the first 4 system/developer messages are kept.
- Conversation history is capped: the most recent 40 non-system messages are preserved (400 with `tools`).
- If no system message is provided in the input, the server prepends its default system prompt:
  `"You are AGX, a helpful, precise assistant. Answer concisely in Markdown. Put any code in fenced code blocks with a language tag, and use tables or lists when they help."`
- At least one message with `role: "user"` must be present.
- Total text length across all retained messages must not exceed 400,000 characters.

#### Image inputs

Images can be supplied inside user messages using an array for `content`:

```json
{
  "role": "user",
  "content": [
    {
      "type": "text",
      "text": "What does this diagram show?"
    },
    {
      "type": "image_url",
      "image_url": {
        "url": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUg..."
      }
    }
  ]
}
```

Accepted image formats and sources:
- Base64 data URLs: `data:image/png;base64,...`, `data:image/jpeg;base64,...`, `data:image/webp;base64,...`, `data:image/gif;base64,...`
- Internal gallery paths: `/media/<filename>` (for example, `/media/20261015-092500-abcdef.png`)
- Public HTTP/HTTPS URLs: Fetched server-side subject to SSRF validation rules.

Image constraints:
- Only user messages may contain images. If images are attached to other roles, they are discarded.
- A maximum of 6 images are allowed per conversation.
- Maximum image size is 8 MB (8,388,608 bytes).

#### Non-streaming response

When `stream` is `false` or omitted, the endpoint returns an HTTP 200 response with a JSON body:

```json
{
  "id": "chatcmpl-agx-4a7b9c1d2e3f4a5b6c7d",
  "object": "chat.completion",
  "created": 1718000000,
  "model": "nvidia/nvidia/nemotron-3-ultra-550b-a55b",
  "choices": [
    {
      "index": 0,
      "message": {
        "role": "assistant",
        "content": "The architecture diagram illustrates a three-tier web application."
      },
      "finish_reason": "stop"
    }
  ],
  "usage": {
    "prompt_tokens": 42,
    "completion_tokens": 12,
    "total_tokens": 54
  },
  "system_fingerprint": "agx"
}
```

If an upstream error occurs after text generation has already started, the server appends `"\n\n[cut off: <error>]"` to `content` and sets `finish_reason` to `"length"`.

#### Streaming response

When `stream` is `true`, the server responds with `Content-Type: text/event-stream; charset=utf-8` and flushes chunk events as tokens arrive from the upstream provider.

Event stream progression:

1. Initial role chunk:
   ```
   data: {"id": "chatcmpl-agx-4a7b9c1d2e3f4a5b6c7d", "object": "chat.completion.chunk", "created": 1718000000, "model": "nvidia/nvidia/nemotron-3-ultra-550b-a55b", "system_fingerprint": "agx", "choices": [{"index": 0, "delta": {"role": "assistant", "content": ""}, "finish_reason": null}]}

   ```

2. Subsequent delta chunks:
   ```
   data: {"id": "chatcmpl-agx-4a7b9c1d2e3f4a5b6c7d", "object": "chat.completion.chunk", "created": 1718000000, "model": "nvidia/nvidia/nemotron-3-ultra-550b-a55b", "system_fingerprint": "agx", "choices": [{"index": 0, "delta": {"content": "Hello"}, "finish_reason": null}]}

   ```

3. Completion chunk:
   ```
   data: {"id": "chatcmpl-agx-4a7b9c1d2e3f4a5b6c7d", "object": "chat.completion.chunk", "created": 1718000000, "model": "nvidia/nvidia/nemotron-3-ultra-550b-a55b", "system_fingerprint": "agx", "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}

   ```

4. Stream terminator:
   ```
   data: [DONE]

   ```

If an error interrupts an active stream, the server emits an error chunk before terminating:

```
data: {"error": {"message": "the reply was cut off: connection reset", "type": "server_error"}}

data: [DONE]

```

---

### Image generations

Generates new images from a text prompt using one of the available image engines.

- **Method**: `POST`
- **Path**: `/v1/images/generations`
- **Headers**:
  - `Authorization: Bearer <token>`
  - `Content-Type: application/json`

#### Request body parameters

| Parameter | Type | Default | Description |
|---|---|---|---|
| `prompt` | string | Required | Description of the desired image. Truncated to 2000 characters. |
| `model` | string | `"auto"` | An engine from the [table below](#supported-engines), or `"auto"`. |
| `aspect` | string | `"1:1"` | Aspect ratio: `"1:1"`, `"16:9"`, `"9:16"`, `"4:3"`, `"3:4"`, `"3:2"`, `"2:3"`. |
| `size` | string | Optional | Dimensions formatted as `"<width>x<height>"`. Converted to the nearest supported aspect ratio if `aspect` is not specified. |
| `n` | integer | `1` | Number of images to generate (clamped between 1 and 4). |
| `seed` | integer | Random | Random seed. For `n > 1`, seed increments by 1 for each successive image. |
| `enhance` | boolean | `false` | When `true`, rewrites the prompt into a detailed prompt (up to 80 words) using a fast text model before drawing. |
| `response_format` | string | `"b64_json"` | Output format: `"b64_json"` (base64 string) or `"url"` (absolute image URL). |

#### Response

Every generated image is automatically saved to `state/images` with a corresponding JSON sidecar metadata file and served under `/media/<filename>`.

```json
{
  "created": 1718000000,
  "data": [
    {
      "b64_json": "iVBORw0KGgoAAAANSUhEUgAA...",
      "revised_prompt": "A modern minimalist living room with floor to ceiling windows, oak floors, soft natural morning light, cinematic framing.",
      "agx": {
        "id": "20261015-092500-a1b2c3",
        "url": "/media/20261015-092500-a1b2c3.png",
        "engine": "flux-fast",
        "model": "nvidia/black-forest-labs/flux.2-klein-4b",
        "width": 1344,
        "height": 768,
        "seed": 428910,
        "seconds": 2.8
      }
    }
  ]
}
```

When `response_format` is set to `"url"`, the output replaces `b64_json` with `url`:

```json
{
  "created": 1718000000,
  "data": [
    {
      "url": "http://127.0.0.1:8765/media/20261015-092500-a1b2c3.png",
      "revised_prompt": "A modern minimalist living room...",
      "agx": {
        "id": "20261015-092500-a1b2c3",
        "url": "/media/20261015-092500-a1b2c3.png",
        "engine": "flux-fast",
        "model": "nvidia/black-forest-labs/flux.2-klein-4b",
        "width": 1344,
        "height": 768,
        "seed": 428910,
        "seconds": 2.8
      }
    }
  ]
}
```

---

### Image edits

Redraws an image with specified modifications. Because free endpoints do not support direct pixel inpainting, AGX implements edits as a **JSON remix**:

1. A vision model (`tier="vision"`) inspects the input image and the requested change.
2. The vision model outputs a single cohesive text prompt (up to 110 words) describing the original scene with the requested change applied.
3. The resulting prompt is sent to the designated image engine to produce the final image.

- **Method**: `POST`
- **Path**: `/v1/images/edits`
- **Headers**:
  - `Authorization: Bearer <token>`
  - `Content-Type: application/json`

#### Request body parameters

| Parameter | Type | Default | Description |
|---|---|---|---|
| `image` | string \| object \| array | Required | Base64 data URL (`data:image/...;base64,...`) or gallery path (`/media/<filename>`). Can also be passed as `{"url": "..."}` or a 1-element list. |
| `prompt` | string | Required | Description of the modification to apply. |
| `model` | string | `"auto"` | Image engine identifier or `"auto"`. |
| `aspect` | string | Source aspect | Aspect ratio. If omitted, matches the aspect ratio of the input image. |
| `response_format` | string | `"b64_json"` | Output format: `"b64_json"` or `"url"`. |

#### Response

Returns the standard OpenAI image data structure containing 1 image in the `data` array with `revised_prompt` and `agx` metadata.

---

### Image gallery

Returns the catalog of generated and remixed images stored in `state/images`, ordered newest first.

- **Method**: `GET`
- **Path**: `/v1/images`
- **Headers**: `Authorization: Bearer <token>`

#### Response

```json
{
  "object": "list",
  "data": [
    {
      "id": "20261015-092500-a1b2c3",
      "file": "20261015-092500-a1b2c3.png",
      "url": "/media/20261015-092500-a1b2c3.png",
      "width": 1344,
      "height": 768,
      "bytes": 1420512,
      "at": "2026-10-15 09:25:00",
      "prompt": "sunset over mountain lake",
      "final_prompt": "sunset over mountain lake",
      "engine": "flux-fast",
      "engine_label": "FLUX.2 klein",
      "model": "nvidia/black-forest-labs/flux.2-klein-4b",
      "aspect": "16:9",
      "seed": 91827364,
      "seconds": 2.4,
      "source": "api"
    }
  ]
}
```

The gallery endpoint returns up to the 200 most recent images. Binary image files can be retrieved directly at the returned `/media/<filename>` paths.

---

### Health check

Reports the current operational readiness of all configured providers, tier mappings, and image generation engines.

- **Method**: `GET`
- **Path**: `/v1/health`
- **Headers**: `Authorization: Bearer <token>`

#### Response

```json
{
  "ok": true,
  "providers": {
    "nvidia": true,
    "openrouter": false,
    "github": true,
    "huggingface": false,
    "chatanywhere": false,
    "kilo": true,
    "ovh": true,
    "gemini": false,
    "zai": false,
    "groq": true,
    "cerebras": false,
    "mistral": false,
    "opencode": true,
    "ollama": true
  },
  "tiers": {
    "small": "groq/openai/gpt-oss-20b",
    "big": "nvidia/nvidia/nemotron-3-ultra-550b-a55b",
    "vision": "ollama/agx-vision"
  },
  "images": {
    "flux2-dev": true,
    "qwen-image": true,
    "z-image": true,
    "flux-fast": true,
    "hf-flux": false,
    "sd-turbo": true,
    "krea": true,
    "sd35": true,
    "hidream": true,
    "pollinations": true
  }
}
```

- `providers`: Boolean readiness flag for each provider. Local Ollama checks server connectivity; cloud providers check if their API key is set; providers that need no key (Kilo, OVHcloud) return `true`.
- `tiers`: The currently resolved `<provider>/<model>` selected for each tier.
- `images`: Readiness status for each engine (engine is configured with credentials and not currently cooling down or resting).

## Image engines and aspect ratios

### Supported engines

Ten free engines. Those on a Hugging Face Space run on the makers' own free demos, need no key and share Hugging Face's daily quota (`HF_TOKEN` raises it):

| Engine ID | Model name | Provider | Requirements | Performance |
|---|---|---|---|---|
| `flux2-dev` | FLUX.2 dev (32B) | Hugging Face Space | None | About 40 seconds. The most detail. |
| `qwen-image` | Qwen-Image 2512 (20B) | Hugging Face Space | None | About 45 seconds. Best with words in the picture. |
| `z-image` | Z-Image Turbo | Hugging Face Space | None | About 10 seconds. Sharp. |
| `flux-fast` | `black-forest-labs/flux.2-klein-4b` | NVIDIA NIM | `NVIDIA_API_KEY` | Fast (2–5 seconds). Max 1,062,400 pixels. |
| `pollinations` | `default` | Pollinations | None (anonymous) | Fast (few seconds). Lower detail. |
| `hf-flux` | `black-forest-labs/FLUX.1-schnell` | Hugging Face Space | None (`HF_TOKEN` raises the daily ZeroGPU quota) | About 6 seconds. Returns WebP. |
| `sd-turbo` | Stable Diffusion 3.5 Large Turbo | Hugging Face Space | None | About 7 seconds. |
| `krea` | FLUX.1 Krea dev | Hugging Face Space | None | About 25 seconds. Photographic look. |
| `sd35` | Stable Diffusion 3.5 Large | Hugging Face Space | None | About 25 seconds. Good with text. |
| `hidream` | HiDream I1 dev | Hugging Face Space | None | About 50 seconds. Very detailed. |

NVIDIA switched FLUX.1 dev off on 6 December 2026; a request for `flux-dev` is answered by `flux2-dev`.

### Automatic engine fallback

With `model: "auto"` the engines are tried in this order: `flux2-dev`, `qwen-image`, `z-image`, `flux-fast`, `hf-flux`, `sd-turbo`, `krea`, `sd35`, `hidream`, `pollinations`. When one has not answered after 45 seconds the next one
starts beside it, and the first picture counts.

If a specific engine is requested, that engine is attempted first; if it fails or is resting, AGX falls back through the remaining engines in the auto list.

When an engine encounters rate limits or upstream errors, it enters a temporary cooldown:
- HTTP 401, 402, 403, 404: Rests for 3,600 seconds (1 hour).
- Timeouts, network errors, HTTP 429, HTTP 5xx: Rests for 300 seconds (5 minutes).

### Aspect ratios and dimensions

Dimensions are constrained to multiples of 64 and total pixel counts below 1,062,400 to satisfy FLUX.2 klein requirements:

| Aspect ratio | Dimensions (width x height) | Total pixels |
|---|---|---|
| `1:1` | 1024 x 1024 | 1,048,576 |
| `16:9` | 1344 x 768 | 1,032,192 |
| `9:16` | 768 x 1344 | 1,032,192 |
| `4:3` | 1152 x 896 | 1,032,192 |
| `3:4` | 896 x 1152 | 1,032,192 |
| `3:2` | 1216 x 832 | 1,011,712 |
| `2:3` | 832 x 1216 | 1,011,712 |

When an arbitrary `size` parameter (such as `"1920x1080"`) is passed, AGX maps it to the closest supported aspect ratio using `nearest_aspect(w, h)`.

## Limits and security rules

### Size and count limits

- **HTTP request body**: Maximum 12,000,000 bytes (12 MB). Exceeding this limit returns HTTP 413 (`body too large`).
- **Images per request**: Maximum 6 images in conversation history. Exceeding this returns HTTP 400 (`at most 6 images per conversation`).
- **Image file size**: Maximum 8 MB (8,388,608 bytes). Exceeding this returns HTTP 413 (`image too large (8 MB max)`).
- **Conversation text**: Maximum 400,000 characters total across all messages. Exceeding this returns HTTP 413 (`conversation too long`).
- **Image prompt length**: Image generation prompts are truncated to 2,000 characters.
- **Images per generation call (`n`)**: Clamped between 1 and 4.

### Public-URL validation (SSRF prevention)

When an image input provides an `http://` or `https://` URL, the server fetches the image directly. To prevent Server-Side Request Forgery (SSRF) against internal services, LAN infrastructure, and Tailscale endpoints, the server validates every network target:

1. **Protocol check**: Only `http` and `https` schemes are accepted.
2. **DNS address inspection**: The target host name is resolved using `socket.getaddrinfo`. Every resolved IP address is verified.
3. **Network rejection**: The request is aborted if any resolved IP belongs to:
   - Private networks (RFC 1918: `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`)
   - Loopback addresses (`127.0.0.0/8`, `::1`)
   - Link-local addresses (`169.254.0.0/16`, `fe80::/10`)
   - Multicast, reserved, or unspecified addresses
   - Carrier-Grade NAT (CGNAT) address space (`100.64.0.0/10`), which covers Tailscale internal IPs
4. **Redirect enforcement**: Up to 4 HTTP redirects (301, 302, 303, 307, 308) are followed manually. Each redirect destination is independently subjected to the same IP validation check.
5. **Timeout and content inspection**: Fetch timeout is 20 seconds. The downloaded byte stream must sniff to a valid PNG, JPEG, WebP, or GIF image header.

If an address fails validation or cannot be fetched, the server returns HTTP 400:

```json
{
  "error": {
    "message": "image URLs must point at a public http(s) address",
    "type": "invalid_request_error",
    "code": 400
  }
}
```

## Error handling and status codes

### Error response format

Errors follow the standard OpenAI format:

```json
{
  "error": {
    "message": "human-readable description of what failed",
    "type": "invalid_request_error",
    "code": 400
  }
}
```

### HTTP status codes

| HTTP code | Error type | Description |
|---|---|---|
| `400` | `invalid_request_error` | Missing required parameters, malformed JSON, invalid base64 data, unsupported image format, SSRF target blocked, or > 6 images. |
| `401` | `invalid_api_key` | Missing or incorrect token in `Authorization` or `X-AGX-Token`. |
| `403` | (dashboard format) | Forwarded host not present in `state/tailnet-host`, or disallowed origin. The body is `{"ok": false, "msg": "..."}`. |
| `404` | `model_not_found` / `not_found` | Unrecognized model identifier or unknown endpoint route. |
| `413` | `invalid_request_error` | Image exceeds 8 MB, or conversation text exceeds 400,000 characters. A request body over 12 MB is refused earlier, in the dashboard format `{"ok": false, "msg": "body too large"}`. |
| `415` | (dashboard format) | `Content-Type` is not `application/json` on POST endpoints: `{"ok": false, "msg": "send application/json"}`. |
| `500` | `server_error` | Internal server exception. |
| `503` | `server_error` | All candidate models or image engines failed, timed out, or are resting. |

## Code examples

### cURL

#### Chat completion

```bash
curl -X POST http://127.0.0.1:8765/v1/chat/completions \
  -H "Authorization: Bearer $(cat state/token)" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "agx/auto",
    "messages": [
      {"role": "user", "content": "Explain how systemd timers compare to cron jobs."}
    ],
    "temperature": 0.2
  }'
```

#### Streaming chat completion

```bash
curl -N -X POST http://127.0.0.1:8765/v1/chat/completions \
  -H "Authorization: Bearer $(cat state/token)" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "agx/auto",
    "stream": true,
    "messages": [
      {"role": "user", "content": "Write a bash script to monitor disk space."}
    ]
  }'
```

#### Chat with an image

```bash
IMAGE_B64=$(base64 -w 0 screenshot.png)

curl -X POST http://127.0.0.1:8765/v1/chat/completions \
  -H "Authorization: Bearer $(cat state/token)" \
  -H "Content-Type: application/json" \
  -d "{
    \"model\": \"agx/vision\",
    \"messages\": [
      {
        \"role\": \"user\",
        \"content\": [
          {\"type\": \"text\", \"text\": \"Describe any layout or alignment issues in this screenshot.\"},
          {
            \"type\": \"image_url\",
            \"image_url\": {\"url\": \"data:image/png;base64,${IMAGE_B64}\"}
          }
        ]
      }
    ]
  }"
```

#### Image generation

```bash
curl -X POST http://127.0.0.1:8765/v1/images/generations \
  -H "Authorization: Bearer $(cat state/token)" \
  -H "Content-Type: application/json" \
  -d '{
    "prompt": "Architectural floor plan of a small modern cabin, blueprint style",
    "model": "auto",
    "aspect": "16:9",
    "response_format": "url"
  }'
```

#### Image edit (JSON remix)

```bash
curl -X POST http://127.0.0.1:8765/v1/images/edits \
  -H "Authorization: Bearer $(cat state/token)" \
  -H "Content-Type: application/json" \
  -d '{
    "image": "/media/20261015-092500-a1b2c3.png",
    "prompt": "change the time of day to a snowy night with warm lantern lighting",
    "response_format": "url"
  }'
```

#### List models and health

```bash
# List all models
curl http://127.0.0.1:8765/v1/models \
  -H "Authorization: Bearer $(cat state/token)"

# Check system health
curl http://127.0.0.1:8765/v1/health \
  -H "Authorization: Bearer $(cat state/token)"
```

---

### Python (openai SDK)

Install the official OpenAI Python SDK:

```bash
pip install openai
```

#### Chat completion and streaming

```python
import os
from openai import OpenAI

token = open("state/token").read().strip()

client = OpenAI(
    base_url="http://127.0.0.1:8765/v1",
    api_key=token,
)

# Standard completion
response = client.chat.completions.create(
    model="agx/code",
    messages=[
        {"role": "system", "content": "You are a systems programmer."},
        {"role": "user", "content": "Write a Python function to parse Linux /proc/loadavg."}
    ],
    temperature=0.1,
)
print(response.choices[0].message.content)

# Streaming completion
stream = client.chat.completions.create(
    model="agx/auto",
    messages=[
        {"role": "user", "content": "Summarize the differences between TCP and UDP in a table."}
    ],
    stream=True,
)
for chunk in stream:
    delta = chunk.choices[0].delta.content or ""
    print(delta, end="", flush=True)
print()
```

#### Vision analysis with local image

```python
import base64
from openai import OpenAI

token = open("state/token").read().strip()
client = OpenAI(base_url="http://127.0.0.1:8765/v1", api_key=token)

with open("diagram.png", "rb") as f:
    b64_image = base64.b64encode(f.read()).decode("utf-8")

response = client.chat.completions.create(
    model="agx/vision",
    messages=[
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "What components are shown in this diagram?"},
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/png;base64,{b64_image}"}
                }
            ]
        }
    ]
)
print(response.choices[0].message.content)
```

#### Image generation

```python
from openai import OpenAI

token = open("state/token").read().strip()
client = OpenAI(base_url="http://127.0.0.1:8765/v1", api_key=token)

result = client.images.generate(
    prompt="A cozy reading nook by a rain-streaked window",
    model="flux-fast",
    size="1344x768",
    response_format="url",
    extra_body={"enhance": True}
)

print("Generated image URL:", result.data[0].url)
```

---

### JavaScript (fetch)

#### Non-streaming chat request

```javascript
import fs from "node:fs";

const token = fs.readFileSync("state/token", "utf-8").trim();

async function askAgent(question) {
  const response = await fetch("http://127.0.0.1:8765/v1/chat/completions", {
    method: "POST",
    headers: {
      "Authorization": `Bearer ${token}`,
      "Content-Type": "application/json"
    },
    body: JSON.stringify({
      model: "agx/auto",
      messages: [
        { role: "user", content: question }
      ]
    })
  });

  if (!response.ok) {
    const err = await response.json();
    throw new Error(`API error ${response.status}: ${JSON.stringify(err)}`);
  }

  const data = await response.json();
  console.log(data.choices[0].message.content);
}

await askAgent("What is the difference between hard links and symbolic links?");
```

#### Streaming SSE reader

```javascript
import fs from "node:fs";

const token = fs.readFileSync("state/token", "utf-8").trim();

async function streamChat(prompt) {
  const response = await fetch("http://127.0.0.1:8765/v1/chat/completions", {
    method: "POST",
    headers: {
      "Authorization": `Bearer ${token}`,
      "Content-Type": "application/json"
    },
    body: JSON.stringify({
      model: "agx/auto",
      stream: true,
      messages: [{ role: "user", content: prompt }]
    })
  });

  if (!response.ok) {
    const err = await response.text();
    throw new Error(`HTTP ${response.status}: ${err}`);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split("\n");
    buffer = lines.pop(); // Keep unfinished trailing chunk

    for (const line of lines) {
      const trimmed = line.trim();
      if (!trimmed.startsWith("data:")) continue;
      const payload = trimmed.slice(5).trim();
      if (payload === "[DONE]") return;

      try {
        const parsed = JSON.parse(payload);
        const delta = parsed.choices?.[0]?.delta?.content || "";
        process.stdout.write(delta);
      } catch (e) {
        // Ignore incomplete JSON chunks
      }
    }
  }
}

await streamChat("Write a quick explanation of memory paging.");
```

#### Generating an image

```javascript
import fs from "node:fs";

const token = fs.readFileSync("state/token", "utf-8").trim();

async function generateImage(prompt) {
  const response = await fetch("http://127.0.0.1:8765/v1/images/generations", {
    method: "POST",
    headers: {
      "Authorization": `Bearer ${token}`,
      "Content-Type": "application/json"
    },
    body: JSON.stringify({
      prompt: prompt,
      model: "auto",
      aspect: "16:9",
      response_format: "url"
    })
  });

  if (!response.ok) {
    const errorBody = await response.json();
    throw new Error(`Generation failed: ${JSON.stringify(errorBody)}`);
  }

  const result = await response.json();
  console.log("Image URL:", result.data[0].url);
  console.log("Metadata:", result.data[0].agx);
}

await generateImage("Vector illustration of a mountain pass at dawn");
```
