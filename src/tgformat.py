"""tgformat.py: turn the assistant's Markdown replies into Telegram Bot API messages
(parse_mode "HTML"), so a reply sent to a phone keeps its bold, code and links.
Python 3.10+ standard library only.
"""

import html
import re

LIMIT = 4096

_TAG_RE = re.compile(r'<(/?[a-zA-Z0-9_-]+)(?:\s+[^>]*)?>|&[a-zA-Z0-9#]+;', re.DOTALL)
_TRACKED = {'pre', 'code', 'b', 'i', 's', 'u', 'a', 'blockquote'}


def _format_inline(s: str) -> str:
    s = html.escape(s, quote=False)
    s = re.sub(r'(?<!\w)\*\*(?=\S)([^\n]+?)(?<=\S)\*\*(?!\w)', r'<b>\1</b>', s)
    s = re.sub(r'(?<!\w)__(?=\S)([^\n]+?)(?<=\S)__(?!\w)', r'<b>\1</b>', s)
    s = re.sub(r'(?<!~)~~(?=\S)([^\n]+?)(?<=\S)~~(?!~)', r'<s>\1</s>', s)
    s = re.sub(r'(?<![\w*])\*(?=\S)([^\n]+?)(?<=\S)\*(?![\w*])', r'<i>\1</i>', s)
    s = re.sub(r'(?<![\w_])_(?=\S)([^\n]+?)(?<=\S)_(?![\w_])', r'<i>\1</i>', s)
    return s


def to_html(md: str) -> str:
    """Markdown -> the small HTML subset Telegram accepts: <b> <i> <s> <u> <code> <pre> <a href> <blockquote>.
    Everything else is escaped (& < > with html.escape(quote=False); attribute values with quote=True)."""
    if not md:
        return ""

    text = md.replace('\r\n', '\n').replace('\r', '\n')
    text = re.sub(r'\n{3,}', '\n\n', text)
    placeholders: list[str] = []

    def put(s: str) -> str:
        placeholders.append(s)
        return f"\x00P{len(placeholders) - 1}\x00"

    def sub_fence(m: re.Match) -> str:
        lang = m.group(1).strip()
        code = m.group(2).rstrip('\r\n')
        esc_code = html.escape(code, quote=False)
        if lang:
            esc_lang = html.escape(lang, quote=True)
            return put(f'<pre><code class="language-{esc_lang}">{esc_code}</code></pre>')
        return put(f'<pre><code>{esc_code}</code></pre>')

    text = re.sub(r'(?ms)^[ \t]*```([^\r\n]*)\n?(.*?)(?:^[ \t]*```[ \t]*$|\Z)', sub_fence, text)

    def sub_table(m: re.Match) -> str:
        rows = []
        for line in m.group(0).split('\n'):
            s = line.strip()
            if re.match(r'^[|\s:\-]+$', s) and '-' in s:
                continue
            rows.append(html.escape(s, quote=False))
        return put(f"<pre>{chr(10).join(rows)}</pre>")

    text = re.sub(r'(?m)(^[ \t]*\|.*(?:\n[ \t]*\|.*)*)', sub_table, text)
    text = re.sub(r'`([^`\r\n]+)`', lambda m: put(f"<code>{html.escape(m.group(1), quote=False)}</code>"), text)
    text = re.sub(
        r'\[([^\]]+)\]\((https?://[^\s)]+)\)',
        lambda m: put(f'<a href="{html.escape(m.group(2), quote=True)}">{_format_inline(m.group(1))}</a>'),
        text,
    )

    def format_line(line: str) -> str:
        if re.match(r'^[ \t]*(?:---|\*\*\*|___)[ \t]*$', line):
            return '──────────'
        m = re.match(r'^[ \t]*#{1,6}[ \t]+(.*)$', line)
        if m:
            return f"<b>{_format_inline(m.group(1).strip())}</b>"
        line = re.sub(r'^(\s*)[-*+]\s+\[ \]\s+', r'\1☐ ', line)
        line = re.sub(r'^(\s*)[-*+]\s+\[[xX]\]\s+', r'\1☑ ', line)
        line = re.sub(r'^(\s*)[-*+]\s+', r'\1• ', line)
        return _format_inline(line)

    lines = text.split('\n')
    out: list[str] = []
    i, n = 0, len(lines)
    while i < n:
        if re.match(r'^[ \t]*>', lines[i]):
            quote_lines = []
            while i < n and re.match(r'^[ \t]*>', lines[i]):
                quote_lines.append(re.sub(r'^[ \t]*>[ \t]?', '', lines[i]))
                i += 1
            inner = '\n'.join(format_line(ql) for ql in quote_lines)
            out.append(f"<blockquote>{inner}</blockquote>")
        else:
            out.append(format_line(lines[i]))
            i += 1

    res = '\n'.join(out)
    while '\x00P' in res:
        res = re.sub(r'\x00P(\d+)\x00', lambda m: placeholders[int(m.group(1))], res)
    return re.sub(r'\n{3,}', '\n\n', res)


