# AGX 4.1 — repository intelligence

34 public repositories were cloned read-only into `~/agx-4.1-refs` and **never executed or imported**:
aider, autogen, axe-core, crewAI, faster-whisper, graphiti, letta, LibreChat, litellm-router, llama.cpp, llama_index,
markitdown, mcp-python-sdk, motion, ollama, open-webui, opentelemetry-python, OpenVoice, openWakeWord, phoenix, pipecat,
playwright-python, ragflow, RealtimeSTT, Scrapling, sentry-python, shadcn-ui, sherpa-onnx, silero-vad, smolagents,
storybook, vllm, whisper, whisper_streaming.

## What was actually used
| Repository | Use in 4.1 |
|---|---|
| axe-core 4.14.1 | run as a tool against every screen (`tools/shots.py --axe`); not shipped in the app |
| playwright-python | the browser test driver (`tests/webharness.py`) |
| faster-whisper, Kokoro (via kokoro-onnx) | already AGX's speech stack; measured, not changed |
| shadcn-ui, motion, storybook | **patterns only** (token scale, motion durations, component states); the app has no build step so nothing was imported |

## Honest limits
- The detailed per-repository study written earlier in the project was kept in a temporary scratch folder that is gone;
  it has not been redone for this report, so no per-repository comparison is claimed here.
- No code from any of these projects was copied into AGX.
- Ideas such as streaming STT pipelines (pipecat, RealtimeSTT, whisper_streaming) or graph memory (graphiti, letta) were
  **not implemented** in 4.1; they remain candidates, listed in the feature matrix as not started.
