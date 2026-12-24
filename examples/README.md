# AGX OpenAI-Compatible API Examples

Clients demonstrating how to interact with the AGX `/v1` OpenAI-compatible API.
Each client resolves authentication tokens from `AGX_TOKEN` or `state/token` in the AGX folder, and the base URL from `AGX_URL` (default `http://127.0.0.1:8765`).

## Prerequisites

Ensure the dashboard server is active before running any client:
```bash
python3 src/dashboard.py
```

## Client Overview

### chat.py
Streams chat completions from AGX using the official OpenAI Python SDK.
Accepts an optional model argument (default `agx/auto`) and prompt text.

Run:
```bash
python3 examples/chat.py [model] [prompt]
# Example: python3 examples/chat.py agx/auto "Explain DNS in two sentences."
```

### image.py
Generates images via OpenAI SDK `images.generate` with `extra_body` for aspect ratio.
Decodes the returned `b64_json` payload and writes the image directly to disk.

Run:
```bash
python3 examples/image.py [prompt] [output_path] [model] [aspect]
# Example: python3 examples/image.py "Cyberpunk terminal" output.png auto 16:9
```

### vision.py
Encodes a local image file into a base64 `data:` URL and sends it to `agx/vision`.
Uses the OpenAI SDK multi-modal chat completions format to analyze images.

Run:
```bash
python3 examples/vision.py <image_path> [prompt]
# Example: python3 examples/vision.py sample.png "Explain this diagram."
```

### stream.mjs
Zero-dependency Node.js 18+ client using native `fetch` to stream completions.
Manually parses the server-sent events (SSE) protocol stream chunk by chunk.

Run:
```bash
node examples/stream.mjs [model] [prompt]
# Example: node examples/stream.mjs agx/auto "Tell me a joke."
```

### curl.sh
Bash script demonstrating core endpoints using standard `curl` commands.
Covers health checks, model listing, standard chat, streaming chat, and image generation.

Run:
```bash
bash examples/curl.sh
```
