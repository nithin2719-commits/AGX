#!/usr/bin/env python3
"""Universal file analyzer for AGX: PDF, ZIP/TAR archives, DOCX/XLSX/PPTX/ODF, CSV/HTML, SQLite, and binaries.

Used by agent.py (`read_file`) and workspace.py (`ws_file_analyze` for web file drops).
Uses optional `docling` / `pdfplumber` when available, falling back to Python stdlib + `pdftotext` / `file`.
"""
import csv
from html.parser import HTMLParser
import io
import os
import re
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
import xml.etree.ElementTree as ET
import zipfile


UNPACKED = 64 * 2**20      # the most one file inside a document may grow to: a 600 KB file can hold gigabytes of nothing


def _part(zf, name):
    """A file from inside a document, refused when it unpacks to more than any real document has. The size written in the
    archive is only a claim, so what comes out is counted."""
    with zf.open(name) as fh:
        raw = fh.read(UNPACKED + 1)
    if len(raw) > UNPACKED:
        raise ValueError(f"{name} unpacks to more than {_fmt_size(UNPACKED)}, which no normal document does")
    return raw


def _fmt_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n} B" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n} B"


def _xml_text(raw_xml):
    root = ET.fromstring(raw_xml)
    return " ".join(t.strip() for t in root.itertext() if t and t.strip())


def _analyze_zip_archive(data, name):
    buf = io.BytesIO(data)
    with zipfile.ZipFile(buf) as zf:
        infos = zf.infolist()
        lines = [f"ZIP archive: {name} ({len(infos)} entries, {_fmt_size(len(data))})"]
        previews = []
        for info in infos[:300]:
            flag = "/" if info.is_dir() else ""
            lines.append(f"  {info.filename}{flag}  ({_fmt_size(info.file_size)})")
            if (not info.is_dir() and len(previews) < 8 and 0 < info.file_size <= 64_000
                    and not info.filename.startswith("__MACOSX/")):
                try:
                    with zf.open(info) as fh:
                        raw = fh.read(64_000)
                    if b"\0" not in raw[:2000]:
                        txt = raw.decode("utf-8", "replace").strip()
                        if txt:
                            previews.append(f"--- {info.filename} ---\n{txt[:4000]}")
                except Exception:
                    pass
        if len(infos) > 300:
            lines.append(f"  ... ({len(infos) - 300} more entries)")
        if previews:
            lines.append("\nText file previews inside archive:\n" + "\n\n".join(previews))
        return "\n".join(lines), "zip"


def _analyze_tar_archive(data, name):
    buf = io.BytesIO(data)
    with tarfile.open(fileobj=buf, mode="r:*") as tf:
        members = tf.getmembers()
        lines = [f"TAR archive: {name} ({len(members)} entries, {_fmt_size(len(data))})"]
        previews = []
        for m in members[:300]:
            kind = "/" if m.isdir() else ""
            lines.append(f"  {m.name}{kind}  ({_fmt_size(m.size)})")
            if m.isfile() and len(previews) < 8 and 0 < m.size <= 64_000:
                try:
                    f = tf.extractfile(m)
                    if f:
                        raw = f.read(64_000)
                        if b"\0" not in raw[:2000]:
                            txt = raw.decode("utf-8", "replace").strip()
                            if txt:
                                previews.append(f"--- {m.name} ---\n{txt[:4000]}")
                except Exception:
                    pass
        if len(members) > 300:
            lines.append(f"  ... ({len(members) - 300} more entries)")
        if previews:
            lines.append("\nText file previews inside archive:\n" + "\n\n".join(previews))
        return "\n".join(lines), "tar"


def _analyze_docx(data):
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        parts = []
        for member in sorted(zf.namelist()):
            if member == "word/document.xml" or re.match(r"word/(header|footer)\d*\.xml$", member):
                raw = _part(zf, member)
                root = ET.fromstring(raw)
                paras = []
                for p in root.iter():
                    if p.tag.endswith("}p"):
                        txt = "".join(t for t in p.itertext() if t)
                        if txt.strip():
                            paras.append(txt.strip())
                if paras:
                    parts.append("\n".join(paras))
        return "\n\n".join(parts) or "(empty DOCX)", "docx"


