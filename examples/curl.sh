#!/usr/bin/env bash
# Demonstrates AGX OpenAI-compatible API endpoints using curl.
set -euo pipefail

# Resolve AGX authentication token
TOKEN="${AGX_TOKEN:-}"
TOKEN_FILE="$(cd "$(dirname "$0")/.." && pwd)/state/token"

if [[ -z "$TOKEN" && -f "$TOKEN_FILE" ]]; then
  TOKEN="$(tr -d '[:space:]' < "$TOKEN_FILE")"
fi

if [[ -z "$TOKEN" ]]; then
  echo "Error: AGX token not found. Start the dashboard once (agx up), or set AGX_TOKEN." >&2
  exit 1
fi

BASE_URL="${AGX_URL:-http://127.0.0.1:8765}"
BASE_URL="${BASE_URL%/}"

echo "=== 1. Health check ==="
curl -s -H "Authorization: Bearer $TOKEN" "$BASE_URL/v1/health"
echo -e "\n"

echo "=== 2. List models ==="
curl -s -H "Authorization: Bearer $TOKEN" "$BASE_URL/v1/models"
echo -e "\n"

echo "=== 3. Non-streaming chat ==="
curl -s -X POST "$BASE_URL/v1/chat/completions" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"model":"agx/auto","messages":[{"role":"user","content":"Say hello in one word."}]}'
echo -e "\n"

echo "=== 4. Streaming chat ==="
curl -N -s -X POST "$BASE_URL/v1/chat/completions" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"model":"agx/auto","messages":[{"role":"user","content":"Count from 1 to 5."}],"stream":true}'
echo -e "\n"

echo "=== 5. Image generation ==="
curl -s -X POST "$BASE_URL/v1/images/generations" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"prompt":"A minimalist blue logo","model":"auto","aspect":"1:1","response_format":"url"}'
echo
