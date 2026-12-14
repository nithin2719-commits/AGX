#!/usr/bin/env bash
# Disposable cross-platform Linux OS verification harness using cached Docker images:
#   - archlinux:latest
#   - debian:12
#   - ubuntu:24.04
# Copies sandbox source read-only into ephemeral /tmp/agx-work inside each container,
# validates clean install, first run, CLI, diagnose, /api/health, offline mode, core tests,
# and upgrade data-preservation without polluting host ~/.config or sandbox workspace.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TARGETS="${1:-arch debian ubuntu}"

run_inner_verify() {
  local distro="$1"
  cat <<'INNER'
set -euo pipefail
mkdir -p /tmp/agx-work
cp -a /src/. /tmp/agx-work/
rm -rf /tmp/agx-work/.venv /tmp/agx-work/state
cd /tmp/agx-work
export AGX_STATE_DIR=/tmp/agx-work/state

if [ "$TARGET_DISTRO" = "arch" ]; then
  pacman -Syu --noconfirm --needed python python-pip sqlite ca-certificates
  bash installers/arch/install.sh
elif [ "$TARGET_DISTRO" = "debian" ]; then
  apt-get update -qq
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends python3 python3-pip python3-venv sqlite3 ca-certificates
  bash installers/debian/install.sh
elif [ "$TARGET_DISTRO" = "ubuntu" ]; then
  apt-get update -qq
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends python3 python3-pip python3-venv sqlite3 ca-certificates
  bash installers/ubuntu/install.sh
fi

echo "=== [$TARGET_DISTRO] 1. CLI Version & Launcher ==="
./agx --version
echo "=== [$TARGET_DISTRO] 2. Platform & Diagnose ==="
./agx diagnose | .venv/bin/python -c "import sys,json; d=json.load(sys.stdin); print('os=',d['platform']['os'],'family=',d['platform']['distro'].get('family'),'ok=',bool(d['version']=='4.0.0'))"

echo "=== [$TARGET_DISTRO] 3. Clean DB, Offline Mode & /api/health Startup ==="
echo 'export AGX_TEST_KEEP="preserve-me"' >> /tmp/agx-work/config.env
chmod 600 /tmp/agx-work/config.env
AGX_OFFLINE=1 .venv/bin/python - <<'PY'
import os, json, threading, socketserver, time, urllib.request
import memory_os, providers, api, dashboard
from agx_env.platforms import detect

assert providers.is_offline() is True
r = memory_os.add_memory("Container smoke test memory", scope="project", subject="os-verify")
assert r["ok"], r
h_api = api.health()
assert "status" in h_api and "version" in h_api

socketserver.ThreadingTCPServer.allow_reuse_address = True
srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), dashboard.H)
port = srv.server_address[1]
t = threading.Thread(target=srv.serve_forever, daemon=True)
t.start()
try:
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=3) as resp:
        data = json.loads(resp.read().decode())
        import agx_env
        assert data["version"] == agx_env.VERSION, (data["version"], agx_env.VERSION)
        print("dashboard /api/health:", data["status"])
finally:
    srv.shutdown()
    srv.server_close()
PY

echo "=== [$TARGET_DISTRO] 4. Re-run installer (Upgrade Data Preservation) ==="
bash "installers/$TARGET_DISTRO/install.sh"
grep -q "AGX_TEST_KEEP" /tmp/agx-work/config.env
test -f /tmp/agx-work/state/memory_os.db

echo "=== [$TARGET_DISTRO] 5. Core, Cross-Platform & Security Test Subset ==="
PYTHONPATH=. .venv/bin/python -m unittest discover -s tests/agx4 -t . -v
echo "CONTAINER_PASS:$TARGET_DISTRO"
INNER
}

for target in $TARGETS; do
  case "$target" in
    arch) img="archlinux:latest" ;;
    debian) img="debian:12" ;;
    ubuntu) img="ubuntu:24.04" ;;
    *) echo "Unknown target: $target" >&2; exit 2 ;;
  esac
  echo ">>> Running container verification: $target ($img) <<<"
  docker run --rm \
    -e "TARGET_DISTRO=$target" \
    -v "$ROOT:/src:ro" \
    "$img" \
    bash -c "$(run_inner_verify "$target")"
done
