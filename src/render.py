"""Programmatic image rendering (no LLM): Markdown and terminal screens -> PNG via headless Chrome + ImageMagick."""
import html, os, re, subprocess, tempfile, threading

from paths import CHROME, MAGICK, STATE

PROFILE = str(STATE / '.chrome-render')
_lock = threading.Lock()          # one Chrome at a time (shared profile dir)

BG = '#0f1115'
CARD = '#171a21'


def available():
    return bool(CHROME and MAGICK and os.path.exists(CHROME) and os.path.exists(MAGICK))


def html_to_png(doc, width=760, height_hint=2000, bg=CARD):
    """Render a full HTML document; returns PNG path (caller deletes) or None."""
    if not available():
        return None
    height = max(400, min(int(height_hint), 14000))
    with _lock:
        d = tempfile.mkdtemp(prefix='tgr-')
        src, png = os.path.join(d, 'p.html'), os.path.join(d, 'p.png')
        with open(src, 'w', encoding='utf-8') as f:
            f.write(doc)
        try:
            subprocess.run([CHROME, '--headless=new', '--disable-gpu', '--hide-scrollbars', '--no-first-run',
                            '--no-default-browser-check', f'--user-data-dir={PROFILE}', '--force-device-scale-factor=2',
                            f'--window-size={width},{height}', f'--screenshot={png}',
                            'file://' + src], capture_output=True, timeout=45)
            if not os.path.exists(png):
                return None
            # crop the empty page area below the content, keep an even margin
            subprocess.run([MAGICK, png, '-trim', '+repage', '-bordercolor', bg, '-border', '28', png],
                           capture_output=True, timeout=30)
            return png
        except Exception:
            return None
        finally:
            try:
                os.unlink(src)
            except OSError:
                pass


# ---------------- Markdown -> HTML page ----------------
CSS = f"""
*{{box-sizing:border-box}} html,body{{margin:0;background:{CARD}}}
body{{font:15px/1.55 -apple-system,BlinkMacSystemFont,"SF Pro Text","Helvetica Neue",sans-serif;color:#e6e8ee;
padding:6px 4px;-webkit-font-smoothing:antialiased}}
.wrap{{max-width:100%}}
h1,h2,h3,h4{{line-height:1.25;margin:18px 0 8px;color:#fff;letter-spacing:-.01em}}
h1{{font-size:23px}} h2{{font-size:19px;padding-bottom:5px;border-bottom:1px solid #2a2f3a}} h3{{font-size:16px}}
h4{{font-size:14px;color:#c9cdd6}}
p{{margin:8px 0}} a{{color:#7cb7ff;text-decoration:none}} strong{{color:#fff}}
code{{font:13px/1.45 "SF Mono",Menlo,monospace;background:#232834;border:1px solid #2c3240;border-radius:5px;padding:1px 5px;color:#ffd391}}
pre{{background:#0d0f14;border:1px solid #262b36;border-radius:10px;padding:12px 14px;overflow:hidden;white-space:pre-wrap;
word-break:break-word;margin:10px 0}}
pre code{{background:none;border:0;padding:0;color:#d7dae0;font-size:12.5px}}
.lang{{float:right;font:11px "SF Mono",Menlo,monospace;color:#6b7383;margin:-4px -6px 0 8px}}
ul,ol{{margin:6px 0;padding-left:22px}} li{{margin:3px 0}}
blockquote{{margin:10px 0;padding:6px 12px;border-left:3px solid #4b8bff;background:#1c2130;border-radius:0 8px 8px 0;color:#c9cfdc}}
table{{border-collapse:separate;border-spacing:0;width:100%;margin:12px 0;font-size:13.5px;border:1px solid #2a2f3a;
border-radius:10px;overflow:hidden}}
th{{background:#222838;color:#fff;font-weight:600;text-align:left}}
th,td{{padding:7px 10px;border-bottom:1px solid #262b36;vertical-align:top}}
tr:nth-child(even) td{{background:#1a1e27}} tr:last-child td{{border-bottom:0}}
hr{{border:0;border-top:1px solid #2a2f3a;margin:16px 0}}
.kw{{color:#c792ea}} .str{{color:#c3e88d}} .num{{color:#f78c6c}} .com{{color:#6b7383;font-style:italic}}
.foot{{margin-top:14px;padding-top:8px;border-top:1px solid #2a2f3a;font:11.5px "SF Mono",Menlo,monospace;color:#7d8596}}
"""

KW = r'\b(def|class|return|if|elif|else|for|while|import|from|as|with|try|except|finally|raise|in|not|and|or|is|None|True|False|' \
     r'function|const|let|var|new|this|async|await|func|struct|enum|case|switch|break|continue|guard|self|public|private|' \
     r'static|final|override|extension|protocol|import|let|nil|true|false|null|export|default|interface|type|fn|mut|pub|impl)\b'