def split(html_text: str, limit: int = LIMIT) -> list[str]:
    """Split HTML from to_html into messages of at most `limit` characters. Prefer to break at a blank line, then
    at a newline, then at a space; never inside a tag or an HTML entity. When a break falls inside <pre>/<code>/<b>/
    <i>/<s>/<u>/<a>/<blockquote>, close the open tags at the end of the chunk and reopen them (same attributes) at
    the start of the next. Returns a list of non-empty strings."""
    if not html_text:
        return []

    chunks: list[str] = []
    rem = html_text
    open_stack: list[tuple[str, str]] = []

    while rem:
        prefix = "".join(t[1] for t in open_stack)
        forbidden = set()
        tag_events = {}
        for m in _TAG_RE.finditer(rem):
            for p in range(m.start() + 1, m.end()):
                forbidden.add(p)
            t_name = m.group(1)
            if t_name:
                if t_name.startswith('/'):
                    tag_events[m.end()] = (False, t_name[1:].lower(), m.group(0))
                else:
                    tag_events[m.end()] = (True, t_name.lower(), m.group(0))

        stack = list(open_stack)
        best_blank = None
        best_newline = None
        best_space = None
        best_hard = None

        for pos in range(1, len(rem) + 1):
            if pos in tag_events:
                is_open, tag_name, full_tag = tag_events[pos]
                if tag_name in _TRACKED:
                    if is_open:
                        stack.append((tag_name, full_tag))
                    else:
                        for j in range(len(stack) - 1, -1, -1):
                            if stack[j][0] == tag_name:
                                stack.pop(j)
                                break

            if pos in forbidden:
                continue

            suffix_len = sum(len(t[0]) + 3 for t in stack)
            total_len = len(prefix) + pos + suffix_len
            if total_len > limit:
                break

            if pos == len(rem):
                best_hard = (pos, 0, list(stack))
                break

            best_hard = (pos, 0, list(stack))
            if pos < len(rem):
                if rem[pos : pos + 2] == '\n\n':
                    best_blank = (pos, 2, list(stack))
                elif rem[pos] == '\n':
                    best_newline = (pos, 1, list(stack))
                elif rem[pos] == ' ':
                    best_space = (pos, 1, list(stack))

        if best_hard and best_hard[0] == len(rem):
            cut_choice = best_hard
        else:
            cut_choice = best_blank or best_newline or best_space or best_hard

        if not cut_choice:
            cut_choice = (1, 0, list(open_stack))

        pos, skip, stack_at_cut = cut_choice
        body = rem[:pos]
        suffix = "".join(f"</{t}>" for t, _ in reversed(stack_at_cut))
        chunk = f"{prefix}{body}{suffix}"
        if chunk:
            chunks.append(chunk)

        rem = rem[pos + skip :]
        open_stack = stack_at_cut

    return chunks


def plain(md: str) -> str:
    """A fallback with no markup at all (for when Telegram rejects the HTML): code fences and inline markers
    removed, links as 'text (url)', bullets as '•'."""
    if not md:
        return ""

    text = md.replace('\r\n', '\n').replace('\r', '\n')
    text = re.sub(r'\n{3,}', '\n\n', text)
    text = re.sub(r'(?ms)^[ \t]*```[^\r\n]*\r?\n?(.*?)(?:^[ \t]*```[ \t]*$|\Z)', r'\1', text)

    def _clean_table(m: re.Match) -> str:
        rows = []
        for line in m.group(0).split('\n'):
            s = line.strip()
            if re.match(r'^[|\s:\-]+$', s) and '-' in s:
                continue
            rows.append(s)
        return '\n'.join(rows)

    text = re.sub(r'(?m)(^[ \t]*\|.*(?:\n[ \t]*\|.*)*)', _clean_table, text)
    text = re.sub(r'`([^`\r\n]+)`', r'\1', text)
    text = re.sub(r'\[([^\]]+)\]\((https?://[^\s)]+)\)', r'\1 (\2)', text)
    text = re.sub(r'^[ \t]*#{1,6}[ \t]+', '', text, flags=re.MULTILINE)
    text = re.sub(r'^[ \t]*>[ \t]?', '', text, flags=re.MULTILINE)
    text = re.sub(r'^[ \t]*(?:---|\*\*\*|___)[ \t]*$', '──────────', text, flags=re.MULTILINE)
    text = re.sub(r'^(\s*)[-*+]\s+\[ \]\s+', r'\1☐ ', text, flags=re.MULTILINE)
    text = re.sub(r'^(\s*)[-*+]\s+\[[xX]\]\s+', r'\1☑ ', text, flags=re.MULTILINE)
    text = re.sub(r'^(\s*)[-*+]\s+', r'\1• ', text, flags=re.MULTILINE)
    text = re.sub(r'(?<!\w)\*\*(?=\S)([^\n]+?)(?<=\S)\*\*(?!\w)', r'\1', text)
    text = re.sub(r'(?<!\w)__(?=\S)([^\n]+?)(?<=\S)__(?!\w)', r'\1', text)
    text = re.sub(r'(?<!~)~~(?=\S)([^\n]+?)(?<=\S)~~(?!~)', r'\1', text)
    text = re.sub(r'(?<![\w*])\*(?=\S)([^\n]+?)(?<=\S)\*(?![\w*])', r'\1', text)
    text = re.sub(r'(?<![\w_])_(?=\S)([^\n]+?)(?<=\S)_(?![\w_])', r'\1', text)
    return re.sub(r'\n{3,}', '\n\n', text)          # sent as plain text: < and > stay as they are
