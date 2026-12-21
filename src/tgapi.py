"""Telegram Bot API client + Markdown -> Telegram-HTML formatting and safe message splitting."""
import html, json, os, re, unicodedata, secrets, threading, time, urllib.error, urllib.parse, urllib.request

LIMIT = 3500          # source chars per message (HTML escaping can grow it; Telegram's hard cap is 4096)


class TG:
    def __init__(self, token, log):
        self.token, self.log = token, log
        self.api = f'https://api.telegram.org/bot{token}/'
        self._chat_last = {}
        self._lock = threading.Lock()

    def call(self, method, http_timeout=70, files=None, **params):
        data = {k: (json.dumps(v) if isinstance(v, (dict, list)) else str(v)) for k, v in params.items() if v is not None}
        for attempt in range(3):
            if files:
                boundary = 'b' + secrets.token_hex(12)
                body = b''
                for k, v in data.items():
                    body += f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
                for k, (fname, content) in files.items():
                    fname = fname.replace('"', '_').replace('\r', '_').replace('\n', '_')
                    body += (f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"; filename="{fname}"\r\n'
                             f'Content-Type: application/octet-stream\r\n\r\n').encode() + content + b'\r\n'
                body += f'--{boundary}--\r\n'.encode()
                req = urllib.request.Request(self.api + method, data=body,
                                             headers={'Content-Type': f'multipart/form-data; boundary={boundary}'})
            else:
                req = urllib.request.Request(self.api + method, data=urllib.parse.urlencode(data).encode())
            try:
                with urllib.request.urlopen(req, timeout=http_timeout) as r:
                    return json.loads(r.read().decode())
            except urllib.error.HTTPError as e:
                try:
                    out = json.loads(e.read().decode())
                except Exception:
                    return {'ok': False, 'description': str(e)}
                wait = (out.get('parameters') or {}).get('retry_after')
                if e.code == 429 and wait and attempt < 2:
                    time.sleep(min(int(wait), 30) + 0.5)
                    continue
                return out
            except Exception as e:
                return {'ok': False, 'description': str(e)}
        return {'ok': False, 'description': 'rate limited'}

    # ---- high level ----
    def send(self, chat, text, md=True, footer_html=None, header_html=None, **kw):
        """Send text (Markdown by default), split safely; footer_html goes under the last part.
        Returns list of message ids ([] on failure)."""
        ids = []
        chunks = split_md(text or '(empty)') if md else split_plain(text or '(empty)')
        for n, chunk in enumerate(chunks):
            last = n == len(chunks) - 1
            r = None
            if md:
                h = (header_html + '\n\n' if n == 0 and header_html else '') + md_to_html(chunk) + \
                    ('\n\n' + footer_html if last and footer_html else '')
                r = self.call('sendMessage', chat_id=chat, text=h, parse_mode='HTML',
                              disable_web_page_preview='true', **kw)
            if not r or not r.get('ok'):
                if r:
                    self.log('html send failed, plain fallback:', r.get('description'))
                if last and footer_html:
                    chunk += '\n\n' + strip_tags(footer_html)
                if n == 0 and header_html:
                    chunk = strip_tags(header_html) + '\n\n' + chunk
                for part in split_plain(chunk):
                    r = self.call('sendMessage', chat_id=chat, text=part, disable_web_page_preview='true', **kw)
                    if r.get('ok'):
                        ids.append(r['result']['message_id'])
                    kw.pop('reply_markup', None)
                continue
            ids.append(r['result']['message_id'])
            kw.pop('reply_markup', None)     # buttons only on the first part
            kw.pop('reply_to_message_id', None)
        return ids

    def send_html(self, chat, html_text, **kw):
        """Send HTML; if Telegram rejects it, log why and send the same content as plain text."""
        r = self.call('sendMessage', chat_id=chat, text=html_text, parse_mode='HTML', disable_web_page_preview='true', **kw)
        if r.get('ok'):
            return r['result']['message_id']
        self.log('send_html rejected:', r.get('description'), '| head:', html_text[:120].replace('\n', ' '))
        r = self.call('sendMessage', chat_id=chat, text=strip_tags(html_text)[:4000] or '(empty)',
                      disable_web_page_preview='true', **kw)
        if not r.get('ok'):
            self.log('plain send also failed:', r.get('description'))
        return r['result']['message_id'] if r.get('ok') else None

    def edit_html(self, chat, mid, html_text, **kw):
        r = self.call('editMessageText', chat_id=chat, message_id=mid, text=html_text, parse_mode='HTML',
                      disable_web_page_preview='true', **kw)
        if r.get('ok') or 'not modified' in (r.get('description') or ''):
            return True
        self.log('edit_html rejected:', r.get('description'), '| head:', html_text[:120].replace('\n', ' '))
        r = self.call('editMessageText', chat_id=chat, message_id=mid, text=strip_tags(html_text)[:4000] or '(empty)',
                      disable_web_page_preview='true', **kw)
        return bool(r.get('ok'))

    def edit(self, chat, mid, text, md=True, **kw):
        text = (text or '(empty)')
        if utf16_len(text) > 4000:
            text = text[:3800] + '\n…'
        if md:
            r = self.call('editMessageText', chat_id=chat, message_id=mid, text=md_to_html(text), parse_mode='HTML',
                          disable_web_page_preview='true', **kw)
            if r.get('ok') or 'not modified' in (r.get('description') or ''):
                return True, None
        r = self.call('editMessageText', chat_id=chat, message_id=mid, text=text, disable_web_page_preview='true', **kw)
        ok = r.get('ok') or 'not modified' in (r.get('description') or '')
        return ok, None if ok else r.get('description')

    def send_album(self, chat, paths, caption_html=None, **kw):
        """Up to 10 images as one swipeable album. Returns first message id or None."""
        media, files = [], {}
        for i, p in enumerate(paths[:10]):
            key = f'p{i}'
            item = {'type': 'photo', 'media': f'attach://{key}'}
            if i == 0 and caption_html:
                item.update(caption=caption_html, parse_mode='HTML')
            media.append(item)
            files[key] = (os.path.basename(p), open(p, 'rb').read())
        if len(media) == 1:
            return self.send_photo(chat, paths[0], caption_html, **kw)
        r = self.call('sendMediaGroup', http_timeout=300, files=files, chat_id=chat, media=media, **kw)
        if not r.get('ok'):
            self.log('album failed:', r.get('description'))
            return None
        return r['result'][0]['message_id']

    def send_photo(self, chat, path, caption_html=None, as_document=False, **kw):
        """Send an image file; tall/large images go as a document so Telegram doesn't blur them."""
        data = open(path, 'rb').read()
        name = os.path.basename(path)
        if not as_document:
            r = self.call('sendPhoto', http_timeout=300, files={'photo': (name, data)}, chat_id=chat,
                          caption=caption_html, parse_mode='HTML' if caption_html else None, **kw)
            if r.get('ok'):
                return r['result']['message_id']
            self.log('sendPhoto failed, document fallback:', r.get('description'))
        r = self.call('sendDocument', http_timeout=300, files={'document': (name, data)}, chat_id=chat,
                      caption=caption_html, parse_mode='HTML' if caption_html else None, **kw)
        return r['result']['message_id'] if r.get('ok') else None

    def file_url(self, path):
        return f'https://api.telegram.org/file/bot{self.token}/{path}'


