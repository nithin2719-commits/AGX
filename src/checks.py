#!/usr/bin/env python3
"""Quick checks after AGX's coding assistant creates or changes a file.

Reports syntax errors immediately back to the assistant (like editor diagnostics)
for Python, JSON, JS, Bash, TOML, YAML, and HTML. Python 3.10+ stdlib only.
"""
import json, os, shutil, subprocess
from html.parser import HTMLParser

VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
OPTIONAL_CLOSE = {"p", "li", "td", "tr", "th", "option", "dt", "dd", "thead", "tbody", "tfoot", "html", "head", "body"}
TEXT_EXTS = {".py", ".pyw", ".json", ".toml", ".yaml", ".yml", ".html", ".htm"}


def _res(ok, check, output=""):
    return {"ok": bool(ok), "check": str(check), "output": str(output)[:2000]}


def _run_cmd(cmd, timeout):
    if not shutil.which(cmd[0]):
        return None
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (subprocess.TimeoutExpired, OSError):
        return None


class _HTMLChecker(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack, self.error, self.in_raw = [], None, None

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if not self.in_raw:
            if t in ("script", "style"):
                self.in_raw = t
            elif t not in VOID_TAGS:
                self.stack.append(t)

    def handle_endtag(self, tag):
        t = tag.lower()
        if self.in_raw:
            self.in_raw = None if t == self.in_raw else self.in_raw
        elif t not in VOID_TAGS and not self.error:
            if t in self.stack:
                idx = len(self.stack) - 1 - self.stack[::-1].index(t)
                bad = [x for x in self.stack[idx + 1:] if x not in OPTIONAL_CLOSE]
                self.error = f"mismatched closing tag </{t}>, expected </{bad[-1]}>" if bad else None
                if not bad:
                    self.stack = self.stack[:idx]
            elif t not in OPTIONAL_CLOSE:
                self.error = f"unexpected closing tag </{t}>"


def _check_html(text):
    c = _HTMLChecker()
    try:
        c.feed(text)
        c.close()
    except Exception as e:
        return _res(False, "html", str(e))
    err = (f"unclosed tag <{c.in_raw}>" if c.in_raw else c.error)
    if not err:
        unclosed = [t for t in c.stack if t not in OPTIONAL_CLOSE]
        err = f"unclosed tag <{unclosed[-1]}>" if unclosed else None
    return _res(False, "html", err) if err else _res(True, "html")


def _check_python(path, text):
    try:
        compile(text, path, "exec")
        return _res(True, "python")
    except SyntaxError as e:
        lines = text.splitlines()
        line = e.text.rstrip("\r\n") if e.text else (lines[e.lineno - 1] if e.lineno and 1 <= e.lineno <= len(lines) else "")
        col = e.offset or 1
        msg = f"line {e.lineno or 1}, col {col}: {e.msg}"
        return _res(False, "python", f"{msg}\n{line}\n{' ' * max(0, col - 1) + '^'}" if line else msg)


def _check_json(text):
    if not text.strip():
        return _res(False, "json", "empty file")
    try:
        json.loads(text)
        return _res(True, "json")
    except json.JSONDecodeError as e:
        return _res(False, "json", f"line {e.lineno}, col {e.colno}: {e.msg}")


def _check_node(path, timeout):
    r = _run_cmd(["node", "--check", path], timeout)
    if not r:
        return None
    if r.returncode == 0:
        return _res(True, "node")
    abs_p = os.path.abspath(path)
    lines = [l for l in r.stderr.splitlines() if not l.startswith(abs_p) and abs_p not in l]
    first = [l for l in lines if "Error" in l][:1]           # the error itself first, then where
    return _res(False, "node", "\n".join(first + [l for l in lines if l not in first]).strip() or r.stderr.strip())


def _check_bash(path, timeout):
    r = _run_cmd(["bash", "-n", path], timeout)
    if not r:
        return None
    out = (r.stderr or r.stdout).replace(path + ": ", "").strip()    # "line 3: syntax error …"
    return _res(r.returncode == 0, "bash", "" if r.returncode == 0 else out)


def _toml_module():
    """tomllib (3.11+), else the tomli backport (a dependency on 3.10), else None."""
    try:
        import tomllib
        return tomllib
    except ImportError:
        try:
            import tomli
            return tomli
        except ImportError:
            return None


def _check_toml(text):
    mod = _toml_module()
    if mod is None:
        return None          # no parser at all: report "no check", never a silent pass
    try:
        mod.loads(text)
        return _res(True, "toml")
    except Exception as e:
        return _res(False, "toml", str(e))


def _check_yaml(text):
    try:
        import yaml
        for _ in yaml.safe_load_all(text):
            pass
        return _res(True, "yaml")
    except ImportError:
        return None
    except Exception as e:
        return _res(False, "yaml", str(e))


def check_file(path, timeout=10):
    """Check one file by its extension. Returns None when no check applies
    (unknown type, or the checker program is not installed), else
    {"ok": bool, "check": <short name>, "output": <str, at most 2000 chars>}."""
    try:
        if not os.path.exists(path) or os.path.isdir(path):
            return _res(False, "file", "no such file")
        with open(path, "rb") as f:
            if os.path.getsize(path) > 2 * 1024 * 1024 or b"\0" in f.read(4096):
                return None
        ext = os.path.splitext(path)[1].lower()
        if ext in (".js", ".mjs", ".cjs"):
            return _check_node(path, timeout)
        if ext in (".sh", ".bash"):
            return _check_bash(path, timeout)
        if ext not in TEXT_EXTS:
            return None
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
        dispatch = {".py": lambda: _check_python(path, text), ".pyw": lambda: _check_python(path, text),
                    ".json": lambda: _check_json(text), ".toml": lambda: _check_toml(text),
                    ".yaml": lambda: _check_yaml(text), ".yml": lambda: _check_yaml(text),
                    ".html": lambda: _check_html(text), ".htm": lambda: _check_html(text)}
        return dispatch[ext]() if ext in dispatch else None
    except Exception:
        return None


def describe(result):
    """One short line for the assistant: '' for None, 'check ok (python)' or 'check failed (python): <first line of output>'."""
    if not result:
        return ""
    kind = result.get("check", "")
    if result.get("ok"):
        return f"check ok ({kind})"
    first = (result.get("output") or "").strip().splitlines()
    msg = f": {first[0].strip()}" if first and first[0].strip() else ""
    return f"check failed ({kind}){msg}"
