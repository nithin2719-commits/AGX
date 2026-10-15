# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.2.0] - 2026-10-15

### Added
- OpenCode Zen free model provider integration via the opencode CLI with no API key required.
- Module images.py supporting FLUX.2 klein on NVIDIA NIM, Pollinations, and Hugging Face FLUX.1 schnell with automatic fallback.
- In-dashboard image generation and remixing through images.py.
- Module api.py providing an OpenAI-compatible HTTP API for chat completions, image generation, image remixing, and model listings.
- API endpoints served under /v1 and generated gallery images served under /media.
- Terminal client agx.py supporting interactive chat, inline images, vision inspection, and crew commands.
- Shell launcher script agx to run agx.py using the system Python.
- Dedicated Images and API views, Chat/Image mode switch, and image lightbox modal in the web dashboard.
- In-chat image rendering, persistent media gallery grid, image lightbox viewer, and API reference documentation page.
- Terminal UI library agxui.py providing an animated ASCII logo, shimmer spinner, and bordered input box.
- Web dashboard boot screen animation, blue X branding indicator, and jump-to-newest message scroll button.
- Stop generation, retry response, and prompt edit controls, thinking status line, and fuller Markdown rendering in the web chat.
- Installation script install.sh to link agx to ~/.local/bin and configure the dashboard as a systemd user service.
- Offline test suite covering model routing, the /v1 API, image generation, and the terminal client.
- Continuous integration running the tests and syntax checks on Python 3.10, 3.12 and 3.13.
- Tests for the fixes from a code review with Antigravity.
- Documentation: an API reference, a terminal guide, an architecture guide, SECURITY.md and CONTRIBUTING.md.
- Runnable API examples in Python, Node and curl under examples/.
- A README rewritten around the terminal, the web app and the API, with a banner, a terminal GIF and screenshots.
- The MIT license.

### Changed
- Route chat requests to models that begin answering quickly with lower time-to-first-token.
- Update agx terminal client to use the new welcome card, streaming live replies, and bordered input box.
- Brighten keyboard shortcuts in the agx hint bar and add AGX_ANIM_SPEED to allow slow intro recording.
- Show quick-pick model selections for Small, Big, and Vision tiers in the dashboard.
- Refine interface styling for image mode, the image gallery, lightbox modal, and the API documentation page.
- Update visual styles for the boot screen, thinking indicator line, stop button, and Markdown tables.
- Display 'Install opencode' and 'About it' guidance for providers requiring no API key.
- Update default system prompt to request models to fence code blocks with explicit language tags.
- Update HOWTO.md to document the agx terminal client, image generation mode, and the /v1 API page.

### Fixed
- Stop agx from leaving a second input box behind when the terminal window resizes.
- Keep the agx input box at full terminal width while the slash command menu is open.
- Prevent Markdown table cells from breaking words apart during line wrapping.
- Render Markdown escape sequences like \* as plain literal characters.
- Keep gallery captions compact on touch screens so image thumbnails remain visible.
- Close image gallery metadata sidecar files after reading them to avoid descriptor leaks.
- Close state files after reading them to avoid descriptor leaks.

### Security
- Fetch image URLs only from public addresses, checking every redirect hop, and decode and check data: images (server-side request forgery).
- Run each opencode chat reply in its own empty folder with shell, edit and web tools denied, and kill its whole process group on a timeout.

## [0.1.0] - 2026-10-11

### Added
- Autonomous agent coordination running Claude Code and Antigravity (agy) workers on systemd timers.
- Three-round planning meetings where agents propose, challenge using real code, and agree on task lists.
- Per-project memory scoped in .agent-team/ with PLAN.md, PROGRESS.md, and persistent Neo4j graph memory.
- Graphify AST code graphs mapping call dependencies, hub functions, and codebase communities.
- Chat-first web dashboard providing project controls, worker feeds, and private free-model chat.
- Models and keys configuration panel supporting local Ollama and free cloud providers.
- Remote access over Tailscale HTTPS via tailnet.sh with token authentication and host header validation.
