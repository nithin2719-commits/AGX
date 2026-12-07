# AGX frequently asked questions and troubleshooting

Practical troubleshooting and reference questions for AGX, grounded directly in the codebase implementation.

---

## Installation and CLI setup

### Command agx not found after running install.sh

During setup, `install.sh` creates a symbolic link pointing from your repository clone to `~/.local/bin/agx`:

```bash
mkdir -p "$HOME/.local/bin"
chmod +x "$DIR/agx" "$DIR/agx.py"
ln -sf "$DIR/agx" "$HOME/.local/bin/agx"
```

If running `agx` fails with `command not found: agx`, your shell does not have `~/.local/bin` included in its `PATH` environment variable.

To resolve this, add `~/.local/bin` to your `PATH` in your shell profile configuration (`~/.bashrc`, `~/.zshrc`, or equivalent):

```bash
export PATH="$HOME/.local/bin:$PATH"
```

Then reload your shell configuration:

```bash
source ~/.bashrc   # or source ~/.zshrc
```

Verify the command resolves correctly:

```bash
which agx
# Output: /home/<user>/.local/bin/agx
```

### agx: no python3 found or version requirement errors

The executable entry point `agx` is a Bash wrapper script that executes `agx.py`:

```bash
for py in /usr/bin/python3 python3; do
  command -v "$py" >/dev/null 2>&1 && exec "$py" "$here/agx.py" "$@"
done
echo "agx: no python3 found" >&2; exit 1
```

AGX requires Python 3.10 or newer. `install.sh` explicitly validates this:

```bash
python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))'
```

If Python 3.10+ is missing, install it using your system package manager.

To enable full terminal features (syntax highlighting, animations, interactive input box, and inline graphics), install the optional Python packages:

```bash
pip install --user rich prompt_toolkit pillow
```

On Arch Linux:

```bash
sudo pacman -S python-rich python-prompt_toolkit python-pillow
```

---

## Dashboard service and web interface

### Dashboard fails to start or port 8765 is in use

By default, `dashboard.py` listens on loopback IP `127.0.0.1` and port `8765`:

```python
PORT = int(os.environ.get("AGX_PORT", "8765"))
```

If `dashboard.py` cannot bind to `127.0.0.1:8765`, check the systemd service logs:

```bash
systemctl --user status agent-dashboard.service
```

Or view recent service output:

```bash
journalctl --user -u agent-dashboard.service -n 50 --no-pager
```

#### Port already in use (errno 98)

If port 8765 is already bound by an existing instance of `dashboard.py` or another application, the server catches socket error 98:

```python
except OSError as e:
    if getattr(e, "errno", None) == 98:
        print(f"Dashboard already running -> http://localhost:{PORT}")
        print(f"Restart with:  pkill -f dashboard.py && python3 {__file__}")
        raise SystemExit(0)
    raise
```

To restart an existing instance running in the background:

```bash
pkill -f dashboard.py && python3 dashboard.py
```

If managed via systemd:

```bash
systemctl --user restart agent-dashboard.service
```

#### Changing the port with AGX_PORT

If you need to run the dashboard on an alternative port, set `AGX_PORT`:

```bash
export AGX_PORT=9000
python3 dashboard.py
```

When changing `AGX_PORT`, command-line tools and helper scripts also respect the variable:

- `agx.py` constructs its dashboard target via: `DASH = os.environ.get("AGX_DASH", "http://127.0.0.1:" + os.environ.get("AGX_PORT", "8765"))`.
- `tailnet.sh` uses `PORT="${AGX_PORT:-8765}"` when proxying through `tailscale serve`.

If using systemd, add `Environment="AGX_PORT=9000"` under the `[Service]` block in `~/.config/systemd/user/agent-dashboard.service`, then run:

```bash
systemctl --user daemon-reload
systemctl --user restart agent-dashboard.service
```

### Error: missing or wrong X-AGX-Token and stale browser tabs

#### Why this error occurs

