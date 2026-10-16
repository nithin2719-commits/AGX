"""Compact map of a codebase: source files with classes, functions, and methods.

Each source file is listed with its symbols, one per line, so AGX's coding assistant
(often a small free model with a short context) sees the shape of a repo before reading files.
Python 3.10+ standard library only, no tree-sitter.
"""

import os
import re
import subprocess

SKIP_DIRS = {
    ".git", "node_modules", "__pycache__", ".venv", "venv", ".mypy_cache", ".pytest_cache",
    "dist", "build", ".next", "target", ".tox", ".idea", ".vscode", "vendor",
}
EXTS = {
    ".py", ".js", ".jsx", ".mjs", ".ts", ".tsx", ".go", ".rs", ".java", ".kt", ".cs",
    ".c", ".h", ".cc", ".cpp", ".hpp", ".rb", ".php", ".sh", ".swift", ".lua", ".dart", ".scala",
}
_CF_KW = {"if", "for", "while", "switch", "catch", "return", "synchronized", "do", "try", "else", "finally"}
_C_SKIP = ("#", "typedef", "return", "else", "//", "/*", "*")


def source_files(root, limit=3000):
    """Relative paths of source files under root, sorted."""
    try:
        res = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
            cwd=root, capture_output=True, text=True, timeout=10, check=True,
        )
        files = [
            p.strip().replace("\\", "/") for p in res.stdout.splitlines()
            if p.strip() and os.path.splitext(p.strip())[1].lower() in EXTS
            and os.path.isfile(os.path.join(root, p.strip().replace("\\", "/")))
        ]
        files.sort()
        return files[:limit]
    except Exception:
        pass
    files = []
    try:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
            for f in filenames:
                if not f.startswith(".") and os.path.splitext(f)[1].lower() in EXTS:
                    files.append(os.path.relpath(os.path.join(dirpath, f), root).replace("\\", "/"))
        files.sort()
        return files[:limit]
    except Exception:
        return []


def _trim(label):
    label = label.strip()
    return (label[:100] + "…") if len(label) > 100 else label