# ---------------- formatting ----------------
def strip_tags(s):
    return html.unescape(re.sub(r'<[^>]+>', '', s or ''))


def utf16_len(s):
    return len(s.encode('utf-16-le')) // 2


def esc(s):
    return html.escape(s or '', quote=False)


def _inline(s):
    codes = []

    def keep(m):
        codes.append(m.group(1))
        return f'\x00{len(codes) - 1}\x00'
    s = re.sub(r'`([^`\n]+)`', keep, s)
    s = esc(s)
    s = re.sub(r'^#{1,6}\s+(.+)$', r'<b>\1</b>', s, flags=re.M)
    s = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', s)
    s = re.sub(r'(?<![\w*])\*(?![\s*])(.+?)(?<![\s*])\*(?![\w*])', r'<i>\1</i>', s)
    s = re.sub(r'~~(.+?)~~', r'<s>\1</s>', s)
    s = re.sub(r'\[([^\]\n]+)\]\((https?://[^)\s]+)\)', lambda m: f'<a href="{m.group(2)}">{m.group(1)}</a>', s)
    s = re.sub(r'^(\s*)[-*] ', r'\1• ', s, flags=re.M)
    s = re.sub(r'^&gt; ?(.*)$', r'<blockquote>\1</blockquote>', s, flags=re.M)
    s = s.replace('</blockquote>\n<blockquote>', '\n')
    s = re.sub(r'\x00(\d+)\x00', lambda m: '<code>' + esc(codes[int(m.group(1))]) + '</code>', s)
    return s