Every mutating request (`POST /action`, `POST /stream`) and `/v1` API endpoint is protected by a token stored in `state/token` with file permissions `0600`.

When the dashboard server handles `GET /`, `index_page()` dynamically injects the token into `web/index.html`:

```python
def index_page():
    return read(os.path.join(WEB, "index.html")).replace("__AGX_TOKEN__", TOKEN)
```

In the browser, `web/app.js` reads this token upon initialization:

```javascript
const TOKEN = document.querySelector('meta[name="agx-token"]').content;
const HDR = {'Content-Type': 'application/json', 'X-AGX-Token': TOKEN};
```

When `dashboard.py` evaluates incoming POST requests:

```python
if not self._token_ok():
    if path in API_POST:
        self._json({"error": {"message": "send the AGX token as 'Authorization: Bearer <token>'",
                              "type": "invalid_api_key"}}, 401)
    else:
        self._deny(403, "missing or wrong X-AGX-Token")
    return
```

If the token was reset on the server (for example, by deleting `state/token` or restarting the service), the server loads a new token into memory. An existing browser tab that was opened before the token reset still holds the previous token in its JavaScript environment. When that tab attempts to send a message, change models, or trigger actions, the server rejects the request with HTTP 403: `missing or wrong X-AGX-Token`.

#### How to fix it

Perform a hard reload in the browser to fetch a fresh `index.html` containing the current token:

- Linux / Windows: `Ctrl+Shift+R` or `Ctrl+F5`
- macOS: `Cmd+Shift+R`

Once reloaded, the web application reads the new token into `HDR` and subsequent requests succeed.

### Starting and stopping the dashboard service

The repository provides quick command-line shortcuts in `agx.py`:

```bash
agx up       # starts every enabled agent-* unit: dashboard, Pixel Agents, agent timers
agx down     # stops them all, and any agent that is mid-run
agx restart  # restarts the services (new code, new keys) and keeps the timers on
agx web    # Opens http://localhost:8765 in your default browser using xdg-open
```

If running without systemd, start the process directly:

```bash
python3 dashboard.py
```

---

## Model routing and providers

### Model never answers or appears stuck (resting and latency routing)

AGX manages model availability automatically through two mechanisms in `providers.py`: model resting and latency routing.

#### 1. Model resting (state/model-rest.json)

When a model encounters specific network or provider errors, AGX puts that model into a resting state and records its expiration timestamp in `state/model-rest.json`:

- **Dead rest (`DEAD_REST = 24 * 3600`, 24 hours)**: Triggered when a provider returns HTTP 404, HTTP 410, or an HTTP 403 mentioning the model identifier. This occurs when a model is listed in the provider catalog endpoint but is not actually served on the free tier.
- **Stuck rest (`STUCK_REST = 30 * 60`, 30 minutes)**: Triggered when a model times out without sending any tokens, encounters an HTTP 5xx server error, or streams empty content.
- **Busy rest (`BUSY_REST = 5 * 60`, 5 minutes)**: Triggered when the upstream host returns rate limits during streaming (`HTTP 429 in stream` or `"Provider returned error"`).

While a model is resting, `candidates()` skips it:

```python
hits = [m for m in hits if not resting(prov, m) and m not in out]
```

The router seamlessly falls back to the next model for that tier or the next configured provider. When the rest period expires, the model becomes eligible again.

#### 2. Latency routing (state/latency.json)

AGX measures the Time To First Token (`ttft`) for every streaming request:

```python
SLOW_TTFT = 20.0
LAT_KEEP = 4 * 3600
```

- If a model takes longer than 20 seconds to begin streaming its response, `slow(prov, model)` returns `True`.
- In `pick(tier, fast=True)`, AGX skips slow models as long as a faster alternative candidate is ready.
- Latency records fade after 4 hours (`LAT_KEEP`), giving previously congested models another chance to be evaluated.

#### 3. Verifying models and keys with test

To check why a model or provider is not answering, use the **Test** feature.

