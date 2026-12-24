# Contributing to AGX

This document outlines how to set up AGX, run the test suite, follow repository conventions, and extend models or image engines.

## Where things are

| Folder | What is in it |
|---|---|
| `src/` | all the Python: the assistant, the providers, the CTF solver, the terminal, the dashboard's server |
| `web/` | the web app: plain HTML, CSS and JavaScript |
| `skills/` | the assistant's skills, one folder each |
| `crew/` | the two agents that work on your repositories |
| `tests/`, `scripts/` | the tests, and the tools for releases, pictures and benchmarks |
| `docs/`, `examples/` | the guides, and small programs that use the API |

The files are named without their folder below: `providers.py` is `src/providers.py`.

## Setup

AGX requires Python 3.10 or newer (tested on Python 3.10, 3.12, and 3.13).

Run `install.sh` to configure the environment:

```bash
bash install.sh
```

The installation script:
- Verifies that `python3` meets the minimum version requirement (>= 3.10).
- Symlinks the `agx` CLI binary into `~/.local/bin/agx`.
- Checks for optional terminal dependencies: `rich`, `prompt_toolkit`, and `pillow`.
- Installs the user systemd unit `agent-dashboard.service` if systemd is available.

### Optional terminal dependencies

The core backend and web dashboard use only the Python standard library. However, the terminal CLI (`agx`) provides enhanced formatting, interactive chat, and image previews when the following optional packages are present:

```bash
pip install --user rich prompt_toolkit pillow
```

On Arch Linux, these can be installed through pacman:

```bash
sudo pacman -S python-rich python-prompt_toolkit python-pillow
```

If these packages are omitted, `agx.py` falls back to plain text output and continues functioning.

## Running the dashboard

The dashboard binds to `127.0.0.1:8765` by default. To run a development instance on a separate port without conflicting with an existing service, set the `AGX_PORT` environment variable:

```bash
AGX_PORT=8799 python3 src/dashboard.py
```

The dashboard will be available at `http://localhost:8799`.

## Running tests and CI checks

### The tests

Run them the way CI does. Each test file gets a process of its own, and several run side by side:

```bash
python3 scripts/run_tests.py              # everything
python3 scripts/run_tests.py voice ctf    # the files with "voice" or "ctf" in their name
python3 scripts/run_tests.py --no-browser # without the tests that need Chromium
```

Changed how the web app looks? `python3 scripts/shots.py` takes the README's pictures again, with made-up data and a wallpaper of its own. (`images` also needs `--pictures DIR`.)

The tests are offline: they talk to stand-in models, not to real ones. They keep their chats, logs and undo history in a temporary folder, never in the `state/` of the copy you run them from.

### Continuous integration

The CI workflow is defined in `.github/workflows/ci.yml`. It runs on pushes and pull requests across a Python matrix of 3.10, 3.12, and 3.13 on `ubuntu-latest`.

The workflow executes five checks:
1. **Dependency installation:** Installs `rich`, `prompt_toolkit`, and `pillow` via pip.
2. **Byte compilation:** Verifies that all Python modules compile without syntax errors:
   ```bash
   python -m py_compile src/*.py src/agx_env/*/*.py
   ```
3. **Tests:** Runs `python scripts/run_tests.py`.
4. **Web syntax check:** Validates JavaScript syntax in the frontend without requiring a build step:
   ```bash
   node --check web/app.js
   ```
5. **Shell script check:** Runs syntax validation across all shell scripts and the CLI wrapper:
   ```bash
   for f in *.sh crew/*.sh scripts/*.sh agx; do bash -n "$f"; done
   ```

## Code style

### Standard library first

The backend modules (`dashboard.py`, `providers.py`, `images.py`, `workspace.py`, and `api.py`) rely exclusively on the Python standard library. Do not introduce third-party Python dependencies into backend services. External dependencies are reserved strictly for the optional terminal interface in `agx.py`.

### No build step for web/

The web interface in `web/` (`index.html`, `login.html`, `app.css`, `app.js`) is written in standard vanilla JavaScript, CSS, and HTML. There is no npm package manifest, bundler, transpiler, or minification step. Modifying files in `web/` immediately updates the application on browser reload. Ensure that all JavaScript syntax passes `node --check web/app.js`.

### Comments that explain why

