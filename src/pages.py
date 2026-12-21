"""Professional phone-sized rendering for big content (no LLM).

Long Markdown replies and code changes become:
  * a swipeable album of phone pages (430 CSS px wide @3x = 1290 px, ~800 CSS px tall: Telegram keeps these sharp)
  * a PDF of the same content (continuous, selectable text)
Layout is done by Chrome with CSS multi-column "pages", so blocks are not cut mid-line.
"""
import html, os, re, subprocess, tempfile, time

import render                                     # CHROME, MAGICK, PROFILE, _lock

PAGE_W, PAGE_H, SCALE = 430, 800, 3
MAX_PAGES = 10                                   # Telegram album limit

ACCENTS = ['#e8834a', '#4c8dff', '#3fb950', '#b37feb', '#e3b341', '#f06c6c', '#2ec5c5', '#c08b5c']
DOTS = ['🟠', '🔵', '🟢', '🟣', '🟡', '🔴', '⚪', '🟤']


def accent(n):
    return ACCENTS[(max(1, int(n or 1)) - 1) % len(ACCENTS)]


def dot(n):
    return DOTS[(max(1, int(n or 1)) - 1) % len(DOTS)]


E = lambda s: html.escape(s or '', quote=False)  # noqa: E731

# ---------------- theme ----------------
CSS = """
*{box-sizing:border-box;margin:0;padding:0}
html{background:#0d1117;-webkit-print-color-adjust:exact;print-color-adjust:exact}
body{font:15px/1.5 -apple-system,BlinkMacSystemFont,"SF Pro Text","Helvetica Neue",sans-serif;color:#e6edf3;
 -webkit-font-smoothing:antialiased;background:#0d1117}
#flow{height:@H@px;columns:@W@px;column-gap:0;column-fill:auto;width:@TW@px}
.pad{padding:0 18px}
.mast{padding:16px 18px 12px;border-bottom:1px solid #21262d;margin-bottom:12px;position:relative}
.mast:before{content:"";position:absolute;left:0;top:0;bottom:0;width:4px;background:var(--acc)}
.kick{font:600 10.5px/1 "SF Mono",Menlo,monospace;letter-spacing:.12em;text-transform:uppercase;color:var(--acc)}
.title{font-size:19px;font-weight:700;line-height:1.25;margin-top:7px;color:#fff;letter-spacing:-.01em}
.meta{margin-top:7px;font:11.5px "SF Mono",Menlo,monospace;color:#8b949e}
.meta b{color:#c9d1d9;font-weight:500}
h1,h2,h3,h4{color:#fff;line-height:1.3;break-after:avoid;margin:16px 18px 6px;letter-spacing:-.01em}
h1{font-size:18px} h2{font-size:16.5px;padding-bottom:5px;border-bottom:1px solid #21262d} h3{font-size:15px}
h4{font-size:14px;color:#c9d1d9}
h2 .num{color:var(--acc);font:600 12px "SF Mono",Menlo,monospace;margin-right:6px}
p{margin:7px 18px} ul,ol{margin:6px 18px 6px 36px} li{margin:3px 0}
a{color:#58a6ff;text-decoration:none} strong{color:#fff}
code{font:12.5px "SF Mono",Menlo,monospace;background:#161b22;border:1px solid #30363d;border-radius:5px;padding:1px 4px;
 color:#e3b341;word-break:break-word}
blockquote{margin:9px 18px;padding:6px 12px;border-left:3px solid var(--acc);background:#161b22;border-radius:0 6px 6px 0;
 color:#c9d1d9}
hr{border:0;border-top:1px solid #21262d;margin:14px 18px}
.code{margin:9px 12px;border:1px solid #30363d;border-radius:8px;background:#0b0f14}
.code .bar{display:flex;justify-content:space-between;font:10.5px "SF Mono",Menlo,monospace;color:#8b949e;
 padding:5px 10px;background:#161b22;border-bottom:1px solid #21262d;letter-spacing:.04em;border-radius:8px 8px 0 0;break-after:avoid}
.ln{font:11.6px/1.5 "SF Mono",Menlo,monospace;white-space:pre-wrap;overflow-wrap:anywhere;padding:0 10px 0 calc(10px + 2ch);
 text-indent:-2ch;color:#c9d1d9;min-height:1.5em}
.code .ln:first-of-type{padding-top:6px}.code .ln:last-child{padding-bottom:6px}
.add{background:rgba(46,160,67,.16)} .add .s{color:#3fb950}
.del{background:rgba(248,81,73,.16)} .del .s{color:#f85149}
.hh{color:#79c0ff;background:rgba(56,139,253,.10)}
.s{display:inline-block;width:2ch;text-indent:0;user-select:none}
.kw{color:#ff7b72}.str{color:#a5d6ff}.num{color:#79c0ff}.com{color:#8b949e;font-style:italic}.fn{color:#d2a8ff}
table{border-collapse:collapse;margin:9px 12px;width:calc(100% - 24px);font-size:12.5px;break-inside:avoid}
th{background:#161b22;color:#fff;text-align:left;font-weight:600}
th,td{padding:5px 7px;border:1px solid #30363d;vertical-align:top;word-break:break-word}
.foot{margin:14px 18px 0;padding-top:8px;border-top:1px solid #21262d;font:10.5px "SF Mono",Menlo,monospace;color:#6e7681}
/* diff view */
.file{margin:10px 12px;border:1px solid #30363d;border-radius:8px;background:#0b0f14}
.fh{display:flex;align-items:center;gap:8px;padding:8px 10px;background:#161b22;border-bottom:1px solid #21262d;
 break-after:avoid;border-radius:8px 8px 0 0}
.st{font:700 10px "SF Mono",Menlo,monospace;padding:2px 5px;border-radius:4px;color:#0d1117}
.st.M{background:#e3b341}.st.A{background:#3fb950}.st.D{background:#f85149}.st.R{background:#b37feb}
.fp{font:12px "SF Mono",Menlo,monospace;color:#e6edf3;flex:1;word-break:break-all}
.fc{font:11px "SF Mono",Menlo,monospace;white-space:nowrap}.fc .a{color:#3fb950}.fc .d{color:#f85149}
.dl{display:grid;grid-template-columns:3.2ch 3.2ch 1fr;font:11.2px/1.5 "SF Mono",Menlo,monospace}
.dl .o,.dl .n{color:#484f58;text-align:right;padding-right:4px;user-select:none}
.dl .t{white-space:pre-wrap;overflow-wrap:anywhere;padding:0 8px 0 calc(4px + 1.5ch);text-indent:-1.5ch;color:#c9d1d9}
.dl.add{background:rgba(46,160,67,.15)}.dl.add .t{color:#e6edf3}.dl.add .n{color:#3fb950}
.dl.del{background:rgba(248,81,73,.15)}.dl.del .t{color:#e6edf3}.dl.del .o{color:#f85149}
.dl.hk{background:rgba(56,139,253,.10)}.dl.hk .t{color:#79c0ff}
.sum{margin:4px 12px 10px;border:1px solid #30363d;border-radius:8px}
.sum div{break-inside:avoid}
.sum div{display:flex;gap:8px;padding:5px 10px;font:11.5px "SF Mono",Menlo,monospace;border-bottom:1px solid #21262d}
.sum div:last-child{border:0;background:#161b22;color:#fff}
.sum .p{flex:1;word-break:break-all;color:#c9d1d9}
@media print{#flow{columns:auto;height:auto;width:auto}html,body{background:#0d1117}}
@page{size:@W@px @H@px;margin:0}
"""