In the dashboard:
1. Open the **Models & keys** panel from the sidebar.
2. Locate the provider.
3. Click the **Test** button.

From the command line:

```bash
python3 providers.py test <provider>
```

For example:

```bash
python3 providers.py test nvidia
# Output: nvidia/nemotron-3-ultra-550b-a55b: replied 'OK' in 1.4s (18 models available)
```

The test command performs a direct test call (`"Reply with exactly: OK"`) against the provider's resolved model, reporting whether the API key is accepted, measuring real round-trip latency, and listing available models.

### HTTP 402 no credits or payment required from Hugging Face or OpenRouter

#### Why this error occurs

Cloud providers return HTTP 402 (Payment Required) when free credits, promo allowances, or billing quotas are exhausted:

- **Hugging Face (`router.huggingface.co/v1`)**: Offers access to various models with a modest free monthly allowance. When that allowance is exhausted, the inference router returns HTTP 402.
- **OpenRouter (`openrouter.ai/api/v1`)**: Free-tier accounts without credits can only access models with the `:free` suffix (capped at 50 requests per day). Requesting a paid model without account credits triggers an HTTP 402 response.

#### Provider cooling behavior

In `providers.py`, `chat_stream()` and `chat()` catch HTTP 401, 402, and 403 errors:

```python
if re.search(r"HTTP 40[123]\b", str(e)):
    cool(prov, 3600)  # rejected key or no credit: rest an hour
```

When an HTTP 402 occurs:
1. AGX marks the entire provider as cooling for 3600 seconds (1 hour) in `state/provider-rest.json`.
2. The router skips this provider during `pick()`:
   ```python
   if not ready(prov) or cooling(prov):
       continue
   ```
3. AGX automatically routes requests to the next ready provider in the tier hierarchy (such as NVIDIA NIM, OpenCode Zen, OVHcloud, or local Ollama).

#### How to fix it

- For OpenRouter: ensure your model selection targets free models (`:free`), or add credits to your OpenRouter account.
- For Hugging Face: wait for your monthly quota reset, configure an alternative provider in `config.env`, or rely on no-key providers (OpenCode Zen, OVHcloud, Pollinations).

### OpenCode Zen models take 5 to 10 seconds to start

OpenCode Zen provides nine free models (including Big Pickle, Nemotron 3 Ultra, MiMo, and Step-5) that require no API keys. However, the first word of a response typically takes 5 to 10 seconds to arrive.

#### Why this happens in the code

OpenCode Zen's free tier only accepts requests originated by the `opencode` CLI itself. AGX cannot send direct HTTP requests to Zen; it invokes the CLI via `subprocess.Popen` in `providers.py`:

```python
cmd = [exe, "run", "--agent", "plan", "--format", "json", "-m", f"opencode/{model}",
       "--title", "AGX chat"]
```

For security and isolation:
1. AGX creates an isolated, empty temporary directory for each request: `state/opencode-chat/chat-XXXXXX`.
2. It generates a restricted configuration (`state/opencode-chat.json`) that denies file editing, web access, and shell execution (allowing only `pwd`):
   ```python
   OC_DENY = dict({k: "deny" for k in ("edit", "webfetch", "websearch", "task", "question",
                                       "external_directory", "todowrite", "skill", "lsp")},
                  bash={"*": "deny", "pwd": "allow"})
   ```
3. Starting the `opencode` CLI process, initializing its internal sandbox environment, and loading the read-only plan agent takes 5 to 10 seconds.
4. Output is streamed as line-delimited JSON events (`{"type": "text", "part": {"text": "..."}}`), yielding content in complete text sections rather than token by token.

This startup time is standard for process-isolated CLI wrappers. If you require sub-second initial response times, configure a free NVIDIA NIM API key (Nemotron starts in ~1.4s) or Groq key.

---

## Terminal graphics and image generation

### Images do not display in the terminal

The `agx` command-line client can display generated and inspected images directly in your terminal using two graphics strategies implemented in `graphics()` and `show_image()` in `agx.py`.

