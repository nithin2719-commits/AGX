#!/usr/bin/env python3
"""Vision example sending a local image as a data: URL to agx/vision."""

import base64
import os
import sys
from openai import OpenAI

MIME_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}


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
    if len(sys.argv) < 2 or not os.path.isfile(sys.argv[1]):
        print("Usage: python3 vision.py <image_path> [prompt]", file=sys.stderr)
        sys.exit(1)

    image_path = sys.argv[1]
    prompt = sys.argv[2] if len(sys.argv) > 2 else "Describe this image in detail."

    # Encode image file as base64 data URL
    ext = os.path.splitext(image_path)[1].lower()
    mime = MIME_TYPES.get(ext, "image/jpeg")
    with open(image_path, "rb") as f:
        b64_data = base64.b64encode(f.read()).decode("utf-8")
    data_url = f"data:{mime};base64,{b64_data}"

    token, base_url = get_credentials()
    client = OpenAI(base_url=base_url, api_key=token)

    response = client.chat.completions.create(
        model="agx/vision",
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ],
            }
        ],
    )

    print(response.choices[0].message.content)


if __name__ == "__main__":
    main()