def symbols(path, text):
    """List of (depth, line_no, label) for one file, found with per-language regexes."""
    try:
        ext = os.path.splitext(path)[1].lower()
        res, in_cls = [], False
        lines = text.splitlines()

        if ext == ".py":
            for i, line in enumerate(lines, 1):
                s = line.rstrip()
                if not s or s.lstrip().startswith("#"):
                    continue
                if not line[0].isspace():
                    is_cls = s.startswith("class ") or bool(re.match(r"^class\b", s))
                    is_fn = s.startswith(("def ", "async def "))
                    if is_cls or is_fn:
                        in_cls = is_cls
                        idx = s.rfind(")")
                        lbl = s[: idx + 1] if idx != -1 else s.split(":", 1)[0]
                        res.append((0, i, _trim(lbl)))
                    else:
                        in_cls = False
                elif in_cls and (line.startswith("    def ") or line.startswith("    async def ")):
                    st = s.strip()
                    idx = st.rfind(")")
                    lbl = st[: idx + 1] if idx != -1 else st.split(":", 1)[0]
                    res.append((1, i, _trim(lbl)))
        elif ext in {".js", ".jsx", ".mjs", ".ts", ".tsx"}:
            for i, line in enumerate(lines, 1):
                s = line.strip()
                if not s or s.startswith(("//", "/*", "*")):
                    continue
                if not line[0].isspace():
                    if re.match(r"^(?:export\s+(?:default\s+)?)?class\b", s):
                        in_cls = True
                        res.append((0, i, _trim(s.rstrip("{").strip())))
                    elif re.match(r"^(?:export\s+(?:default\s+)?)?(?:async\s+)?function\b", s):
                        in_cls = False
                        res.append((0, i, _trim(s.rstrip("{").strip())))
                    elif re.match(r"^(?:export\s+)?const\s+\w+\s*=\s*(?:async\s*)?(?:\([^)]*\)|\w+)\s*=>", s):
                        in_cls = False
                        res.append((0, i, _trim(s.rstrip("{").strip())))
                    elif ext in {".ts", ".tsx"} and re.match(r"^(?:export\s+)?(?:interface\s+\w+|type\s+\w+\s*=)", s):
                        in_cls = False
                        res.append((0, i, _trim(s.rstrip("{").strip())))
                    elif s.startswith("}"):
                        in_cls = False
                elif in_cls and re.match(r"^(?:  |    )(?!\s)", line):
                    m = re.match(r"^\s*(?:async\s+)?(?:\*\s*)?([a-zA-Z_$][\w$]*)\s*\([^)]*\)\s*\{?", line)
                    if m and m.group(1) not in _CF_KW:
                        res.append((1, i, _trim(s.rstrip("{").strip())))
        elif ext == ".go":
            for i, line in enumerate(lines, 1):
                s = line.strip()
                if line and not line[0].isspace() and not line.startswith("//"):
                    if re.match(r"^func\s+(?:\([^)]+\)\s+)?\w+\s*\(", s) or re.match(r"^type\s+\w+\s+(?:struct|interface)\b", s):
                        res.append((0, i, _trim(s.rstrip("{").strip())))
        elif ext == ".rs":
            in_impl = False
            for i, line in enumerate(lines, 1):
                s = line.strip()
                if not s or s.startswith("//"):
                    continue
                if not line[0].isspace():
                    if re.match(r"^impl\b", s):
                        in_impl = True
                        res.append((0, i, _trim(s.rstrip("{").strip())))
                    elif re.match(r"^(?:pub(?:\([^)]*\))?\s+)?(?:fn|struct|enum|trait)\b", s):
                        in_impl = False
                        res.append((0, i, _trim(s.rstrip("{;").strip())))
                    elif s.startswith("}"):
                        in_impl = False
                elif in_impl and line.startswith("    ") and not line.startswith("     "):
                    if re.match(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?fn\s+\w+", line):
                        res.append((1, i, _trim(s.rstrip("{;").strip())))
        elif ext in {".java", ".kt", ".cs", ".scala", ".swift", ".dart"}:
            for i, line in enumerate(lines, 1):
                s = line.strip()
                if not s or s.startswith(("//", "/*", "*", "@")):
                    continue
                if not line[0].isspace():
                    if re.match(r"^(?:[\w<>[\]?]+\s+)*(?:class|interface|enum|object|struct)\s+\w+", s):
                        res.append((0, i, _trim(s.rstrip("{").strip())))
                elif line.startswith("    ") and not line.startswith("     "):
                    m = re.match(r"^\s*(?:[\w<>[\]?*&]+\s+)*([a-zA-Z_]\w*)\s*\([^)]*\)[^{]*\{\s*$", line)
                    if m and m.group(1) not in _CF_KW:
                        res.append((1, i, _trim(s.rstrip("{").strip())))
        elif ext in {".c", ".h", ".cc", ".cpp", ".hpp"}:
            for i, line in enumerate(lines, 1):
                s = line.strip()
                if not line or line[0].isspace() or any(line.startswith(k) for k in _C_SKIP):
                    continue
                if re.match(r"^(?:struct|class)\s+\w+", s) or (s.endswith(("{", ")", ";")) and re.match(r"^(?:[\w*:]+\s+)+[~*&]*\w+\s*\([^;{}]*\)", s)):
                    res.append((0, i, _trim(s.rstrip("{;").strip())))
        elif ext == ".rb":
            for i, line in enumerate(lines, 1):
                m = re.match(r"^(\s*)(?:class\s+[A-Z]\w*|module\s+[A-Z]\w*|def\s+[a-zA-Z_]\w*[!?=]?)", line)
                if m:
                    res.append((min(2, len(m.group(1)) // 2), i, _trim(line.strip())))
        elif ext == ".php":
            for i, line in enumerate(lines, 1):
                s = line.strip()
                if re.match(r"^(?:[\w\s]+\s+)?class\s+\w+", s):
                    res.append((0, i, _trim(s.rstrip("{").strip())))
                elif re.match(r"^(?:[\w\s]+\s+)?function\s+\w+\s*\(", s):
                    d = 1 if line[0].isspace() else 0
                    res.append((d, i, _trim(s.rstrip("{").strip())))
        elif ext == ".sh":
            for i, line in enumerate(lines, 1):
                s = line.strip()
                if re.match(r"^(?:function\s+)?[\w:-]+\s*\(\)\s*\{?", s) or re.match(r"^function\s+[\w:-]+", s):
                    res.append((0, i, _trim(s.rstrip("{").strip())))
        elif ext == ".lua":
            for i, line in enumerate(lines, 1):
                s = line.strip()
                if re.match(r"^(?:local\s+)?function\s+[\w.:]+\s*\(", s):
                    res.append((0, i, _trim(s)))

        return res
    except Exception:
        return []


def repo_map(root, max_chars=12000, focus=None, per_file=30):
    """Generate compact repository symbol map within max_chars limit. A file
    shows at most `per_file` symbols (then "… N more"), so one big file cannot
    crowd the others out; files matching `focus` show all of theirs."""
    all_paths = source_files(root)
    valid_files, file_syms = [], {}
    for p in all_paths:
        full = os.path.join(root, p)
        try:
            with open(full, "rb") as f:
                head = f.read(4096)
                if b"\x00" in head:
                    continue
                text = (head + f.read(400 * 1024 - len(head))).decode("utf-8", errors="replace")
        except Exception:
            continue
        valid_files.append(p)
        file_syms[p] = symbols(p, text)

    def sort_key(p):
        return (0 if (focus and focus in p) else 1, p.count("/"), p)

    with_syms = sorted([p for p in valid_files if file_syms[p]], key=sort_key)
    no_syms = sorted([p for p in valid_files if not file_syms[p]], key=sort_key)
    ordered = with_syms + no_syms

    blocks, cur_len = [], 0
    for p in ordered:
        syms = file_syms[p]
        cap = len(syms) if (focus and focus in p) else per_file
        lines = [p] + [f"{' ' * (2 * d + 2)}{lbl}" for d, _, lbl in syms[:cap]]
        if len(syms) > cap:
            lines.append(f"  … {len(syms) - cap} more (repo_map with focus={p!r} shows them)")
        block = "\n".join(lines)
        add_len = len(block) + (1 if blocks else 0)
        if cur_len + add_len > max_chars:
            msg = f"… {len(ordered) - len(blocks)} more files (narrow it with focus)"
            map_txt = ("\n".join(blocks) + "\n" + msg) if blocks else msg
            return {"root": root, "files": len(blocks), "map": map_txt, "truncated": True}
        blocks.append(block)
        cur_len += add_len

    return {"root": root, "files": len(blocks), "map": "\n".join(blocks), "truncated": False}
