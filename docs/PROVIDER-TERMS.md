# What the free tiers do with what you send

AGX sends a question, with the files and tool results that belong to it, to the provider that answers. Each has its own terms,
and free tiers often have different ones from paid use. This page is a starting point from December 2026, not legal advice:
**follow the link and read the current text before you send anything that matters.**

| Provider | What we found | Read it here |
|---|---|---|
| NVIDIA | A trial for evaluation and prototyping, not for production. Sources disagree on whether prompts may be used to improve products. | [FAQ](https://docs.api.nvidia.com/nim/docs/product) |
| Kilo | What AGX uses when there is no key. Its free models run on trial terms: use is logged to improve products, and Kilo says not to send personal or confidential data. AGX leaves out the models that exist to collect prompts. | [Free models](https://kilo.ai/docs/gateway/models-and-providers) |
| Gemini | Terms of 2025: without billing, Google may use prompts and answers to improve its products and people may read them. Do not send anything private. | [Terms](https://ai.google.dev/gemini-api/terms) |
| OpenRouter | It does not store prompts unless you allow it, but the provider behind a free model may keep them or train on them. Your account has a separate switch for free models. | [Data collection](https://openrouter.ai/docs/guides/privacy/data-collection), [provider logging](https://openrouter.ai/docs/guides/privacy/provider-logging) |
| Groq | Zero data retention can be switched on in the account's data controls. | [Your data](https://console.groq.com/docs/your-data) |
| Mistral | Reported by others: the free mode may train on your data until you opt out in the settings. | [Data retention](https://docs.mistral.ai/admin/monitor-comply/zero-data-retention) |
| GitHub Models, Hugging Face, Cerebras, Z.ai, OVH, ChatAnywhere, OpenCode Zen | Not checked. Assume that they may keep what you send. | the provider's own site |
| Ollama, LocalAI | Runs on your computer. Nothing is sent. | |

## Good habits

- For private files, choose a model on your own computer: an Ollama model in the chat, `--local` for CTF.
- `AGX_OFFLINE=1` blocks every outside connection.
- One account for each person and provider. Several accounts to get around a limit break most terms, and AGX does not support it.
- During a CTF, a challenge's text and files go to the provider too. Some events forbid that, or automated solvers as such.