def _analyze_xlsx(data):
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        shared = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(_part(zf, "xl/sharedStrings.xml"))
            for si in root:
                shared.append("".join(t for t in si.itertext()))
        sheets = sorted(n for n in zf.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n))
        out = []
        for s in sheets[:12]:
            out.append(f"=== {os.path.basename(s)} ===")
            root = ET.fromstring(_part(zf, s))
            for row in root.iter():
                if not row.tag.endswith("}row"):
                    continue
                vals = []
                for c in row:
                    if not c.tag.endswith("}c"):
                        continue
                    t = c.attrib.get("t", "")
                    v_el = next((ch for ch in c if ch.tag.endswith("}v")), None)
                    is_el = next((ch for ch in c if ch.tag.endswith("}is")), None)
                    val = ""
                    if t == "s" and v_el is not None and v_el.text:
                        idx = int(v_el.text)
                        val = shared[idx] if 0 <= idx < len(shared) else v_el.text
                    elif t == "inlineStr" and is_el is not None:
                        val = "".join(is_el.itertext())
                    elif v_el is not None and v_el.text is not None:
                        val = v_el.text
                    vals.append(val)
                if any(v.strip() for v in vals):
                    out.append(" | ".join(vals))
        return "\n".join(out) or "(empty XLSX)", "xlsx"


def _analyze_pptx(data):
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        slides = sorted(
            (n for n in zf.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)),
            key=lambda s: int(re.search(r"(\d+)", os.path.basename(s)).group(1)),
        )
        out = []
        for s in slides:
            txt = _xml_text(_part(zf, s))
            if txt:
                out.append(f"=== {os.path.basename(s)} ===\n{txt}")
        return "\n\n".join(out) or "(empty PPTX)", "pptx"


def _analyze_odf(data):
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        if "content.xml" in zf.namelist():
            return _xml_text(_part(zf, "content.xml")) or "(empty ODF)", "odf"
    return "(empty ODF)", "odf"


def _analyze_sqlite(data, name):
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tf:
        tf.write(data)
        tmp = tf.name
    try:
        conn = sqlite3.connect(f"file:{tmp}?mode=ro", uri=True)
        cur = conn.cursor()
        tables = cur.execute(
            "SELECT name, sql FROM sqlite_master WHERE type IN ('table', 'view') ORDER BY name"
        ).fetchall()
        lines = [f"SQLite database: {name} ({len(tables)} tables/views, {_fmt_size(len(data))})"]
        for tname, sql in tables[:40]:
            try:
                cnt = cur.execute(f'SELECT COUNT(*) FROM "{tname.replace(chr(34), chr(34)*2)}"').fetchone()[0]
            except Exception:
                cnt = "?"
            lines.append(f"\n-- {tname} ({cnt} rows)")
            if sql:
                lines.append(sql)
            try:
                rows = cur.execute(f'SELECT * FROM "{tname.replace(chr(34), chr(34)*2)}" LIMIT 5').fetchall()
                if rows:
                    lines.append("Sample rows: " + json_preview(rows))
            except Exception:
                pass
        conn.close()
        return "\n".join(lines), "sqlite"
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def json_preview(rows):
    return "; ".join(repr(r)[:200] for r in rows)


def _docling_markdown(data, suffix):
    """Use Docling DocumentConverter when installed; return Markdown or None."""
    if os.environ.get("AGX_DISABLE_DOCLING") == "1":
        return None
    try:
        from docling.document_converter import DocumentConverter  # type: ignore
    except Exception:
        return None
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tf:
            tf.write(data)
            tmp = tf.name
        conv = DocumentConverter()
        res = conv.convert(tmp)
        md = res.document.export_to_markdown() if getattr(res, "document", None) else ""
        return (md or "").strip() or None
    except Exception:
        return None
    finally:
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass


def _md_table(rows, max_rows=200):
    clean = [[re.sub(r"\s+", " ", str(c or "")).replace("|", "\\|").strip() for c in r] for r in rows[:max_rows]]
    clean = [r for r in clean if any(r)]
    if not clean:
        return ""
    cols = max(len(r) for r in clean)
    norm = [r + [""] * (cols - len(r)) for r in clean]
    out = ["| " + " | ".join(norm[0]) + " |", "| " + " | ".join("---" for _ in range(cols)) + " |"]
    for row in norm[1:]:
        out.append("| " + " | ".join(row) + " |")
    if len(rows) > max_rows:
        out.append(f"\n_({len(rows) - max_rows} more rows omitted)_")
    return "\n".join(out)


def _analyze_pdf(data):
    docling_md = _docling_markdown(data, ".pdf")
    if docling_md:
        return docling_md, "pdf"
    try:
        import pdfplumber  # type: ignore
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            pages = []
            for idx, page in enumerate(pdf.pages, 1):
                parts = []
                txt = (page.extract_text() or "").strip()
                if txt:
                    parts.append(txt)
                for tbl in page.extract_tables() or []:
                    md_t = _md_table(tbl, max_rows=100)
                    if md_t:
                        parts.append(md_t)
                if parts:
                    pages.append(f"## Page {idx}\n\n" + "\n\n".join(parts))
            out = "\n\n".join(pages).strip()
            if out:
                return out, "pdf"
    except Exception:
        pass
    if not shutil.which("pdftotext"):
        raise RuntimeError("pdftotext is not installed (install poppler or pdfplumber/docling)")
    r = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", "-", "-"],
                       input=data, capture_output=True, timeout=60)
    text = r.stdout.decode("utf-8", "replace").strip()
    if not text:
        raise RuntimeError("no extractable text in PDF (it may be a scanned image)")
    return text, "pdf"


