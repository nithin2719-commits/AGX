#!/usr/bin/env python3
"""Chat completions example using the OpenAI SDK with streaming."""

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
    model = sys.argv[1] if len(sys.argv) > 1 else "agx/auto"
    prompt = sys.argv[2] if len(sys.argv) > 2 else "Explain what makes a good API in three bullet points."

    token, base_url = get_credentials()
    client = OpenAI(base_url=base_url, api_key=token)

    # Request streaming completion from the chosen model
    stream = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        stream=True,
    )

    for chunk in stream:
        delta = chunk.choices[0].delta.content if chunk.choices else ""
        if delta:
            sys.stdout.write(delta)
            sys.stdout.flush()
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