def page_css():
    return CSS.replace('@TW@', str(PAGE_W * 40)).replace('@W@', str(PAGE_W)).replace('@H@', str(PAGE_H))


def masthead(kicker, title, meta, acc):
    m = ' · '.join(f'<b>{E(a)}</b>' if i == 0 else E(a) for i, a in enumerate(meta if meta else []))
    return (f'<div class="mast"><div class="kick">{E(kicker)}</div>'
            + (f'<div class="title">{_inline(title)}</div>' if title else '')
            + (f'<div class="meta">{m}</div>' if m else '') + '</div>')


def doc(body, acc):
    return (f'<!doctype html><meta charset="utf-8"><style>:root{{--acc:{acc}}}{page_css()}</style>'
            f'<div id="flow">{body}</div>')


# ---------------- syntax ----------------
KW = (r'\b(def|class|return|if|elif|else|for|foreach|while|import|from|as|with|try|except|catch|finally|raise|throw|in|'
      r'not|and|or|is|None|True|False|function|const|let|var|new|this|async|await|func|struct|enum|case|switch|break|'
      r'continue|guard|self|public|private|protected|static|final|override|extension|protocol|nil|true|false|null|'
      r'export|default|interface|type|fn|mut|pub|impl|use|namespace|echo|array|string|int|bool|void|readonly|match)\b')