def _analyze_csv(data, name):
    raw = data.decode("utf-8", "replace")
    delim = "\t" if name.lower().endswith(".tsv") else ","
    try:
        rows = list(csv.reader(io.StringIO(raw), delimiter=delim))
    except Exception:
        return raw, "text"
    if not rows:
        return raw, "csv"
    md = _md_table(rows, max_rows=200)
    header = f"# {name} ({len(rows)} row{'s' if len(rows) != 1 else ''})\n\n"
    return header + (md or raw), "csv"


class _HtmlToMd(HTMLParser):
    def __init__(self):
        super().__init__()
        self.out = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t in ("script", "style", "noscript", "svg"):
            self.skip += 1
        elif t in ("h1", "h2", "h3", "h4"):
            self.out.append("\n\n" + "#" * int(t[1]) + " ")
        elif t == "li":
            self.out.append("\n- ")
        elif t in ("p", "br", "tr", "div", "section", "article"):
            self.out.append("\n")

    def handle_endtag(self, tag):
        t = tag.lower()
        if t in ("script", "style", "noscript", "svg") and self.skip:
            self.skip -= 1
        elif t in ("h1", "h2", "h3", "h4", "p"):
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def _analyze_html(data, name):
    docling_md = _docling_markdown(data, ".html")
    if docling_md:
        return docling_md, "html"
    p = _HtmlToMd()
    p.feed(data.decode("utf-8", "replace"))
    cleaned = re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+\n", "\n", "".join(p.out))).strip()
    return cleaned or data.decode("utf-8", "replace"), "html"


def _analyze_binary(data, name):
    desc = "binary data"
    if shutil.which("file"):
        try:
            r = subprocess.run(["file", "-b", "-"], input=data[:65536], capture_output=True, timeout=5)
            out = r.stdout.decode("utf-8", "replace").strip()
            if out:
                desc = out
        except Exception:
            pass
    lines = [f"Binary file: {name} ({_fmt_size(len(data))})", f"Type: {desc}", "", "Hex preview (first 256 bytes):"]
    head = data[:256]
    for off in range(0, len(head), 16):
        chunk = head[off:off + 16]
        hex_part = " ".join(f"{b:02x}" for b in chunk)
        asc_part = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        lines.append(f"  {off:04x}: {hex_part:<47}  {asc_part}")
    strings = re.findall(rb"[ -~]{5,}", data[:500_000])
    if strings:
        lines.append("\nPrintable strings (excerpt):")
        for s in strings[:80]:
            lines.append("  " + s.decode("ascii", "replace")[:200])
    return "\n".join(lines), "binary"


def analyze_bytes(data, filename="file"):
    """Analyze raw bytes of any file format. Returns (text, kind)."""
    low = (filename or "").lower()
    if low.endswith(".pdf") or data.startswith(b"%PDF"):
        return _analyze_pdf(data)
    if low.endswith(".docx"):
        docling_md = _docling_markdown(data, ".docx")
        return (docling_md, "docx") if docling_md else _analyze_docx(data)
    if low.endswith(".xlsx"):
        docling_md = _docling_markdown(data, ".xlsx")
        return (docling_md, "xlsx") if docling_md else _analyze_xlsx(data)
    if low.endswith(".pptx"):
        docling_md = _docling_markdown(data, ".pptx")
        return (docling_md, "pptx") if docling_md else _analyze_pptx(data)
    if low.endswith((".odt", ".ods", ".odp")):
        return _analyze_odf(data)
    if low.endswith((".csv", ".tsv")):
        return _analyze_csv(data, filename)
    if low.endswith((".html", ".htm")):
        return _analyze_html(data, filename)
    if low.endswith((".zip", ".whl", ".jar", ".apk")) or data.startswith(b"PK\x03\x04"):
        return _analyze_zip_archive(data, filename)
    if low.endswith((".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz")):
        return _analyze_tar_archive(data, filename)
    if low.endswith((".db", ".sqlite", ".sqlite3")) or data.startswith(b"SQLite format 3\x00"):
        return _analyze_sqlite(data, filename)
    if b"\0" not in data[:4000]:
        return data.decode("utf-8", "replace"), "text"
    return _analyze_binary(data, filename)


def analyze_file(path):
    """Read a file from disk (up to 16 MB) and analyze it. Returns (text, kind)."""
    with open(path, "rb") as f:
        data = f.read(16_000_000)
    return analyze_bytes(data, os.path.basename(path))