Comments should document the rationale behind design choices, protocol quirks, timing behaviors, or safety boundaries, rather than paraphrasing code syntax. Examples include explaining why a specific HTTP header is filtered, why a regex pattern avoids certain model strings, or why a tool permission is denied.

## Adding a model provider

Model providers are defined in `providers.py`.

### 1. Register in PROVIDERS

Add an entry to the `PROVIDERS` dictionary in `providers.py`:

```python
"provider_id": {
    "label": "Provider Display Name",
    "url": "https://api.example.com/v1",
    "env": "PROVIDER_API_KEY",
    "prefix": "pk-",
    "signup": "https://example.com/signup",
    "blurb": "Description of available free models and credit limits",
    "tiers": {
        "big": [r"^model-pattern-large"],
        "small": [r"^model-pattern-small"],
        "vision": [r"^model-pattern-vision"],
    },
}
```

Key fields:
- `label`: Human-readable display label.
- `url`: Base URL for OpenAI-compatible completions.
- `env`: Environment variable name stored in `config.env`. Leave empty for keyless providers and configure `anon: True`, `local: True`, or `cli: True`.
- `prefix`: Expected prefix for key validation (e.g., `nvapi-`, `sk-or-`), if applicable.
- `signup`: URL where users create an account or obtain keys.
- `blurb`: Summary of models and limits shown in the dashboard.
- `tiers`: Dictionary mapping each tier (`big`, `small`, `vision`) to regular expression patterns in priority order. When several live models match a pattern, natural version sorting prefers the highest version.
- Optional flags: `free_only: True` (limits to free endpoints), `static: [...]` (predefined model IDs if no model catalog endpoint exists), `local: True`, `cli: True`, `anon: True`.

### 2. Update ORDER

Add the provider ID to the `ORDER` dictionary in `providers.py` for each tier it supports:

```python
ORDER = {
    "big": ["nvidia", "opencode", ..., "provider_id"],
    "small": ["groq", "cerebras", ..., "provider_id"],
    "vision": ["ollama", "nvidia", ..., "provider_id"],
}
```

`ORDER` defines the fallback sequence when resolving models for a tier.

### 3. Update RECOMMEND (optional)

If the provider supplies models suitable for specific workflows (`code`, `reason`, `vision`, `cyber`, `quick`, `write`), add corresponding model regex patterns to the `prefer` list under `RECOMMEND` in `providers.py`.

### 4. Verify test suite

Run `python3 scripts/run_tests.py`. The test `test_every_provider_has_every_tier` enforces that every registered provider defines patterns for `big`, `small`, and `vision`.

## Adding an image engine

Image generation engines are defined in `images.py`.

### 1. Register in ENGINES

Add an entry to `ENGINES` in `images.py`:

```python
ENGINES = {
    "engine-name": {
        "label": "Display Name",
        "note": "Speed or detail characteristics",
        "provider": "provider_id",
        "model": "model/identifier-string",
    },
}
```

The `provider` field maps to a key in `providers.PROVIDERS` (or `"pollinations"`).

### 2. Update AUTO

Add the engine key to the `AUTO` list in `images.py` to specify its place in the automatic fallback sequence:

```python
AUTO = ["flux2-dev", "qwen-image", ..., "pollinations", "engine-name"]
```

### 3. Implement engine request logic

In `images.py`, implement any specific API calling function (such as `_nvidia`, `_pollinations`, or `_hf_space`) and add the dispatch branch to `_draw()`:

```python
def _draw(engine, prompt, w, h, seed):
    spec = ENGINES[engine]
    if spec["provider"] == "new_provider":
        raw = _new_engine(spec["model"], prompt, w, h, seed)
    ...
```

Ensure image dimensions conform to `ASPECTS` (dimensions are multiples of 64 and remain under maximum pixel limits) and that returned binary data passes `_sniff()`.

## Commit message style

Commit messages follow standard git conventions:
- Use an imperative verb in the subject line (50 characters or fewer recommended), e.g., `Add Mistral provider to small tier` or `Check host header in dashboard gate`.
- Keep the subject in sentence case without trailing punctuation.
- Leave one blank line between the subject and the body.
- Use the body to explain what problem was solved and why the specific implementation was chosen. Mention edge cases, protocol constraints, or trade-offs where relevant.
- Do not add automated boilerplate attribution or hype language.