def highlight(code):
    """Tiny regex highlighter: strings, comments, numbers, keywords (already-escaped text)."""
    tokens = []

    def keep(cls):
        def f(m):
            tokens.append(f'<span class="{cls}">{m.group(0)}</span>')
            return '\ue000' + chr(0xF0000 + len(tokens) - 1) + '\ue001'   # private-use: no later pattern matches
        return f
    s = re.sub(r'(#|//)[^\n]*', keep('com'), code)
    s = re.sub(r'&quot;.*?&quot;|"[^"\n]*"|\'[^\'\n]*\'', keep('str'), s)
    s = re.sub(r'(?<![\w&#])\d+(\.\d+)?\b', keep('num'), s)
    s = re.sub(KW, keep('kw'), s)
    return re.sub('\ue000(.)\ue001', lambda m: tokens[ord(m.group(1)) - 0xF0000], s)


def _inline(s):
    codes = []

    def keep(m):
        codes.append(m.group(1)); return f'\x00{len(codes) - 1}\x00'
    s = re.sub(r'`([^`\n]+)`', keep, s)
    s = html.escape(s, quote=False)
    s = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', s)
    s = re.sub(r'(?<![\w*])\*(?![\s*])(.+?)(?<![\s*])\*(?![\w*])', r'<em>\1</em>', s)
    s = re.sub(r'~~(.+?)~~', r'<del>\1</del>', s)
    s = re.sub(r'\[([^\]\n]+)\]\((https?://[^)\s]+)\)', r'<a href="\2">\1</a>', s)
    s = re.sub(r'\x00(\d+)\x00', lambda m: '<code>' + html.escape(codes[int(m.group(1))], quote=False) + '</code>', s)
    return s


def _cells(row):
    return [c.strip() for c in row.strip().strip('|').split('|')]


def md_to_page(md):
    lines = md.replace('\r\n', '\n').split('\n')
    out, i = [], 0
    para, lst = [], None

    def flush_para():
        nonlocal para
        if para:
            out.append('<p>' + '<br>'.join(_inline(x) for x in para) + '</p>'); para = []

    def flush_list():
        nonlocal lst
        if lst:
            tag, items = lst
            out.append(f'<{tag}>' + ''.join(f'<li>{_inline(x)}</li>' for x in items) + f'</{tag}>'); lst = None
    while i < len(lines):
        ln = lines[i]
        st = ln.strip()
        if st.startswith('```'):
            flush_para(); flush_list()
            lang = st[3:].strip()
            j = i + 1
            buf = []
            while j < len(lines) and not lines[j].strip().startswith('```'):
                buf.append(lines[j]); j += 1
            code = highlight(html.escape('\n'.join(buf), quote=False))
            out.append('<pre>' + (f'<span class="lang">{html.escape(lang)}</span>' if lang else '') + f'<code>{code}</code></pre>')
            i = j + 1; continue
        if st.startswith('|') and i + 1 < len(lines) and re.fullmatch(r'\s*\|?[\s:|-]+\|?\s*', lines[i + 1]) and '-' in lines[i + 1]:
            flush_para(); flush_list()
            head = _cells(ln)
            j = i + 2
            rows = []
            while j < len(lines) and lines[j].strip().startswith('|'):
                rows.append(_cells(lines[j])); j += 1
            out.append('<table><tr>' + ''.join(f'<th>{_inline(c)}</th>' for c in head) + '</tr>' +
                       ''.join('<tr>' + ''.join(f'<td>{_inline(c)}</td>' for c in r) + '</tr>' for r in rows) + '</table>')
            i = j; continue
        m = re.match(r'^(#{1,4})\s+(.*)', st)
        if m:
            flush_para(); flush_list()
            n = len(m.group(1))
            out.append(f'<h{n}>{_inline(m.group(2))}</h{n}>')
        elif re.fullmatch(r'(-{3,}|\*{3,}|_{3,})', st):
            flush_para(); flush_list(); out.append('<hr>')
        elif st.startswith('>'):
            flush_para(); flush_list()
            out.append(f'<blockquote>{_inline(st.lstrip("> "))}</blockquote>')
        elif re.match(r'^\s*([-*+]|\d+[.)])\s+', ln):
            flush_para()
            tag = 'ol' if re.match(r'^\s*\d+[.)]', ln) else 'ul'
            item = re.sub(r'^\s*([-*+]|\d+[.)])\s+', '', ln)
            if not lst or lst[0] != tag:
                flush_list(); lst = (tag, [])
            lst[1].append(item)
        elif not st:
            flush_para(); flush_list()
        else:
            flush_list(); para.append(st)
        i += 1
    flush_para(); flush_list()
    return '\n'.join(out).replace('</blockquote>\n<blockquote>', '<br>')


def render_markdown(md, footer=None, width=760):
    body = md_to_page(md)
    foot = f'<div class="foot">{html.escape(footer)}</div>' if footer else ''
    doc = f'<!doctype html><meta charset="utf-8"><style>{CSS}</style><div class="wrap">{body}{foot}</div>'
    est = 160 + md.count('\n') * 30 + len(md) // 3
    return html_to_png(doc, width=width, height_hint=est)


