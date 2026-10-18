#!/usr/bin/env bash
# Make a release: scripts/release.sh 0.12.0
#
# Checks CHANGELOG.md has a section for the version, sets VERSION in agx.py,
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
sed -i -E "s/^VERSION = \"[^\"]*\"/VERSION = \"$v\"/" agx.py
python3 -m unittest discover -s tests >/dev/null 2>&1 || { echo "tests fail: python3 -m unittest discover -s tests -v"; git checkout agx.py; exit 1; }
node --check web/app.js
if ! git diff --quiet agx.py; then
  git commit -q -m "Version $v" agx.py
fi
git tag -a "v$v" -m "AGX $v"
echo "tagged v$v. Publish it with: git push && git push origin v$v"
