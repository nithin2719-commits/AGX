#!/usr/bin/env bash
# Make a release: scripts/release.sh 0.12.0
#
# Checks CHANGELOG.md has a section for the version, sets the version in agx.py,
# agx_env/__init__.py and pyproject.toml (scripts/bump_version.py),
# runs the tests and the web app's syntax check, commits the version bump if
# there is one, and tags it. Nothing is pushed: when you are happy,
#   git push && git push origin v0.12.0
# and the release workflow publishes the GitHub release from the changelog.
set -euo pipefail
cd "$(dirname "$0")/.."
v="${1:-}"
[[ "$v" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "usage: scripts/release.sh X.Y.Z"; exit 2; }
git diff --quiet && git diff --cached --quiet || { echo "commit or stash your changes first"; exit 1; }
git rev-parse -q --verify "refs/tags/v$v" >/dev/null && { echo "v$v is already tagged"; exit 1; }
python3 scripts/release_notes.py "$v" >/dev/null
VFILES="src/agx.py src/agx_env/__init__.py pyproject.toml"     # every place the version lives (scripts/bump_version.py)
python3 scripts/bump_version.py "$v" >/dev/null
python3 -m unittest discover -s tests -t . >/dev/null 2>&1 || { echo "tests fail: python3 -m unittest discover -s tests -t . -v"; git checkout $VFILES; exit 1; }
node --check web/app.js
if ! git diff --quiet $VFILES; then
  git commit -q -m "Version $v" $VFILES
fi
git tag -a "v$v" -m "AGX $v"
echo "tagged v$v. Publish it with: git push && git push origin v$v"
