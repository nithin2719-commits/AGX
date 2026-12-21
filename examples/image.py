#!/usr/bin/env python3
"""Image generation example using the OpenAI SDK."""

import base64
import os
import sys
from openai import OpenAI


def get_credentials():
    token = os.environ.get("AGX_TOKEN")
    if not token:
        token_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "state", "token")
        if os.path.isfile(token_path):
            with open(token_path, "r", encoding="utf-8") as f:
                token = f.read().strip()
    if not token:
        print("Error: AGX token not found. Start the dashboard once (agx up), or set AGX_TOKEN.", file=sys.stderr)
        sys.exit(1)

    base = (os.environ.get("AGX_URL") or "http://127.0.0.1:8765").rstrip("/")
    base_url = base if base.endswith("/v1") else f"{base}/v1"
    return token, base_url


def main():
    prompt = sys.argv[1] if len(sys.argv) > 1 else "A serene forest path in autumn morning mist"
    output_path = sys.argv[2] if len(sys.argv) > 2 else "output.png"
    model = sys.argv[3] if len(sys.argv) > 3 else "auto"
    aspect = sys.argv[4] if len(sys.argv) > 4 else "16:9"

    token, base_url = get_credentials()
    client = OpenAI(base_url=base_url, api_key=token)

    # Pass custom parameters (model and aspect) via extra_body
    response = client.images.generate(
        prompt=prompt,
        response_format="b64_json",
        extra_body={"model": model, "aspect": aspect},
    )

    item = response.data[0]
    if not getattr(item, "b64_json", None):
        print("Error: No b64_json data returned.", file=sys.stderr)
        sys.exit(1)

    # Decode and save the base64-encoded image to disk
    raw_bytes = base64.b64decode(item.b64_json)
    with open(output_path, "wb") as f:
        f.write(raw_bytes)

    print(f"Image successfully saved to {output_path} ({len(raw_bytes)} bytes)")


if __name__ == "__main__":
    main()