def _text_part(s):
    """Non-code text: markdown tables become monospace blocks, the rest inline-formatted."""
    out, buf, table = [], [], []
    for line in s.split('\n'):
        if line.lstrip().startswith('|'):
            if buf:
                out.append(_inline('\n'.join(buf))); buf = []
            if not re.fullmatch(r'\s*\|[\s:|-]+\|\s*', line):
                table.append(line.strip())
        else:
            if table:
                out.append('<pre>' + esc(_table(table)) + '</pre>'); table = []
            buf.append(line)
    if table:
        out.append('<pre>' + esc(_table(table)) + '</pre>')
    if buf:
        out.append(_inline('\n'.join(buf)))
    return '\n'.join(out)


def dwidth(s):
    """Terminal display width: emoji and East-Asian wide characters take 2 cells."""
    w = 0
    for ch in s:
        o = ord(ch)
        if unicodedata.combining(ch) or o in (0x200d, 0xfe0f):
            continue
        w += 2 if unicodedata.east_asian_width(ch) in ('W', 'F') or 0x1f300 <= o <= 0x1faff else 1
    return w


def _table(rows):
    cells = [[c.strip().replace('**', '').replace('`', '') for c in r.strip('|').split('|')] for r in rows]
    n = max(len(r) for r in cells)
    cells = [[(r[i] if i < len(r) else '')[:28] for i in range(n)] for r in cells]
    w = [max(dwidth(r[i]) for r in cells) for i in range(n)]
    lines = []
    for k, r in enumerate(cells):
        lines.append('  '.join(c + ' ' * (w[i] - dwidth(c)) for i, c in enumerate(r)).rstrip())
        if k == 0 and len(cells) > 1:
            lines.append('  '.join('─' * w[i] for i in range(n)))
    return '\n'.join(lines)


def md_to_html(text):
    out = []
    for p in re.split(r'(```[^\n]*\n.*?```)', text, flags=re.S):
        m = re.match(r'```([^\n]*)\n(.*?)```$', p, re.S)
        if m:
            lang, code = m.group(1).strip(), esc(m.group(2).rstrip('\n'))
            out.append(f'<pre><code class="language-{esc(lang)}">{code}</code></pre>' if re.fullmatch(r'[\w+-]+', lang)
                       else f'<pre>{code}</pre>')
        elif p:
            out.append(_text_part(p))
    return ''.join(out).strip() or '(empty)'


def split_plain(text, limit=4000):
    parts, cur = [], ''
    for line in text.split('\n'):
        while utf16_len(line) > limit:
            head = line[:limit // 2]
            line = line[limit // 2:]
            if cur:
                parts.append(cur); cur = ''
            parts.append(head)
        if utf16_len(cur) + utf16_len(line) + 1 > limit:
            parts.append(cur); cur = line
        else:
            cur = cur + '\n' + line if cur else line
    if cur:
        parts.append(cur)
    return [p for p in parts if p.strip()] or ['(empty)']


def split_md(text, limit=LIMIT):
    """Split at line boundaries; a code fence cut by the split is closed and re-opened."""
    parts, cur, fence = [], [], None
    size = 0
    for line in text.split('\n'):
        pieces = [line] if utf16_len(line) <= limit else [line[i:i + limit // 2] for i in range(0, len(line), limit // 2)]
        for piece in pieces:
            if size + utf16_len(piece) + 1 > limit and cur:
                if fence is not None:
                    cur.append('```')
                parts.append('\n'.join(cur))
                cur = [fence] if fence is not None else []
                size = sum(utf16_len(x) + 1 for x in cur)
            cur.append(piece)
            size += utf16_len(piece) + 1
            if piece.lstrip().startswith('```'):
                fence = None if fence is not None else piece.strip()
    if cur:
        parts.append('\n'.join(cur))
    return [p for p in parts if p.strip()] or ['(empty)']