# ---------------- terminal (ANSI) -> HTML page ----------------
PAL16 = ['#1d1f21', '#cc6666', '#b5bd68', '#f0c674', '#81a2be', '#b294bb', '#8abeb7', '#c5c8c6',
         '#666666', '#d54e53', '#b9ca4a', '#e7c547', '#7aa6da', '#c397d8', '#70c0b1', '#eaeaea']


def _c256(n):
    if n < 16:
        return PAL16[n]
    if n < 232:
        n -= 16
        r, g, b = n // 36, (n // 6) % 6, n % 6
        f = lambda v: 0 if v == 0 else 55 + v * 40  # noqa: E731
        return '#%02x%02x%02x' % (f(r), f(g), f(b))
    v = 8 + (n - 232) * 10
    return '#%02x%02x%02x' % (v, v, v)


def ansi_to_html(text):
    out = []
    st = {'fg': None, 'bg': None, 'b': False, 'dim': False, 'i': False, 'u': False, 'inv': False}
    open_span = False
    pos = 0
    for m in re.finditer(r'\x1b\[([0-9;:]*)m|\x1b\[[0-9;?]*[A-Za-ln-z]|\x1b\][^\x07\x1b]*(\x07|\x1b\\)', text):
        seg = text[pos:m.start()]
        if seg:
            out.append(html.escape(seg, quote=False))
        pos = m.end()
        if m.group(1) is None and not m.group(0).endswith('m'):
            continue
        codes = [int(x) if x.isdigit() else 0 for x in re.split(r'[;:]', m.group(1) or '0')]
        k = 0
        while k < len(codes):
            c = codes[k]
            if c == 0:
                st = {'fg': None, 'bg': None, 'b': False, 'dim': False, 'i': False, 'u': False, 'inv': False}
            elif c == 1: st['b'] = True
            elif c == 2: st['dim'] = True
            elif c == 3: st['i'] = True
            elif c == 4: st['u'] = True
            elif c == 7: st['inv'] = True
            elif c == 22: st['b'] = st['dim'] = False
            elif c == 23: st['i'] = False
            elif c == 24: st['u'] = False
            elif c == 27: st['inv'] = False
            elif 30 <= c <= 37: st['fg'] = PAL16[c - 30]
            elif 90 <= c <= 97: st['fg'] = PAL16[c - 90 + 8]
            elif 40 <= c <= 47: st['bg'] = PAL16[c - 40]
            elif 100 <= c <= 107: st['bg'] = PAL16[c - 100 + 8]
            elif c == 39: st['fg'] = None
            elif c == 49: st['bg'] = None
            elif c in (38, 48) and k + 1 < len(codes):
                key = 'fg' if c == 38 else 'bg'
                if codes[k + 1] == 5 and k + 2 < len(codes):
                    st[key] = _c256(codes[k + 2]); k += 2
                elif codes[k + 1] == 2 and k + 4 < len(codes):
                    st[key] = '#%02x%02x%02x' % tuple(max(0, min(255, v)) for v in codes[k + 2:k + 5]); k += 4
            k += 1
        if open_span:
            out.append('</span>'); open_span = False
        fg, bg = st['fg'], st['bg']
        if st['inv']:
            fg, bg = (bg or BG), (fg or '#d7dae0')
        css = []
        if fg: css.append(f'color:{fg}')
        if bg: css.append(f'background:{bg}')
        if st['b']: css.append('font-weight:700')
        if st['dim']: css.append('opacity:.6')
        if st['i']: css.append('font-style:italic')
        if st['u']: css.append('text-decoration:underline')
        if css:
            out.append(f'<span style="{";".join(css)}">'); open_span = True
    out.append(html.escape(text[pos:], quote=False))
    if open_span:
        out.append('</span>')
    return ''.join(out)


def render_terminal(ansi, title='', cols=80):
    lines = ansi.rstrip('\n').split('\n')
    while lines and not re.sub(r'\x1b\[[0-9;:]*m', '', lines[-1]).strip():
        lines.pop()
    body = ansi_to_html('\n'.join(lines))
    width = int(min(max(cols, 50), 160) * 7.85) + 60
    doc = f"""<!doctype html><meta charset="utf-8"><style>
html,body{{margin:0;background:{BG}}}
.win{{background:{BG};border:1px solid #2a2f3a;border-radius:12px;overflow:hidden;margin:2px}}
.bar{{height:30px;background:#1b1e26;display:flex;align-items:center;padding:0 12px;gap:7px;border-bottom:1px solid #262b36}}
.d{{width:11px;height:11px;border-radius:50%}} .t{{flex:1;text-align:center;color:#8a92a3;font:12px -apple-system,sans-serif;margin-right:44px}}
pre{{margin:0;padding:12px 14px;color:#d7dae0;font:13px/1.32 "SF Mono",Menlo,monospace;white-space:pre}}
</style><div class="win"><div class="bar"><span class="d" style="background:#ff5f57"></span><span class="d" style="background:#febc2e"></span>
<span class="d" style="background:#28c840"></span><span class="t">{html.escape(title)}</span></div><pre>{body}</pre></div>"""
    return html_to_png(doc, width=width, height_hint=80 + len(lines) * 19, bg=BG)