#### Graphic strategy detection

```python
def graphics():
    if not sys.stdout.isatty() or os.environ.get("AGX_NO_IMAGES"):
        return None
    t, tp = os.environ.get("TERM", ""), os.environ.get("TERM_PROGRAM", "")
    if not os.environ.get("TMUX") and (os.environ.get("KITTY_WINDOW_ID") or "kitty" in t
                                       or "ghostty" in t or tp in ("ghostty", "WezTerm")):
        return "kitty"
    return "blocks" if Image else None
```

#### Troubleshooting graphics issues

1. **Inside tmux**:
   By default, `agx.py` detects if the `TMUX` environment variable is present. The Kitty graphics protocol is disabled inside `tmux` because tmux intercepts or misroutes terminal escape sequences unless specially configured. Inside tmux, AGX falls back to half blocks.

2. **Terminal emulator compatibility**:
   - High-resolution Kitty protocol: Supported in Kitty, Ghostty, and WezTerm.
   - Half-block fallback: Works in all modern 24-bit color terminal emulators, rendering two vertical pixels per character cell using `▀` (`\u2580`) with ANSI 24-bit foreground and background colors.

3. **Pillow (PIL) missing**:
   Half-block rendering requires the Python `Pillow` library (`from PIL import Image`). If Pillow is not installed and your terminal does not support the Kitty protocol, image rendering is disabled and AGX prints only the image file path. Install Pillow via:
   ```bash
   pip install --user pillow
   ```

4. **Environment variable AGX_NO_IMAGES**:
   If `AGX_NO_IMAGES` is set to any non-empty value in your shell environment, all inline graphic rendering is disabled:
   ```bash
   unset AGX_NO_IMAGES
   ```

5. **Piped output**:
   When stdout is redirected or piped (e.g. `agx img "..." | cat`), `sys.stdout.isatty()` is `False`. AGX suppresses escape sequences and outputs the path to the saved image file on disk.

### Image engines enter resting state

Image generation engines are defined in `images.py`:

- `flux-fast`: FLUX.2 klein 4B on NVIDIA NIM (requires `NVIDIA_API_KEY`)
- `hf-flux`: FLUX.1 schnell on Hugging Face Spaces (runs on free ZeroGPU quota; `HF_TOKEN` raises quota)
- `pollinations`: Pollinations engine (no key required)
- `flux-dev`: FLUX.1 dev on NVIDIA NIM (high detail, ~45s)

#### How engine resting is triggered

In `images.py`, failures during generation trigger resting timers in `state/model-rest.json` under the prefix `img/<engine>`:

```python
except ProviderError as err:
    s = str(err)
    if re.search(r"HTTP (401|402|403|404)\b", s):
        providers.rest_model("img", e, 3600)   # rest 1 hour
    elif re.search(r"timed out|unreachable|HTTP (429|5\d\d)\b", s):
        providers.rest_model("img", e, 300)    # rest 5 minutes
    continue
```

- **1-hour rest (3600 s)**: Occurs on HTTP 401/402/403/404 errors (such as an invalid NVIDIA key or exhausted account credits).
- **5-minute rest (300 s)**: Occurs on timeouts, network errors, HTTP 429 rate limits, or Hugging Face Space daily GPU quota exhaustion.

#### Automatic fallback

When an engine rests, `generate()` automatically skips it and tries the remaining engines in priority order (`flux-fast` → `hf-flux` → `pollinations` → `flux-dev`).

Check engine readiness and resting status:

```bash
python3 images.py engines
# or
agx status
```

---

## Remote access and mobile devices

### Using the dashboard from a phone or another machine over Tailscale

The AGX dashboard binds strictly to loopback (`127.0.0.1:8765`) to prevent unauthorized local network access and DNS rebinding attacks. Remote access is managed securely via `tailnet.sh` using Tailscale.

#### 1. Enabling remote access

Connect your host machine to Tailscale:

```bash
sudo tailscale up
```

If `tailscale serve` reports an access error, allow your user account to operate Tailscale:

```bash
sudo tailscale set --operator=$USER
```

Start serving the dashboard over your tailnet:

```bash
bash tailnet.sh on
```

This runs `tailscale serve --bg --https=443 http://127.0.0.1:8765`, proxies HTTPS requests from devices on your private tailnet to the local dashboard port, and saves your machine's tailnet DNS name in `state/tailnet-host`.

#### 2. Signing in from a phone

Run `tailnet.sh link` on the host machine:

```bash
bash tailnet.sh link
```

Output:

```text
Address:       https://my-host.tailnet-name.ts.net/
Token:         <32-character-token>
Sign-in link:  https://my-host.tailnet-name.ts.net/login#<32-character-token>
```

If `qrencode` is installed, `tailnet.sh` also prints an ANSI QR code directly in the terminal for camera scanning.

Open the one-tap sign-in link on your phone (connected to the same Tailscale network). The login page validates the fragment token, sends a `POST /login`, and sets a secure `agx_session` cookie:

```python
self._redirect("/", f"agx_session={SESSION}; Path=/; Max-Age={SESSION_AGE}; "
                    f"HttpOnly; SameSite=Strict{secure}")
```

#### 3. Disabling remote access

To stop serving the dashboard remotely:

```bash
bash tailnet.sh off
```

This removes `state/tailnet-host` and disables `tailscale serve`. Any subsequent remote requests are rejected with HTTP 403 (`host not allowed`).

### Connecting the agx CLI to a remote AGX server

You can run the `agx` command-line client on a laptop or workstation while targeting an AGX server running on another machine.

On the remote client machine, configure the connection using environment variables:

```bash
export AGX_URL="https://my-host.tailnet-name.ts.net"
export AGX_TOKEN="<your-token-from-state/token>"
agx
```

Or pass flags per invocation:

```bash
agx --remote "https://my-host.tailnet-name.ts.net" --token "<token>" "Explain how TCP flow control works"
```

To view the server's token on the host machine:

```bash
agx api --show-token
```

When connected remotely, `agx` communicates via the server's `/v1` endpoints (streaming SSE for chat, base64 images downloaded to `~/.cache/agx/images/`) and calls `/api` and `/action` for crew and task operations.

---

## Data storage and configuration

### Where data lives

AGX persists configuration, images, logs, and state files across specific directories:

| Path | Mode | Contents |
|---|---|---|
| `config.env` | `0600` | Provider API keys and credentials (`NVIDIA_API_KEY`, `OPENROUTER_API_KEY`, `HF_TOKEN`, `GITHUB_TOKEN`, etc.). Parsed directly by `providers.py:load_config()` without shell execution. |
| `state/token` | `0600` | Cryptographic authentication secret (32+ characters) used for API authorization and web action validation. |
| `state/images/` | Directory | Generated image files (`.png`, `.jpg`, `.webp`) and metadata sidecars (`<id>.json`) containing prompt, engine, aspect ratio, seed, and elapsed generation time. |
| `state/cli-chats/` | Directory | Saved terminal chat sessions managed by `agx` CLI (`agx -c`, `/history`, `/load`). |
| `state/latency.json` | File | Moving average of Time To First Token (`ttft`) per model, used for latency-based routing decisions. |
| `state/model-rest.json` | File | Cooldown timestamps for failed models and image generation engines. |
| `state/provider-rest.json`| File | Cooldown timestamps for entire providers following HTTP 429 or 4xx responses. |
| `state/tailnet-host` | File | Published tailnet domain name written by `tailnet.sh on` for request host verification. |
| `state/opencode.json` | File | Generated runtime configuration passed to the OpenCode CLI. |
| `state/opencode-chat/` | Directory | Ephemeral, sandboxed scratch directories used to execute OpenCode chat queries. |
| `settings.json` | File | Persistent UI settings: selected agent models (`model_claude`, `model_agy`), session note (`session_note`), and opencode model preferences (`model_opencode`). |
| `projects.conf` | File | Paths to registered git repositories managed by the autonomous agent team. |
| `logs/` | Directory | Agent execution and meeting logs for Claude Code, Antigravity (`agy`), and pixel office. |

