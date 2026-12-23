# Installing AGX

You need Python 3.10 or newer and git. Nothing you already have is overwritten: keys (`config.env`), settings and chats
stay as they are when an installer runs again.

## Linux, in one command

```bash
curl -fsSL https://raw.githubusercontent.com/nithin2719-commits/AGX/main/install.sh | bash
```

This puts AGX in `~/agx` (set `AGX_HOME` for another place), gets the terminal's packages, links the `agx` command, and
installs a user service that starts the dashboard with your session. It needs no root and changes nothing outside your
home folder. Tried on clean Arch, Debian 12 and Ubuntu 24.04 systems on 22 December 2026.

## With the system packages too

These installers use your package manager (they ask for your password) and can add the optional parts:

| | Command | Guide |
|---|---|---|
| Arch Linux | `bash installers/arch/install.sh` | [ARCH.md](ARCH.md) |
| Debian 12, 13 | `bash installers/debian/install.sh` | [DEBIAN.md](DEBIAN.md) |
| Ubuntu 22.04, 24.04 and newer | `bash installers/ubuntu/install.sh` | [UBUNTU.md](UBUNTU.md) |
| Windows 10, 11 | `.\installers\windows\setup.ps1` | [WINDOWS.md](WINDOWS.md) |

| Option (Linux / Windows) | Adds |
|---|---|
| `--with-voice` / `-WithVoice` | listening and speaking |
| `--with-browser` / `-WithBrowser` | a browser AGX can use |
| `--with-desktop` / `-WithDesktop` | the small desktop display |

[bubblewrap](https://github.com/containers/bubblewrap) is worth having on Linux: with it, commands and code run in a
sandbox. The installers above add it.

## The first model

AGX needs one model to talk to. The quickest way is a free key:

```bash
agx key              # every provider, where to get its key, and which ones you have
agx key nvidia       # paste one; it is hidden while you type and tried at once
```

[opencode](https://opencode.ai) and [Ollama](https://ollama.com) work without a key.

## Check it

```bash
agx --version
agx diagnose         # what works here and what is missing
agx up               # then open http://localhost:8765
```

On Windows: `.\installers\windows\agx.cmd --version` and `.\installers\windows\diagnose.ps1`.

## Installing from a wheel (pip)

The installers above set up the full environment: systemd units or the process launcher, the crew shell scripts, and the optional voice, browser and desktop extras. If you only need the `agx` CLI and the web dashboard, a wheel is enough:

```bash
python -m venv ~/.venvs/agx && . ~/.venvs/agx/bin/activate     # Windows: ~\.venvs\agx\Scripts\Activate.ps1
pip install ./agx_ai-4.4.0-py3-none-any.whl                     # the file itself: the name "agx" on PyPI is another product
agx --version
agx up            # starts the dashboard on http://127.0.0.1:8765 (AGX_PORT changes the port)
agx status
agx down
```

What a pip install contains, and where it keeps its files:

| | Location |
|---|---|
| Code, and the dashboard UI (`agx_env/web/`: `index.html`, `login.html`, `app.css`, `app.js`) | the venv's `site-packages` |
| Runtime state (token, PID file, databases) | `~/.local/share/agx/state` (`%LOCALAPPDATA%\AGX\state` on Windows); `AGX_STATE_DIR` overrides |
| Settings, logs, project list | `~/.local/share/agx` (`%LOCALAPPDATA%\AGX`); `AGX_DATA_DIR` overrides |

Nothing is written into `site-packages`. If the dashboard cannot find its UI files, `agx up` fails and the page answers 503, both naming the folders it searched and the fix: reinstall with `pip install --force-reinstall` and the same file, or set `AGX_WEB_DIR` to a folder holding the four files. The API keeps working in the meantime.

A pip install does **not** include the crew shell scripts (`stop.sh`, `add-project.sh`, ...), systemd units or the optional extras. The dashboard says so when you use those controls. Use a checkout and its installer for them.

Verified on Linux: a wheel on Python 3.10 and the sdist on Python 3.14, each in a clean virtual environment. The pip install has not yet been run on Windows.

See [docs/PACKAGING.md](../PACKAGING.md) for how the packages are built and verified.

## Updating, and going back

`agx upgrade` gets the newest version and restarts AGX (`--check` only looks). On Windows, `update.ps1` also makes a
backup of the memory first. To make one yourself:

```bash
python3 -c "import memory_os; print(memory_os.backup_memory())"      # in the AGX folder
```

To go back, `git log --oneline` lists the versions and `git switch --detach <version>` opens one.