HASH_COMMENT = {'python', 'py', 'bash', 'sh', 'zsh', 'yaml', 'yml', 'toml', 'ruby', 'rb', 'perl', 'r', 'dockerfile',
                'make', 'makefile', 'ini', 'conf'}


def highlight_line(text, lang=''):
    """One line of code -> highlighted HTML (escaped). Comments only where they really start."""
    toks = []

    def keep(cls):
        def f(m):
            toks.append(f'<span class="{cls}">{E(m.group(0))}</span>')
            return '\ue000' + chr(0xF0000 + len(toks) - 1) + '\ue001'
        return f
    st = text.strip()
    if st.startswith(('/*', '*', '*/', '///')) or (lang.lower() in HASH_COMMENT and st.startswith('#')):
        return f'<span class="com">{E(text)}</span>'
    s = text
    s = re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|`[^`]*`', keep('str'), s)
    s = re.sub(r'(?:(?<=\s)|^)//.*$|/\*.*?\*/', keep('com'), s)
    if lang.lower() in HASH_COMMENT or not lang:
        s = re.sub(r'(?:(?<=\s)|^)#(?![\w{]).*$' if not lang else r'(?:(?<=\s)|^)#.*$', keep('com'), s)
    s = re.sub(KW, keep('kw'), s)
    s = re.sub(r'\b\d+(?:\.\d+)?\b', keep('num'), s)
    s = re.sub(r'\b([A-Za-z_]\w*)(?=\()', keep('fn'), s)
    s = E(s)
    return re.sub('\ue000(.)\ue001', lambda m: toks[ord(m.group(1)) - 0xF0000], s)


def looks_like_diff(lines):
    marked = [l for l in lines if l[:1] and l[:1] in '+-' or l.startswith('@@')]
    return len(lines) >= 2 and len(marked) >= max(2, len(lines) // 4) and \
        all(l[:1] in '+- @\\' or not l for l in lines)


def _ind(t):
    t = t.replace('\t', '    ')
    return min(len(t) - len(t.lstrip(' ')), 24)


def _hang(n):
    return f' style="padding-left:calc(10px + {n}ch);text-indent:-{n}ch"'


def code_block(code, lang=''):
    lines = code.rstrip('\n').split('\n')
    is_diff = lang.lower() in ('diff', 'patch') or (not lang and looks_like_diff(lines))
    rows = []
    for l in lines:
        if is_diff:
            k = l[:1]
            if l.startswith('@@'):
                rows.append(f'<div class="ln hh">{E(l)}</div>')
            elif k and k in '+-':
                cls = 'add' if k == '+' else 'del'
                rows.append(f'<div class="ln {cls}"{_hang(_ind(l[1:]) + 4)}><span class="s">{k}</span>'
                            f'{highlight_line(l[1:])}</div>')
            else:
                t = l[1:] if k == ' ' else l
                rows.append(f'<div class="ln"{_hang(_ind(t) + 4)}><span class="s"> </span>{highlight_line(t)}</div>')
        else:
            rows.append(f'<div class="ln"{_hang(_ind(l) + 2)}>{highlight_line(l, lang) or "&#8203;"}</div>')
    label = 'diff' if is_diff else (lang or 'code')
    return (f'<div class="code"><div class="bar"><span>{E(label)}</span><span>{len(lines)} lines</span></div>'
            + ''.join(rows) + '</div>')


# ---------------- markdown ----------------
def _inline(s):
    codes = []

    def keep(m):
        codes.append(m.group(1)); return f'\ue002{len(codes) - 1}\ue003'
    s = re.sub(r'`([^`\n]+)`', keep, s or '')
    s = E(s)
    s = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', s)
    s = re.sub(r'(?<![\w*])\*(?![\s*])(.+?)(?<![\s*])\*(?![\w*])', r'<em>\1</em>', s)
    s = re.sub(r'~~(.+?)~~', r'<del>\1</del>', s)
    s = re.sub(r'\[([^\]\n]+)\]\((https?://[^)\s]+)\)', r'<a href="\2">\1</a>', s)
    return re.sub('\ue002(\\d+)\ue003', lambda m: '<code>' + E(codes[int(m.group(1))]) + '</code>', s)


def _cells(row):
    return [c.strip() for c in row.strip().strip('|').split('|')]


def md_body(md, number_sections=True):
    lines = md.replace('\r\n', '\n').split('\n')
    out, i, para, lst, sec = [], 0, [], None, 0

    def flush():
        nonlocal para, lst
        if para:
            out.append('<p>' + '<br>'.join(_inline(x) for x in para) + '</p>'); para = []
        if lst:
            tag, items = lst
            out.append(f'<{tag}>' + ''.join(f'<li>{_inline(x)}</li>' for x in items) + f'</{tag}>'); lst = None
    while i < len(lines):
        ln, st = lines[i], lines[i].strip()
        if st.startswith('```'):
            flush()
            lang, j, buf = st[3:].strip(), i + 1, []
            while j < len(lines) and not lines[j].strip().startswith('```'):
                buf.append(lines[j]); j += 1
            out.append(code_block('\n'.join(buf), lang)); i = j + 1; continue
        if st.startswith('|') and i + 1 < len(lines) and re.fullmatch(r'\s*\|?[\s:|-]+\|?\s*', lines[i + 1]) \
                and '-' in lines[i + 1]:
            flush()
            head, j, rows = _cells(ln), i + 2, []
            while j < len(lines) and lines[j].strip().startswith('|'):
                rows.append(_cells(lines[j])); j += 1
            out.append('<table><tr>' + ''.join(f'<th>{_inline(c)}</th>' for c in head) + '</tr>'
                       + ''.join('<tr>' + ''.join(f'<td>{_inline(c)}</td>' for c in r) + '</tr>' for r in rows)
                       + '</table>')
            i = j; continue
        m = re.match(r'^(#{1,4})\s+(.*)', st)
        if m:
            flush()
            n = len(m.group(1))
            if n == 2 and number_sections:
                sec += 1
                t2 = re.sub(r'^\d+[.)]\s+', '', m.group(2))
                out.append(f'<h2><span class="num">{sec:02d}</span>{_inline(t2)}</h2>')
            else:
                out.append(f'<h{n}>{_inline(m.group(2))}</h{n}>')
        elif re.fullmatch(r'(-{3,}|\*{3,}|_{3,})', st):
            flush(); out.append('<hr>')
        elif st.startswith('>'):
            flush(); out.append(f'<blockquote>{_inline(st.lstrip("> "))}</blockquote>')
        elif re.match(r'^\s*([-*+]|\d+[.)])\s+', ln):
            if para:
                out.append('<p>' + '<br>'.join(_inline(x) for x in para) + '</p>'); para = []
            tag = 'ol' if re.match(r'^\s*\d+[.)]', ln) else 'ul'
            if not lst or lst[0] != tag:
                if lst:
                    flush()
                lst = (tag, [])
            lst[1].append(re.sub(r'^\s*([-*+]|\d+[.)])\s+', '', ln))
        elif not st:
            flush()
        else:
            if lst:
                flush()
            para.append(st)
        i += 1
    flush()
    return '\n'.join(out).replace('</blockquote>\n<blockquote>', '<br>')


def split_title(md):
    """First '# Title' line becomes the masthead title."""
    m = re.match(r'\s*#\s+(.+)\n', md + '\n')
    return (m.group(1).strip(), md[m.end():]) if m else ('', md)


# ---------------- diff view ----------------
PROSE = {'.md', '.markdown', '.txt', '.rst', '.csv', '.tsv', '.log', ''}


def diff_body(files, max_lines=1500):
    ta, td = sum(f['add'] for f in files), sum(f['dele'] for f in files)
    rows = ''.join(f'<div><span class="st {f["status"]}">{f["status"]}</span><span class="p">{E(f["path"])}</span>'
                   f'<span class="fc"><span class="a">+{f["add"]}</span> <span class="d">−{f["dele"]}</span></span></div>'
                   for f in files[:40])
    out = [f'<div class="sum">{rows}<div><span class="p">{len(files)} files</span>'
           f'<span class="fc"><span class="a">+{ta}</span> <span class="d">−{td}</span></span></div></div>']
    budget = max_lines
    for f in files:
        if budget <= 0:
            out.append('<p style="color:#8b949e">… more changes in the PDF / .patch</p>')
            break
        parts = [f'<div class="file"><div class="fh"><span class="st {f["status"]}">{f["status"]}</span>'
                 f'<span class="fp">{E(f["path"])}</span><span class="fc"><span class="a">+{f["add"]}</span> '
                 f'<span class="d">−{f["dele"]}</span></span></div>']
        if f.get('binary'):
            parts.append('<div class="dl"><span></span><span></span><span class="t">binary file</span></div>')
        prose = os.path.splitext(f['path'])[1].lower() in PROSE
        lang = os.path.splitext(f['path'])[1].lstrip('.').lower()
        hl = (lambda x: E(x)) if prose else (lambda x, _l=lang: highlight_line(x, _l))
        for h in f['hunks']:
            parts.append(f'<div class="dl hk"><span class="o">…</span><span class="n">…</span>'
                         f'<span class="t">{E(h["header"])}</span></div>')
            for k, o, n, t in h['lines']:
                budget -= 1
                cls = {'+': 'add', '-': 'del', ' ': ''}[k]
                hang = _ind(t) + 4
                parts.append(f'<div class="dl {cls}"><span class="o">{o or ""}</span><span class="n">{n or ""}</span>'
                             f'<span class="t" style="padding-left:calc(4px + {hang}ch);text-indent:-{hang}ch">'
                             f'{E(k)} {hl(t)}</span></div>')
                if budget <= 0:
                    break
        parts.append('</div>')
        out.append(''.join(parts))
    return ''.join(out)


# ---------------- output ----------------
def _chrome(args, timeout=60):
    subprocess.run([render.CHROME, '--headless=new', '--disable-gpu', '--hide-scrollbars', '--no-first-run',
                    '--no-default-browser-check', f'--user-data-dir={render.PROFILE}', *args],
                   capture_output=True, timeout=timeout)


def _blank(png):
    r = subprocess.run([render.MAGICK, png, '-colorspace', 'Gray', '-format', '%[fx:standard_deviation]', 'info:'],
                       capture_output=True, text=True)
    try:
        return float(r.stdout.strip() or 0) < 0.004
    except ValueError:
        return True


def render_pages(html_doc, out_dir, max_pages=MAX_PAGES):
    """HTML (multi-column flow) -> [page1.png, …] each 1290x2400. Empty trailing columns are dropped."""
    cols = max_pages + 1
    src, wide = os.path.join(out_dir, 'p.html'), os.path.join(out_dir, 'wide.png')
    with open(src, 'w', encoding='utf-8') as fh:
        fh.write(html_doc)
    with render._lock:
        _chrome([f'--force-device-scale-factor={SCALE}', f'--window-size={PAGE_W * cols},{PAGE_H}',
                 f'--screenshot={wide}', 'file://' + src])
    if not os.path.exists(wide):
        return [], False
    pages = []
    for k in range(cols):
        p = os.path.join(out_dir, f'page{k + 1}.png')
        subprocess.run([render.MAGICK, wide, '-crop', f'{PAGE_W * SCALE}x{PAGE_H * SCALE}+{k * PAGE_W * SCALE}+0',
                        '+repage', p], capture_output=True)
        if not os.path.exists(p) or _blank(p):
            break
        pages.append(p)
    overflow = len(pages) > max_pages
    pages = pages[:max_pages]
    if pages and not overflow:
        _trim_bottom(pages[-1])                  # last (or only) page: no big empty area
    return pages, overflow


def _trim_bottom(png, pad=72):
    r = subprocess.run([render.MAGICK, png, '-trim', '-format', '%@', 'info:'], capture_output=True, text=True)
    m = re.match(r'(\d+)x(\d+)\+(\d+)\+(\d+)', r.stdout.strip())
    if m:
        h = min(PAGE_H * SCALE, int(m.group(2)) + int(m.group(4)) + pad)
        subprocess.run([render.MAGICK, png, '-crop', f'{PAGE_W * SCALE}x{h}+0+0', '+repage', png], capture_output=True)


def render_pdf(html_doc, out_dir, name='report.pdf'):
    src, pdf = os.path.join(out_dir, 'print.html'), os.path.join(out_dir, name)
    with open(src, 'w', encoding='utf-8') as fh:
        fh.write(html_doc)
    with render._lock:
        _chrome(['--no-pdf-header-footer', f'--print-to-pdf={pdf}', 'file://' + src])
    return pdf if os.path.exists(pdf) and os.path.getsize(pdf) > 1000 else None


def build_report(md, meta, acc, kicker='Claude · reply', footer='', pdf=True):
    """Markdown -> (album pages, overflow, pdf path, tempdir)."""
    title, rest = split_title(md.strip())
    body = masthead(kicker, title, meta, acc) + md_body(rest) + (f'<div class="foot">{E(footer)}</div>' if footer else '')
    return _build(doc(body, acc), 'reply', pdf)


def report_pdf(md, meta, acc, kicker='Claude · reply', footer=''):
    """PDF only (on demand). -> (pdf path, tempdir)"""
    title, rest = split_title(md.strip())
    body = masthead(kicker, title, meta, acc) + md_body(rest) + (f'<div class="foot">{E(footer)}</div>' if footer else '')
    d = tempfile.mkdtemp(prefix='tgp-')
    name = re.sub(r'[^\w.-]+', '-', (title or 'reply'))[:50].strip('-') or 'reply'
    return render_pdf(doc(body, acc), d, f'{name}.pdf'), d


def build_diff(files, meta, acc, title, footer='', pdf=True):
    body = masthead('Code changes', title, meta, acc) + diff_body(files) + \
        (f'<div class="foot">{E(footer)}</div>' if footer else '')
    return _build(doc(body, acc), 'changes', pdf)


def _build(html_doc, stem, want_pdf=True):
    d = tempfile.mkdtemp(prefix='tgp-')
    pages, overflow = render_pages(html_doc, d)
    pdf = render_pdf(html_doc, d, f'{stem}-{time.strftime("%Y%m%d-%H%M")}.pdf') if want_pdf else None
    return pages, overflow, pdf, d
