#!/usr/bin/env node
// Chat streaming client for AGX using native fetch and manual SSE parsing.

import fs from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

// Resolve authentication token
let token = process.env.AGX_TOKEN;
if (!token) {
  const tokenPath = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'state', 'token');
  if (fs.existsSync(tokenPath)) {
    token = fs.readFileSync(tokenPath, 'utf8').trim();
  }
}
if (!token) {
  console.error('Error: AGX token not found. Start the dashboard once (agx up), or set AGX_TOKEN.');
  process.exit(1);
}

// Resolve base URL
const rawUrl = process.env.AGX_URL || 'http://127.0.0.1:8765';
const baseUrl = rawUrl.replace(/\/+$/, '');
const endpoint = baseUrl.endsWith('/v1') ? `${baseUrl}/chat/completions` : `${baseUrl}/v1/chat/completions`;

const model = process.argv[2] || 'agx/auto';
const prompt = process.argv[3] || 'Explain the concept of event loops in two sentences.';

const res = await fetch(endpoint, {
  method: 'POST',
  headers: {
    'Content-Type': 'application/json',
    'Authorization': `Bearer ${token}`
  },
  body: JSON.stringify({
    model,
    messages: [{ role: 'user', content: prompt }],
    stream: true
  })
});

if (!res.ok) {
  const errText = await res.text();
  console.error(`Request failed (${res.status}): ${errText}`);
  process.exit(1);
}

// Parse server-sent events line by line
const reader = res.body.getReader();
const decoder = new TextDecoder();
let buffer = '';

while (true) {
  const { done, value } = await reader.read();
  if (done) break;
  buffer += decoder.decode(value, { stream: true });
  const lines = buffer.split('\n');
  buffer = lines.pop();

  for (const line of lines) {
    const trimmed = line.trim();
    if (!trimmed.startsWith('data:')) continue;
    const payload = trimmed.slice(5).trim();
    if (payload === '[DONE]') break;
    try {
      const data = JSON.parse(payload);
      const delta = data.choices?.[0]?.delta?.content;
      if (delta) process.stdout.write(delta);
    } catch {
      // Ignore keepalive comments or non-JSON payloads
    }
  }
}
process.stdout.write('\n');