### Web chats versus terminal chats

- **Web dashboard chats**: Saved strictly inside your browser's `localStorage` under the key `agx.chats` (up to 40 chats). Chats are private to that browser and never uploaded to the server, though generated images referenced in messages reside in `state/images/`.
- **Terminal chats**: Saved on the filesystem in `state/cli-chats/` as JSON session files. You can resume the most recent terminal chat using `agx -c`, view previous sessions with `/history`, or load a past conversation with `/load <number>`.

---

## Operations and maintenance

### How to reset the authentication token

If your token is compromised or you want to sign out all remote browser sessions and invalidate existing API tokens:

1. Delete the existing token file:
   ```bash
   rm ~/agent-team/state/token
   ```

2. Restart the dashboard service:
   ```bash
   systemctl --user restart agent-dashboard.service
   ```
   If running the process manually:
   ```bash
   pkill -f dashboard.py && python3 dashboard.py
   ```

3. What happens automatically:
   - Upon restart, `load_token()` in `dashboard.py` detects that `state/token` is missing, generates a new 32-character URL-safe token, and writes it with `0600` permissions.
   - The remote session cookie hash `SESSION` is derived directly from the token via HMAC-SHA256 (`hmac.new(TOKEN.encode(), b"agx-session-v1", hashlib.sha256)`). Because the token changed, all active browser session cookies become invalid immediately, signing out all remote devices.
   - Existing browser tabs must be refreshed with a hard reload (`Ctrl+Shift+R`) to receive the updated token.

### How to stop all running agents and background workers

To stop running autonomous agents and workers, run `stop.sh`:

```bash
bash ~/agent-team/stop.sh
```

#### What stop.sh does

1. Scans `projects.conf` for all registered projects and checks each project's `.agent-team/status-*.json` files for workers in `"state": "working"`.
2. Extracts the recorded worker PID, determines the process group ID (`pgid`), and issues `kill -TERM -"$pgid"`. This ensures child processes (such as Claude Code or `agy`) terminate with their parent worker.
3. Uses `pgrep -f` to find and send `SIGTERM` to any running helper scripts (`run.sh`, `round.sh`, `team.sh`, `meet.sh`).
4. Waits a 3-second grace period. Any process still active or blocked in a file lock (`flock`) is escalated to `SIGKILL` (`kill -9`).

#### Options

- Stop a single project's workers:
  ```bash
  bash ~/agent-team/stop.sh <project-name>
  ```
- Stop workers and disable systemd timers:
  ```bash
  bash ~/agent-team/stop.sh --timers
  ```
  This terminates active workers and disables systemd user timers (`agent-claude.timer`, `agent-agy.timer`, `agent-planner.timer`), preventing future automated cycles from starting.

#### Stopping the dashboard

To stop the web dashboard itself:

```bash
agx down
# or
systemctl --user stop agent-dashboard.service
```

### How to update AGX

To update an existing AGX installation to the latest version:

1. Pull the latest commits from the Git repository:
   ```bash
   cd ~/agent-team && git pull
   ```

2. Run `install.sh` to update symlinks, verify Python packages, and check service files:
   ```bash
   bash install.sh
   ```
   `install.sh` is idempotent and will not overwrite existing configuration files or API keys.

3. Restart the user service so Python loads the updated modules into memory:
   ```bash
   systemctl --user restart agent-dashboard.service
   ```

4. If you use the pixel office service, restart it as well:
   ```bash
   systemctl --user restart agent-pixel.service
   ```

5. Perform a hard reload in any open dashboard browser tabs (`Ctrl+Shift+R` or `Cmd+Shift+R`) to load updated static assets (`app.js`, `app.css`).
