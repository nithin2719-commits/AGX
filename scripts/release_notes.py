#!/usr/bin/env python3
"""Print one version's section of CHANGELOG.md (the release notes).

  scripts/release_notes.py 0.12.0
"""
import os, re, sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def notes(version, text):
    m = re.search(rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|\Z)", text, re.S | re.M)
    return m.group(1).strip() if m else None


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    with open(os.path.join(HERE, "CHANGELOG.md"), encoding="utf-8") as f:
        got = notes(sys.argv[1], f.read())
    if not got:
        sys.exit(f"CHANGELOG.md has no section for {sys.argv[1]}")
    print(got)
