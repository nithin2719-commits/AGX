#!/usr/bin/env python3
"""Set the AGX version everywhere it is stored: agx.py, agx_env/__init__.py and pyproject.toml.

usage: python3 scripts/bump_version.py X.Y.Z [--root DIR]
Prints the files it changed. Exits 2 on a bad version, 1 if a file is missing its version line."""

import argparse
import os
import re
import sys

FILES = (
    (os.path.join("src", "agx.py"), re.compile(r'^VERSION = "[^"]*"$', re.M), 'VERSION = "{v}"'),
    (os.path.join("src", "agx_env", "__init__.py"), re.compile(r'^VERSION = "[^"]*"$', re.M), 'VERSION = "{v}"'),
    ("pyproject.toml", re.compile(r'^version = "[^"]*"$', re.M), 'version = "{v}"'),
)


def bump(root, version):
    if not re.fullmatch(r"\d+\.\d+\.\d+", version or ""):
        raise ValueError(f"not a release version: {version!r} (want X.Y.Z)")
    changed = []
    for rel, pat, line in FILES:
        path = os.path.join(root, rel)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        new, n = pat.subn(line.format(v=version), text, count=1)
        if n != 1:
            raise LookupError(f"{rel}: no version line found")
        if new != text:
            with open(path, "w", encoding="utf-8") as f:
                f.write(new)
            changed.append(rel.replace(os.sep, "/"))
    return changed


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("version")
    ap.add_argument("--root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    a = ap.parse_args(argv)
    try:
        changed = bump(a.root, a.version)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    except (LookupError, OSError) as e:
        print(e, file=sys.stderr)
        return 1
    for rel in changed:
        print(rel)
    return 0


if __name__ == "__main__":
    sys.exit(main())
