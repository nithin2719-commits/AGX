# Packaging AGX

AGX ships as a wheel (`agx-<version>-py3-none-any.whl`) and a source distribution (`agx-<version>.tar.gz`). Both are built from `pyproject.toml` with setuptools. Installing either one gives you the `agx` command and a dashboard that serves its full web UI, with no Git checkout needed.

## What goes in

| Part | Configured by | Installed as |
|---|---|---|
| The modules in `src/` (`agx.py`, `dashboard.py`, `providers.py`, …) | `[tool.setuptools] py-modules` | top-level modules in `site-packages` |
| `agx_env` and its subpackages | `[tool.setuptools] packages` (explicit list) | `site-packages/agx_env/…` |
| Dashboard UI: `web/index.html`, `web/login.html`, `web/app.css`, `web/app.js` | `packages` entry `agx_env.web`, `[tool.setuptools.package-dir] "agx_env.web" = "web"`, `[tool.setuptools.package-data] "agx_env.web" = ["*.html", "*.css", "*.js"]` | `site-packages/agx_env/web/` |
| `agx` command | `[project.scripts] agx = "agx:main"` | venv `bin/agx` (`Scripts\agx.exe`) |

The UI files stay in `web/` in the source tree: a checkout serves them in place, and the build copies them into `agx_env/web/`. The sdist includes `web/`, so building from it produces the same wheel.

Not packaged (these come with a checkout or the OS installers): the bash launcher `agx`, the crew shell scripts (`stop.sh`, `add-project.sh`, `build-graph.sh`, …), the graph memory, systemd units, the installers and the tests.

**When you add a subpackage under `src/agx_env/`**, add it to `packages`. **When you add a UI file**, make sure a `package-data` pattern matches it. `test_h5_packaging_ships_every_agx_env_package_and_ui_file` fails if either is missed.

## Optional pieces (decided for 4.1)

Only `rich`, `prompt-toolkit` and (below Python 3.11) `tomli` are required. Everything else is an extra, and AGX runs without it:

| Extra | Brings | Without it |
|---|---|---|
| `pictures` (`pillow`) | wallpaper behind the glass look, accent colour from it, playing track's cover art, picture preview in the terminal | no wallpaper (black), default accent, no cover; a text line stands in for a picture. `/wall.jpg` and `/art.jpg` answer 404, nothing crashes |
| `voice` | speech to text and text to speech | voice controls say the models are missing |
| `browser` | Playwright browser automation | the browser tool is unavailable |

**Pillow is optional, not mandatory**: it is a visual nicety, a mandatory install would add about 4 MB for everyone, and the code already degrades. Install it with `pip install pillow`. The tests that need Pillow skip without it, and `tests/test_computer_phone.py::NoPillow` checks the without-Pillow behaviour on purpose. `verify_wheel_dashboard.py` installs into a fresh environment, so it exercises the without-Pillow case for real.

## How the dashboard finds its UI

In this order, it uses the first folder that holds all four files:

1. `AGX_WEB_DIR`, if set;
2. `web/` in the AGX folder (a source checkout);
3. `agx_env/web/` inside the installed package (a wheel or sdist install).

If none does, the dashboard still starts (the API works). It logs the folders it searched and the fix, and answers the UI routes with HTTP 503 and the same explanation. `agx up` checks for that 503 and exits with an error.

Writable files never go into `site-packages`. A checkout keeps `settings.json`, `logs/`, `projects.conf` and `state/` in the AGX folder. An installed package uses the user data directory (`~/.local/share/agx`, `%LOCALAPPDATA%\AGX` on Windows); `AGX_DATA_DIR` and `AGX_STATE_DIR` override.

## Building

Build from a clean export rather than the working tree, so stray files and `build/` folders never end up in an artifact:

```bash
python -m pip install build setuptools wheel
python scripts/diagnostics/verify_wheel_dashboard.py --keep      # builds both, verifies, keeps the folder
# or by hand:
git ls-files -co --exclude-standard -z | tar --null -T - -cf - | tar -xf - -C /tmp/agx-src
python -m build --no-isolation --outdir dist /tmp/agx-src
```

## Verifying

`scripts/diagnostics/verify_wheel_dashboard.py` is the end-to-end check, and CI runs it. For the wheel and the sdist, each in a fresh virtual environment, it:

- installs the artifact (dependencies from the package index);
- checks the installed `agx_env/web/` files are byte-identical to `web/`;
- from a neutral folder, with a temporary `HOME`, offline and on a free port, runs `agx --version`, `agx --help`, `agx diagnose`, `agx up`, `agx status` and `agx down`;
- fetches `/`, `/app.css` and `/app.js` over HTTP and compares them with `web/` (the page with its token filled in);
- has the installed dashboard load `login.html` (that page is only served to remote tailnet browsers, and a non-local `Host` must still get 403);
- checks nothing was written into `site-packages`;
- for the wheel, hides the UI files and checks for the actionable error and the 503.

Options: `--wheel-python` and `--sdist-python` pick the interpreters; `--dist DIR` reuses built artifacts. It exits 0 only when every check passes.

## Releasing (needs approval)

The version appears in three places, which must agree: `pyproject.toml` (`version`), `src/agx.py` (`VERSION`) and `src/agx_env/__init__.py` (`VERSION`). `scripts/diagnostics/verify_os_containers.sh` also asserts the version. Rename `## [Unreleased]` in `CHANGELOG.md` to `## [<version>] - <date>`. CI's `scripts/release_notes.py` check fails if the section is missing.
