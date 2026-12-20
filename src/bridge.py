#!/usr/bin/env python3
"""Telegram <-> Claude Code bridge.

Live sessions (started with `ct`, or with /new from Telegram) run inside an invisible tmux, so the phone gets
the whole terminal: a live screen with a keypad, typing straight into the prompt, real slash commands, an
activity feed of every tool call, and chat replies through the tgbridge channel.
Headless "bot" sessions (/bot) still work: each message runs `claude -p --resume`.

Token: macOS Keychain (service "claude-telegram", account "bot") — stored by `ctg setup`.
State: ~/.claude-telegram/{config.json, sessions.json, bridge.log, inbox/}  (CTG_HOME overrides)
"""
import datetime, json, os, re, secrets, shutil, socket, subprocess, sys, tempfile, threading, time, traceback, queue, urllib.request
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # python -I does not add the script folder
import paths                            # noqa: E402
import term                             # noqa: E402
HOME = paths.HOME
BASE = paths.STATE
BASE.mkdir(parents=True, exist_ok=True)
os.chmod(BASE, 0o700)
import render                           # noqa: E402
from tgapi import TG, esc, utf16_len    # noqa: E402

CONFIG = BASE / 'config.json'
SESSIONS = BASE / 'sessions.json'
LOGF = BASE / 'bridge.log'
INBOX = BASE / 'inbox'
SOCK = paths.sock('perm.sock')
CHAN_SOCK = paths.sock('channel.sock')
PERM_MCP = str(paths.CODE / 'perm_mcp.py')
CLAUDE = paths.CLAUDE or 'claude'
PYTHON = paths.PYTHON
PROJECTS = HOME / '.claude' / 'projects'
LIVE_DIR = HOME / '.claude' / 'sessions'
MAX_FILE = 49 * 1024 * 1024

lock = threading.RLock()


def log(*a):
    line = time.strftime('%F %T ') + ' '.join(str(x) for x in a)
    with open(LOGF, 'a') as f:
        f.write(line + '\n')


def load(path, default):
    try:
        return json.loads(path.read_text())
    except Exception:
        return default


def save(path, data):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False))
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def get_token():
    tok = os.environ.get('TELEGRAM_BOT_TOKEN')
    if tok:
        return tok.strip()
    r = subprocess.run(['security', 'find-generic-password', '-s', paths.KEYCHAIN, '-a', 'bot', '-w'],
                       capture_output=True, text=True)
    if r.returncode != 0 or not r.stdout.strip():
        log(f'FATAL: no bot token in Keychain (service {paths.KEYCHAIN}). Run: ctg setup. Retrying in 5 minutes')
        time.sleep(300)          # launchd restarts us; don't spin every 10 s
        sys.exit(1)
    return r.stdout.strip()


tg = TG(get_token(), log)

# ---------------- state ----------------
cfg = load(CONFIG, {})
cfg.setdefault('allowed_user_ids', [])
cfg.setdefault('default_cwd', str(HOME))
cfg.setdefault('default_mode', 'ask')      # ask | auto | full   (headless bot sessions)
cfg.setdefault('show_tools', True)
cfg.setdefault('mirror', 'on')             # on = sessions you are using from Telegram | all | off
cfg.setdefault('images', 'auto')           # auto = wide tables / long docs as images | text | image
cfg.setdefault('footer', 'on')             # compact status bar under Claude's messages
save(CONFIG, cfg)

state = load(SESSIONS, {})
state.setdefault('active', {})             # chat_id -> bot session name | 'live:<pid>'
state.setdefault('sessions', {})           # name -> {cwd, session_id, mode, model, always_allow:[]}
if not state['sessions']:
    state['sessions']['main'] = {'cwd': cfg['default_cwd'], 'session_id': None, 'mode': cfg['default_mode'],
                                 'model': None, 'always_allow': []}
for _s in state['sessions'].values():
    _s.pop('fork_next', None)
save(SESSIONS, state)


def persist():
    with lock:
        save(SESSIONS, {k: v for k, v in state.items() if not k.startswith('_')})


def owner_chat():
    return cfg['allowed_user_ids'][0] if cfg['allowed_user_ids'] else None


def safe_chat(c):
    """Only ever talk to the paired owner, whatever chat id a session asks for."""
    try:
        c = int(c)
    except (TypeError, ValueError):
        return owner_chat()
    return c if c in cfg['allowed_user_ids'] else owner_chat()


pairing_code = None
if not cfg['allowed_user_ids']:
    pairing_code = f'{secrets.randbelow(10**6):06d}'
    (BASE / 'PAIRING_CODE.txt').write_text(pairing_code + '\n')
    os.chmod(BASE / 'PAIRING_CODE.txt', 0o600)
    subprocess.run(['osascript', '-e', f'display notification "Send /pair {pairing_code} to your bot" with title "Claude Telegram bridge"'])
    log('pairing mode; code written to PAIRING_CODE.txt')

running = {}        # bot session name -> Popen
queues = {}         # bot session name -> [(chat, prompt)]
pending = {}        # perm request id -> {...}
typing_to = {}      # chat -> pid of the live session that plain text is typed into


# ---------------- tool summaries ----------------
def brief(tool, inp):
    inp = inp or {}
    if tool == 'Bash':
        return (inp.get('command') or '').strip().split('\n')[0]
    if tool in ('Edit', 'Write', 'Read', 'NotebookEdit', 'MultiEdit'):
        p = inp.get('file_path') or inp.get('notebook_path') or ''
        return p.replace(str(HOME), '~')
    if tool in ('Grep', 'Glob'):
        return inp.get('pattern', '')
    if tool == 'WebFetch':
        return inp.get('url', '')
    if tool == 'WebSearch':
        return inp.get('query', '')
    if tool in ('Agent', 'Task'):
        return inp.get('description', '')
    if tool == 'Skill':
        return inp.get('skill', '')
    for v in inp.values():
        if isinstance(v, str) and v.strip():
            return v.strip().split('\n')[0]
    return ''


def tool_label(name):
    m = re.match(r'mcp__(.+?)__(.+)', name or '')
    if m:
        return f'{m.group(2)} ({m.group(1).replace("claude_ai_", "").replace("plugin_", "")})'
    return name or '?'


HIDDEN_TOOLS = re.compile(r'mcp__tgbridge__|^(TodoWrite|ToolSearch)$')


def permission_text(tool, inp):
    if tool == 'Bash':
        return inp.get('command', '')
    if tool == 'Edit':
        return f"{inp.get('file_path','')}\n- {inp.get('old_string','')[:300]}\n+ {inp.get('new_string','')[:300]}"
    if tool == 'Write':
        return f"{inp.get('file_path','')}\n({len(inp.get('content',''))} chars)\n{inp.get('content','')[:300]}"
    return brief(tool, inp) or json.dumps(inp, ensure_ascii=False)[:800]


# ---------------- status footer (programmatic: transcript + usage cache) ----------------
_foot_cache = {}
MODE_SHORT = {'auto': 'auto', 'acceptEdits': 'edits', 'plan': 'plan', 'bypassPermissions': '⚠ bypass', 'dontAsk': 'dontAsk'}


def pretty_model(m):
    mm = re.match(r'claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?!\d)', m or '')
    if not mm:
        return m or ''
    return mm.group(1).title() + ' ' + mm.group(2) + (f'.{mm.group(3)}' if mm.group(3) else '')


def usage_cache():
    d = {}
    try:
        for line in open(HOME / '.claude' / '.statusline-usage-cache'):
            k, _, v = line.strip().partition('=')
            d[k] = v
    except OSError:
        return {}
    try:
        if time.time() - int(d.get('TIMESTAMP') or 0) > 6 * 3600:
            return {}
    except ValueError:
        return {}
    return d


def local_hm(iso):
    try:
        return datetime.datetime.fromisoformat(iso.replace('Z', '+00:00')).astimezone().strftime('%H:%M')
    except Exception:
        return ''


def short_label(pid):
    """'C2' when several live sessions are connected, else nothing."""
    c = live_conns.get(pid)
    return f"C{c['n']}" if c and len(live_conns) > 1 else ''


def status_footer(sid, label=''):
    """One-line status bar. compact: [C2 ·] [branch ·] model · ctx% · 5h% [· week% if high] [· mode if notable]
    full (/footer full): everything, like the terminal status line."""
    style = cfg.get('footer', 'on')
    if style == 'off' or not sid:
        return None
    hit = _foot_cache.get((sid, label))
    if hit and time.time() - hit[0] < 3:
        return hit[1]
    model = effort = branch = mode = None
    tokens = None
    f = find_transcript(sid)
    if f:
        try:
            size = f.stat().st_size
            with open(f, 'rb') as fh:
                fh.seek(max(0, size - 600_000))
                tail = fh.read().decode('utf-8', 'replace').splitlines()
        except OSError:
            tail = []
        for line in reversed(tail):
            try:
                if tokens is None and '"usage"' in line and '"assistant"' in line:
                    d = json.loads(line)
                    if d.get('type') == 'assistant' and not d.get('isSidechain') and d.get('message', {}).get('usage'):
                        u = d['message']['usage']
                        tokens = (u.get('input_tokens') or 0) + (u.get('cache_creation_input_tokens') or 0) + \
                                 (u.get('cache_read_input_tokens') or 0)
                        model, effort = d['message'].get('model'), d.get('effort')
                        branch = branch or d.get('gitBranch')
                if mode is None and '"permission-mode"' in line:
                    mode = json.loads(line).get('permissionMode') or ''
                if branch is None and '"gitBranch"' in line:
                    branch = json.loads(line).get('gitBranch')
            except ValueError:
                continue
            if tokens is not None and mode is not None and branch is not None:
                break
    full = style == 'full'
    parts = [label] if label else []
    if branch and branch != 'HEAD' and (full or branch not in ('main', 'master')):
        parts.append('⎇ ' + branch)
    if model:
        parts.append(pretty_model(model) + (f' {effort[:3]}' if effort and full else ''))
    if tokens is not None:
        win = cfg.get('context_window') or (1_000_000 if tokens > 200_000 or '[1m]' in (model or '')
                                            or re.search(r'-[5-9]-', model or '') else 200_000)
        parts.append(f'ctx {tokens * 100 // win}%')
    u = usage_cache()
    util = int(u['UTILIZATION']) if (u.get('UTILIZATION') or '').isdigit() else None
    if util is not None:
        r = local_hm(u.get('RESETS_AT') or '') if full or util >= 70 else ''
        parts.append(f'5h {util}%' + (f'→{r}' if r else ''))
    wk = int(u['WEEKLY_UTILIZATION']) if (u.get('WEEKLY_UTILIZATION') or '').isdigit() else None
    if wk is not None and (full or wk >= 50):
        parts.append(f'wk {wk}%')
    if MODE_SHORT.get(mode or '') and (full or mode in ('plan', 'bypassPermissions', 'acceptEdits')):
        parts.append(MODE_SHORT[mode])
    out = ' · '.join(parts) or None
    _foot_cache[(sid, label)] = (time.time(), out)
    return out


def foot_html(footer):
    return f'<code>{esc(footer)}</code>' if footer else None


def live_sid(pid):
    return registry(pid).get('sessionId') or live_conns.get(pid, {}).get('info', {}).get('session_id')


# ---------------- smart sending: text, or programmatic images when they read better ----------------
text_store = {}       # token -> markdown (the "📝 Text" button on images)


def keep_text(md):
    tok = secrets.token_hex(4)
    text_store[tok] = md
    while len(text_store) > 100:
        text_store.pop(next(iter(text_store)))
    return {'inline_keyboard': [[{'text': '📝 Text', 'callback_data': f't:{tok}'}]]}


def md_segments(md):
    """[('text', s) | ('table', s)] — tables outside code fences."""
    segs, buf, tbl, fence = [], [], [], False
    for line in md.split('\n'):
        if line.lstrip().startswith('```'):
            fence = not fence
        if not fence and line.lstrip().startswith('|'):
            tbl.append(line); continue
        if tbl:
            if len(tbl) >= 2:
                if buf:
                    segs.append(('text', '\n'.join(buf))); buf = []
                segs.append(('table', '\n'.join(tbl)))
            else:
                buf.extend(tbl)
            tbl = []
        buf.append(line)
    if tbl:
        if len(tbl) >= 2:
            if buf:
                segs.append(('text', '\n'.join(buf))); buf = []
            segs.append(('table', '\n'.join(tbl)))
        else:
            buf.extend(tbl)
    if buf:
        segs.append(('text', '\n'.join(buf)))
    return [(k, v) for k, v in segs if v.strip()]


def wide_table(t):
    rows = [r for r in t.split('\n') if r.strip()]
    cols = len(rows[0].strip().strip('|').split('|')) if rows else 0
    return cols >= 4 or max((len(r) for r in rows), default=0) > 48


def png_height(path):
    r = subprocess.run([render.MAGICK, 'identify', '-format', '%h', path], capture_output=True, text=True)
    return int(r.stdout) if r.stdout.strip().isdigit() else 0


def plain_preview(md, n=600):
    t = re.sub(r'```.*?```', '[code]', md, flags=re.S)
    t = re.sub(r'^\s*\|.*$', '', t, flags=re.M)
    t = re.sub(r'[*_`#>]+', '', t)
    t = re.sub(r'\n{3,}', '\n\n', t).strip()
    return t if len(t) <= n else t[:n].rsplit(' ', 1)[0] + '…'


def send_png(chat, png, caption_html=None, markup=None, **kw):
    try:
        doc = png_height(png) > 4200          # very tall: send as a file so it stays sharp
        return tg.send_photo(chat, png, caption_html, as_document=doc,
                             reply_markup=markup, **kw)
    finally:
        shutil.rmtree(os.path.dirname(png), ignore_errors=True)


def smart_send(chat, md, header='', footer=None, mode=None, **kw):
    """Claude's text -> Telegram, choosing the format by rules (no LLM):
    plain chat stays text; wide tables become images in place; long structured documents become one
    rendered page (with a 📝 Text button). header = bold label line, footer = status bar."""
    md = (md or '').strip() or '(empty)'
    mode = mode if mode in ('auto', 'text', 'image') else cfg.get('images', 'auto')
    fh = foot_html(footer)
    if mode != 'text' and render.available():
        segs = md_segments(md)
        heads = len(re.findall(r'^#{1,4} ', md, re.M))
        long_doc = utf16_len(md) > 2800 and (heads >= 2 or any(k == 'table' for k, _ in segs) or md.count('```') >= 4)
        if mode == 'image' or long_doc:
            tg.call('sendChatAction', http_timeout=10, chat_id=chat, action='upload_photo')
            png = render.render_markdown(md, footer=footer)
            if png:
                cap = (f'<b>{esc(header.strip(" *"))}</b>\n' if header.strip() else '') + esc(plain_preview(md))
                if fh:
                    cap += '\n' + fh
                mid = send_png(chat, png, cap, keep_text(md), **kw)
                if mid:
                    return [mid]
        elif any(k == 'table' and wide_table(v) for k, v in segs):
            ids, first = [], True
            for i, (k, v) in enumerate(segs):
                last = i == len(segs) - 1
                if k == 'table' and wide_table(v):
                    png = render.render_markdown(v)
                    if png:
                        cap = (f'<b>{esc(header.strip(" *"))}</b>' if first and header.strip() else '')
                        if last and fh:
                            cap = (cap + '\n' if cap else '') + fh
                        mid = send_png(chat, png, cap or None, keep_text(v), **kw)
                        if mid:
                            ids.append(mid); first = False
                            continue
                ids += tg.send(chat, (header if first else '') + v, footer_html=fh if last else None, **kw)
                first = False
            if ids:
                return ids
    return tg.send(chat, header + md, footer_html=fh, **kw)


# ---------------- screenshots ----------------
def send_terminal_shot(chat, t, label, pid=None):
    ansi, cols = term.capture_ansi(t)
    if ansi is None:
        tg.send(chat, '⚠️ Could not read that terminal.'); return
    tg.call('sendChatAction', http_timeout=10, chat_id=chat, action='upload_photo')
    png = render.render_terminal(ansi, label, cols)
    if not png:
        tg.send(chat, '⚠️ Rendering failed (needs Google Chrome + ImageMagick).'); return
    send_png(chat, png, foot_html(status_footer(live_sid(pid), short_label(pid))) if pid else None,
             disable_notification='true')


def send_mac_screenshot(chat, arg=''):
    d = tempfile.mkdtemp(prefix='tgshot-')
    png = os.path.join(d, 'mac.png')
    cmd = ['screencapture', '-x', '-t', 'png']
    if arg.isdigit():
        cmd += ['-D', arg]
    subprocess.run(cmd + [png], capture_output=True, timeout=20)
    if not os.path.exists(png) or os.path.getsize(png) < 5000:
        shutil.rmtree(d, ignore_errors=True)
        tg.send(chat, '⚠️ macOS blocked the screenshot. Allow it once: System Settings → Privacy & Security → '
                      'Screen & System Audio Recording → enable **Python** (the bridge runs as python3), then /mac again.')
        return
    full = arg == 'file'
    if not full:
        subprocess.run([render.MAGICK, png, '-resize', '2560x2560>', png], capture_output=True, timeout=30)
    try:
        tg.send_photo(chat, png, None, as_document=full)
    finally:
        shutil.rmtree(d, ignore_errors=True)


# ---------------- activity message (edited in place) ----------------
class Activity:
    """One Telegram message per stretch of tool calls, edited in place as Claude works."""

    def __init__(self, chat, label, footer_fn=None):
        self.chat, self.label, self.footer_fn = chat, label, footer_fn
        self.tools = []                 # [id, name, brief, state]
        self.thinking = False
        self.start = time.time()
        self.mid = None
        self.last_html = None
        self.last_edit = 0
        self.timer = None
        self.closed = False
        self.lock = threading.Lock()

    def tool(self, tid, name, inp):
        if HIDDEN_TOOLS.search(name or ''):
            return
        with self.lock:
            self.tools.append([tid, name, brief(name, inp), 'run'])
            self.thinking = False
        self.flush()

    def result(self, tid, is_error):
        with self.lock:
            for t in self.tools:
                if t[0] == tid:
                    t[3] = 'err' if is_error else 'ok'
        self.flush()

    def think(self):
        if not self.thinking:
            self.thinking = True
            self.flush()

    def render(self, how=None):
        el = int(time.time() - self.start)
        el = el - el % 5 if how is None else el
        n = len(self.tools)
        head = {None: '⚙️ <b>Working</b>', 'ok': '✅ <b>Done</b>', 'seg': '🔧', 'stop': '⏹ <b>Stopped</b>'}[how]
        meta = [esc(self.label)] if self.label else []
        if how != 'seg':
            meta.append(f'{el // 60}:{el % 60:02d}')
        if n:
            meta.append(f'{n} tool' + ('s' if n != 1 else ''))
        lines = [head + ' ' + ' · '.join(meta)]
        if len(self.tools) > 8:
            lines.append(f'<i>… {len(self.tools) - 8} earlier</i>')
        for _, name, b, st in self.tools[-8:]:
            icon = {'run': '⏳', 'ok': '✓', 'err': '✗'}[st]
            b = b if len(b) <= 70 else b[:67] + '…'
            lines.append(f'{icon} <b>{esc(tool_label(name))}</b>' + (f' <code>{esc(b)}</code>' if b else ''))
        if how is None and self.thinking:
            lines.append('💭 <i>thinking…</i>')
        if how in ('ok', 'stop') and self.footer_fn:
            f = self.footer_fn()
            if f:
                lines.append(foot_html(f))
        return '\n'.join(lines)

    def flush(self, how=None, force=False):
        with self.lock:
            if self.closed or (not self.tools and self.mid is None):
                return
            wait = 2.0 - (time.time() - self.last_edit)
            if wait > 0 and not force:
                if not self.timer:
                    self.timer = threading.Timer(wait, self._timed)
                    self.timer.daemon = True
                    self.timer.start()
                return
            html = self.render(how)
            if html == self.last_html:
                return
            self.last_html, self.last_edit = html, time.time()
            if self.mid is None:
                self.mid = tg.send_html(self.chat, html, disable_notification='true')
            else:
                tg.edit_html(self.chat, self.mid, html)

    def _timed(self):
        with self.lock:
            self.timer = None
        self.flush()

    def finish(self, how='ok'):
        self.flush(how=how, force=True)
        with self.lock:
            self.closed = True
            if self.timer:
                self.timer.cancel()


# ---------------- headless permission socket ----------------
def perm_server():
    try:
        os.unlink(SOCK)
    except FileNotFoundError:
        pass
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(SOCK)
    os.chmod(SOCK, 0o600)
    srv.listen(16)
    while True:
        conn, _ = srv.accept()
        threading.Thread(target=handle_perm, args=(conn,), daemon=True).start()


def allow_key(tool, inp):
    """'Always allow' scope: a Bash command prefix (first word), otherwise the whole tool."""
    if tool == 'Bash':
        first = (inp.get('command') or '').strip().split()[:1]
        return f'Bash({first[0]} …)' if first else None
    return tool


def handle_perm(conn):
    try:
        buf = b''
        while not buf.endswith(b'\n'):
            c = conn.recv(65536)
            if not c:
                break
            buf += c
        req = json.loads(buf.decode())
        name, tool, inp = req.get('session'), req.get('tool_name'), req.get('input', {})
        sess = state['sessions'].get(name, {})
        key = allow_key(tool, inp)
        if key and key in sess.get('always_allow', []):
            decision = {'behavior': 'allow', 'updatedInput': inp}
        else:
            chat = owner_chat()
            rid = secrets.token_hex(4)
            ev = threading.Event()
            pending[rid] = {'event': ev, 'decision': None, 'session': name, 'tool': tool, 'key': key}
            rows = [[{'text': '✅ Allow', 'callback_data': f'p:{rid}:y'}, {'text': '❌ Deny', 'callback_data': f'p:{rid}:n'}]]
            if key:
                rows.append([{'text': f'✅ Always allow {key} in "{name}"', 'callback_data': f'p:{rid}:a'}])
            ids = tg.send(chat, f'🔐 **[{name}] wants to use {tool}**\n```\n{permission_text(tool, inp)}\n```',
                          reply_markup={'inline_keyboard': rows})
            pending[rid]['msg_id'] = ids[0] if ids else None
            ok = ev.wait(timeout=1800)
            d = pending.pop(rid, {}).get('decision') if ok else None
            if d in ('y', 'a'):
                if d == 'a' and key:
                    with lock:
                        sess.setdefault('always_allow', []).append(key)
                    persist()
                decision = {'behavior': 'allow', 'updatedInput': inp}
            else:
                decision = {'behavior': 'deny', 'message': 'Denied by the user on Telegram' if ok else 'No answer on Telegram within 30 minutes'}
        conn.sendall((json.dumps(decision) + '\n').encode())
    except Exception as e:
        log('perm error', repr(e))
        try:
            conn.sendall((json.dumps({'behavior': 'deny', 'message': f'bridge error {e}'}) + '\n').encode())
        except Exception:
            pass
    finally:
        conn.close()


# ---------------- headless bot sessions ----------------
def build_cmd(name, sess, prompt):
    cmd = [CLAUDE, '-p', prompt, '--output-format', 'stream-json', '--verbose']
    if sess.get('session_id'):
        cmd += ['--resume', sess['session_id']]
        if sess['session_id'] in {x['id'] for x in live_sessions()}:
            cmd += ['--fork-session']           # open in a terminal right now: work on a copy
    if sess.get('model'):
        cmd += ['--model', sess['model']]
    mode = sess.get('mode', 'ask')
    if mode == 'full':
        cmd += ['--dangerously-skip-permissions']
    else:
        mcp = BASE / f'.mcp-{re.sub(r"[^A-Za-z0-9_-]", "_", name)}.json'
        mcp.write_text(json.dumps({'mcpServers': {'tgperm': {'command': PYTHON, 'args': ['-I', PERM_MCP],
                                   'env': {'BRIDGE_SOCK': SOCK, 'BRIDGE_SESSION': name}}}}))
        cmd += ['--mcp-config', str(mcp), '--permission-prompt-tool', 'mcp__tgperm__approve',
                '--permission-mode', 'auto' if mode == 'auto' else 'manual']
    return cmd


def typing_loop(chat, name):
    while name in running:
        tg.call('sendChatAction', http_timeout=10, chat_id=chat, action='typing')
        time.sleep(5)


def run_turn(chat, name, prompt):
    sess = state['sessions'][name]
    cwd = sess.get('cwd') or cfg['default_cwd']
    if not os.path.isdir(cwd):
        tg.send(chat, f'⚠️ [{name}] folder not found: {cwd}'); return
    cmd = build_cmd(name, sess, prompt)
    env = dict(os.environ, PATH=paths.run_path())
    log('run', name, cwd)
    p = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
    running[name] = p
    threading.Thread(target=typing_loop, args=(chat, name), daemon=True).start()
    texts, result = [], None
    label = name if len(state['sessions']) > 1 else ''
    ffn = lambda: status_footer(sess.get('session_id'), label)  # noqa: E731
    act = Activity(chat, label, ffn)
    try:
        for line in p.stdout:
            try:
                ev = json.loads(line)
            except Exception:
                continue
            t = ev.get('type')
            if t == 'system' and ev.get('subtype') == 'init' and ev.get('session_id'):
                with lock:
                    sess['session_id'] = ev['session_id']
                persist()
            elif t == 'assistant':
                for block in ev.get('message', {}).get('content', []):
                    if block.get('type') == 'text' and block.get('text', '').strip():
                        if act.tools:
                            act.finish('seg'); act = Activity(chat, label, ffn)
                        smart_send(chat, block['text'], footer=ffn())
                        texts.append(block['text'])
                    elif block.get('type') == 'tool_use' and cfg.get('show_tools'):
                        act.tool(block.get('id'), block.get('name'), block.get('input', {}))
                    elif block.get('type') == 'thinking':
                        act.think()
            elif t == 'user':
                for block in ev.get('message', {}).get('content', []) if isinstance(ev.get('message', {}).get('content'), list) else []:
                    if block.get('type') == 'tool_result':
                        act.result(block.get('tool_use_id'), block.get('is_error'))
            elif t == 'result':
                result = ev
                if ev.get('session_id'):
                    with lock:
                        sess['session_id'] = ev['session_id']
                    persist()
        p.wait()
        err = p.stderr.read().strip()
        act.finish('stop' if p.returncode not in (0, None) else 'ok')
        if p.returncode not in (0, None) and not texts:
            tg.send(chat, f'⚠️ [{name}] Claude exited with code {p.returncode}\n```\n{err[-1500:]}\n```')
        elif result and result.get('is_error'):
            tg.send(chat, f'⚠️ [{name}] {result.get("result") or result.get("subtype")}')
        elif not texts and result and result.get('result'):
            smart_send(chat, result['result'], footer=ffn())
    finally:
        running.pop(name, None)


def worker(name):
    while True:
        with lock:
            q = queues.get(name) or []
            if not q:
                queues.pop(name, None)
                return
            chat, prompt = q.pop(0)
        try:
            run_turn(chat, name, prompt)
        except Exception:
            log('run error', traceback.format_exc())
            tg.send(chat, f'⚠️ [{name}] bridge error, see bridge.log')


def submit(chat, name, prompt):
    with lock:
        busy = name in queues
        queues.setdefault(name, []).append((chat, prompt))
    if busy:
        tg.send(chat, f'⏳ [{name}] queued (Claude is still working on the previous message). /stop to cancel it.')
    else:
        threading.Thread(target=worker, args=(name,), daemon=True).start()


# ---------------- Claude Code's own session registry ----------------
def find_transcript(sid):
    files = list(PROJECTS.glob(f'*/{sid}.jsonl')) if sid else []
    return files[0] if files else None


def session_title(sid):
    """Latest title of a session transcript (cheap: reads the file tail)."""
    f = find_transcript(sid)
    if not f:
        return '', None
    title, entry = '', None
    try:
        size = f.stat().st_size
        with open(f, 'rb') as fh:
            fh.seek(max(0, size - 400_000))
            tail = fh.read().decode('utf-8', 'replace').splitlines()
        for line in reversed(tail):
            if '"ai-title"' in line or '"custom-title"' in line:
                try:
                    d = json.loads(line)
                    title = d.get('customTitle') or d.get('aiTitle') or ''
                    if title:
                        break
                except Exception:
                    pass
        with open(f, encoding='utf-8', errors='replace') as fh:
            for i, line in enumerate(fh):
                if i > 60:
                    break
                m = re.search(r'"entrypoint":"([^"]+)"', line)
                if m:
                    entry = m.group(1); break
    except OSError:
        pass
    return title, entry


def pid_alive(pid):
    try:
        os.kill(int(pid), 0); return True
    except Exception:
        return False


def registry(pid):
    return load(LIVE_DIR / f'{pid}.json', {})


def live_sessions():
    """Interactive Claude Code sessions open on the Mac right now."""
    out = []
    for f in LIVE_DIR.glob('*.json'):
        d = load(f, None)
        if not d or d.get('kind') != 'interactive' or not pid_alive(d.get('pid')):
            continue
        title, _ = session_title(d.get('sessionId', ''))
        out.append({'id': d.get('sessionId'), 'pid': str(d.get('pid')), 'cwd': d.get('cwd') or str(HOME),
                    'name': d.get('name') or '', 'status': d.get('status', '?'), 'title': title,
                    'updated': d.get('updatedAt', 0)})
    out.sort(key=lambda x: -x['updated'])
    return out


def local_sessions(limit=12):
    """Recent closed interactive sessions, newest first."""
    live_ids = {x['id'] for x in live_sessions()}
    items = []
    for f in PROJECTS.glob('*/*.jsonl'):
        try:
            items.append((f.stat().st_mtime, f))
        except OSError:
            pass
    items.sort(reverse=True)
    out = []
    for mt, f in items:
        if len(out) >= limit:
            break
        sid = f.stem
        if sid in live_ids:
            continue
        title, entry = session_title(sid)
        if entry and entry != 'cli':
            continue
        cwd = None
        try:
            with open(f, encoding='utf-8', errors='replace') as fh:
                for i, line in enumerate(fh):
                    if i > 60:
                        break
                    m = re.search(r'"cwd":"((?:[^"\\]|\\.)*)"', line)
                    if m:
                        cwd = json.loads('"' + m.group(1) + '"'); break
        except OSError:
            continue
        if not cwd or cwd.startswith(('/private/tmp', '/tmp', str(BASE))):
            continue
        out.append({'id': sid, 'cwd': cwd, 'time': time.strftime('%d %b %H:%M', time.localtime(mt)),
                    'title': title or '(untitled)'})
    return out


# ---------------- live sessions (channel connections) ----------------
live_conns = {}       # pid -> {'conn','wlock','info','title','n','t'(tmux target|None),'mirror'}
live_perm = {}        # token -> (pid, request_id)
pending_activate = {} # tmux session name -> chat


def live_label(pid):
    c = live_conns.get(pid, {})
    info = c.get('info', {})
    return c.get('title') or info.get('name') or f'pid {pid}'


def live_list():
    return sorted(live_conns.keys(), key=lambda k: live_conns[k]['n'])


def live_by_n(n):
    for pid, c in live_conns.items():
        if c['n'] == n:
            return pid
    return None


def to_live(pid, obj):
    c = live_conns.get(pid)
    if not c:
        return False
    try:
        with c['wlock']:
            c['conn'].sendall((json.dumps(obj) + '\n').encode())
        return True
    except OSError:
        return False


def watched(pid, origin=None):
    mode = cfg.get('mirror', 'on')
    if mode == 'off':
        return False
    if mode == 'all' or origin in ('telegram', 'phone'):
        return True
    chat = owner_chat()
    return state['active'].get(str(chat)) == f'live:{pid}'


def strip_ansi(s):
    return re.sub(r'\x1b\[[0-9;?]*[ -/]*[@-~]', '', s)


class Mirror(threading.Thread):
    """Follows a live session's transcript and mirrors it to Telegram: an activity feed of tool calls,
    prompts typed on the Mac, Claude's text, slash-command output, and a typing indicator."""

    def __init__(self, pid, conn):
        super().__init__(daemon=True)
        self.pid, self.conn = pid, conn
        self.sid = self.path = None
        self.off, self.buf = 0, b''
        self.act = None
        self.origin = None
        self.replied = False
        self.last_text = None
        self.status = None
        self.last_typing = 0
        self.typed = []                 # [(text, ts)] typed into the terminal from the phone

    def alive(self):
        c = live_conns.get(self.pid)
        return bool(c) and c['conn'] is self.conn

    def run(self):
        first = True
        while self.alive():
            try:
                self.tick(first)
                first = False
            except Exception:
                log('mirror error', traceback.format_exc())
            time.sleep(1)
        self.end_turn('stop')

    @property
    def chat(self):
        return owner_chat()

    @property
    def label(self):
        return short_label(self.pid)

    def tick(self, first):
        reg = registry(self.pid)
        sid = reg.get('sessionId') or live_conns.get(self.pid, {}).get('info', {}).get('session_id')
        if sid and sid != self.sid:
            path = find_transcript(sid)
            if path:
                self.sid, self.path, self.buf = sid, path, b''
                self.off = path.stat().st_size if first else 0
                c = live_conns.get(self.pid)
                if c:
                    c['title'] = session_title(sid)[0] or c.get('title')
        if self.path:
            try:
                size = self.path.stat().st_size
            except OSError:
                size = self.off
            if size > self.off:
                with open(self.path, 'rb') as fh:
                    fh.seek(self.off)
                    data = fh.read(size - self.off)
                self.off += len(data)
                self.buf += data
                while b'\n' in self.buf:
                    line, self.buf = self.buf.split(b'\n', 1)
                    try:
                        self.process(json.loads(line.decode('utf-8', 'replace')))
                    except ValueError:
                        pass
        st = reg.get('status')
        if st != self.status:
            if st == 'idle' and self.status is not None:
                self.end_turn('ok')
            self.status = st
        if st == 'busy' and watched(self.pid, self.origin) and time.time() - self.last_typing > 5:
            self.last_typing = time.time()
            tg.call('sendChatAction', http_timeout=10, chat_id=self.chat, action='typing')
        if self.act:
            self.act.flush()

    def footer(self):
        return status_footer(self.sid or live_sid(self.pid), self.label)

    def activity(self):
        if not self.act and watched(self.pid, self.origin):
            self.act = Activity(self.chat, self.label, self.footer)  # label = C2
        return self.act

    def end_turn(self, how):
        if self.act:
            self.act.finish(how)
            self.act = None
        if self.origin == 'telegram' and not self.replied and self.last_text and how == 'ok':
            smart_send(self.chat, self.last_text, footer=self.footer())
        self.origin, self.replied, self.last_text = None, False, None

    def prompt(self, text, channel=False):
        s = re.sub(r'</?pasted_content[^>]*>', '', text).strip()
        if '<local-command-stdout>' in s:
            out = strip_ansi(re.sub(r'</?local-command-std(out|err)>', '', s)).strip()
            if out and watched(self.pid, self.origin or 'mac'):
                tg.send_html(self.chat, f'<pre>{esc(out[-3500:])}</pre>', disable_notification='true')
            return
        if s.startswith('[Request interrupted'):
            self.end_turn('stop')
            return
        if s.startswith(('<local-command-caveat>', '<system-reminder>', '<task-notification>', '<command-message>')) \
                and '<command-name>' not in s:
            return
        self.end_turn('ok')
        now = time.time()
        self.typed = [(t, ts) for t, ts in self.typed if now - ts < 120]
        shown = s
        m = re.search(r'<command-name>(.*?)</command-name>', s, re.S)
        if m:
            a = re.search(r'<command-args>(.*?)</command-args>', s, re.S)
            shown = (m.group(1) + ' ' + (a.group(1) if a else '')).strip()
        if channel or s.startswith('<channel'):
            self.origin = 'telegram'
        elif any(t.strip() and (shown.startswith(t.strip()[:200]) or t.strip().startswith(shown[:200]))
                 for t, _ in self.typed):
            self.origin = 'phone'
        else:
            self.origin = 'mac'
            if watched(self.pid, 'mac'):
                head = f'⌨️ <b>Mac</b>' + (f' · {esc(self.label)}' if self.label else '')
                tg.send_html(self.chat, f'{head}\n{esc(shown[:700])}', disable_notification='true')

    def say(self, text):
        self.last_text = text
        if self.origin == 'telegram' or self.replied or not watched(self.pid, self.origin):
            return
        if self.act:
            self.act.finish('seg'); self.act = None
        smart_send(self.chat, text, footer=self.footer(), disable_notification='true')

    def process(self, d):
        if d.get('isSidechain'):
            return
        t = d.get('type')
        msg = d.get('message') or {}
        content = msg.get('content')
        if t == 'user':
            if isinstance(content, list):
                texts = []
                for b in content:
                    if b.get('type') == 'tool_result':
                        if self.act:
                            self.act.result(b.get('tool_use_id'), b.get('is_error'))
                    elif b.get('type') == 'text':
                        texts.append(b.get('text', ''))
                if not texts:
                    return
                content = '\n'.join(texts)
            kind = (d.get('origin') or {}).get('kind')
            if not isinstance(content, str):
                return
            if kind == 'channel':
                self.prompt(content, channel=True)
            elif not d.get('isMeta'):
                self.prompt(content)
        elif t == 'assistant' and isinstance(content, list):
            for b in content:
                bt = b.get('type')
                if bt == 'thinking':
                    a = self.activity()
                    if a:
                        a.think()
                elif bt == 'tool_use':
                    if (b.get('name') or '').endswith('tgbridge__reply'):
                        self.replied = True
                    a = self.activity()
                    if a:
                        a.tool(b.get('id'), b.get('name'), b.get('input', {}))
                elif bt == 'text' and (b.get('text') or '').strip():
                    self.say(b['text'])


def note_typed(pid, text):
    mir = live_conns.get(pid, {}).get('mirror')
    if mir:
        mir.typed.append((text, time.time()))


def send_file(chat, fp, caption=None):
    if not fp or not os.path.isfile(fp):
        return None, f'file not found: {fp}'
    size = os.path.getsize(fp)
    if size > MAX_FILE:
        return None, 'file is larger than the 50 MB Telegram bot limit'
    data = open(fp, 'rb').read()
    ext = os.path.splitext(fp)[1].lower()
    if ext in ('.png', '.jpg', '.jpeg', '.webp') and size < 10 * 1024 * 1024:
        r = tg.call('sendPhoto', http_timeout=300, files={'photo': (os.path.basename(fp), data)}, chat_id=chat, caption=caption)
        if r.get('ok'):
            return r['result']['message_id'], None
    r = tg.call('sendDocument', http_timeout=300, files={'document': (os.path.basename(fp), data)}, chat_id=chat, caption=caption)
    return (r['result']['message_id'], None) if r.get('ok') else (None, r.get('description'))


def handle_live(conn):
    pid = None
    buf = b''

    def answer(m, **res):
        if m.get('id'):
            to_live(pid, {'type': 'result', 'id': m['id'], **res})
    try:
        while True:
            chunk = conn.recv(65536)
            if not chunk:
                break
            buf += chunk
            while b'\n' in buf:
                line, buf = buf.split(b'\n', 1)
                try:
                    m = json.loads(line.decode())
                except Exception:
                    continue
                t = m.get('type')
                if t == 'hello':
                    pid = str(m.get('pid'))
                    tt = term.from_env(m.get('tmux'), m.get('pane'))
                    with lock:
                        used = {c['n'] for p, c in live_conns.items() if p != pid}
                        n = live_conns.get(pid, {}).get('n') or next(i for i in range(1, 999) if i not in used)
                        live_conns[pid] = {'conn': conn, 'wlock': threading.Lock(), 'info': m, 'n': n, 't': tt,
                                           'title': session_title(m.get('session_id') or '')[0]}
                    log('live session connected', pid, m.get('cwd'), 'tmux' if tt else 'no-tmux')
                    mir = Mirror(pid, conn)
                    live_conns[pid]['mirror'] = mir
                    mir.start()
                    if tt:
                        chat = pending_activate.pop(term.session_name(tt), None)
                        if chat:
                            with lock:
                                state['active'][str(chat)] = f'live:{pid}'
                            persist()
                            tg.send_html(chat, f'🟢 <b>C{n}</b> connected and active. Just type to chat; '
                                               f'/screen for the terminal.')
                elif not pid:
                    continue
                elif t == 'reply':
                    chat = safe_chat(m.get('chat_id'))
                    if not chat:
                        answer(m, ok=False, error='no paired Telegram user'); continue
                    ids, err = [], None
                    kw = {}
                    if str(m.get('reply_to') or '').isdigit():
                        kw['reply_to_message_id'] = int(m['reply_to'])
                    if (m.get('text') or '').strip():
                        ids = smart_send(chat, m['text'], footer=status_footer(live_sid(pid), short_label(pid)),
                                         mode=m.get('format'), **kw)
                        if not ids:
                            err = 'Telegram rejected the message'
                    if m.get('file_path'):
                        fid, ferr = send_file(chat, m['file_path'])
                        if fid:
                            ids.append(fid)
                        else:
                            err = (err + '; ' if err else '') + f'file not sent: {ferr}'
                    answer(m, ok=bool(ids) and not err, message_id=ids[0] if ids else None, error=err)
                elif t == 'edit':
                    chat = safe_chat(m.get('chat_id'))
                    try:
                        ok, err = tg.edit(chat, int(m.get('message_id')), m.get('text') or '')
                    except (TypeError, ValueError):
                        ok, err = False, 'bad message_id'
                    answer(m, ok=ok, error=err)
                elif t == 'react':
                    chat = safe_chat(m.get('chat_id'))
                    e = (m.get('emoji') or '').strip()
                    r = tg.call('setMessageReaction', chat_id=chat, message_id=m.get('message_id'),
                                reaction=[{'type': 'emoji', 'emoji': e}] if e else [])
                    answer(m, ok=bool(r.get('ok')), error=r.get('description'))
                elif t == 'permission_request':
                    chat = owner_chat()
                    if not chat:
                        continue
                    tok = secrets.token_hex(4)
                    live_perm[tok] = (pid, m.get('request_id'))
                    rows = [[{'text': '✅ Allow', 'callback_data': f'c:{tok}:y'},
                             {'text': '❌ Deny', 'callback_data': f'c:{tok}:n'}]]
                    if live_conns[pid].get('t'):
                        rows[0].append({'text': '🖥', 'callback_data': f'S:{pid}'})
                    body = (m.get('description') or '').strip()
                    prev = (m.get('input_preview') or '').strip()
                    lbl = live_label(pid)
                    tg.send(chat, f'🔐 **{lbl} wants to use {m.get("tool_name")}**\n' + (body + '\n' if body else '')
                            + (f'```\n{prev}\n```' if prev else ''), reply_markup={'inline_keyboard': rows})
    except OSError:
        pass
    finally:
        if pid and live_conns.get(pid, {}).get('conn') is conn:
            live_conns.pop(pid, None)
            for c, p in list(typing_to.items()):
                if p == pid:
                    typing_to.pop(c, None)
            log('live session disconnected', pid)
        try:
            conn.close()
        except OSError:
            pass


def chan_server():
    try:
        os.unlink(CHAN_SOCK)
    except FileNotFoundError:
        pass
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(CHAN_SOCK)
    os.chmod(CHAN_SOCK, 0o600)
    srv.listen(32)
    while True:
        conn, _ = srv.accept()
        threading.Thread(target=handle_live, args=(conn,), daemon=True).start()


# ---------------- remote screen ----------------
screens = {}          # token -> {'t','label','chat','mid','live_until','last','thread'}
KEYMAP = {'esc': ['Escape'], 'up': ['Up'], 'dn': ['Down'], 'ent': ['Enter'], 'tab': ['Tab'], 'btab': ['BTab'],
          'cc': ['C-c'], '1': ['1'], '2': ['2'], '3': ['3'], 'bs': ['BSpace']}


def screen_kb(tok):
    s = screens[tok]
    live = time.time() < s['live_until']
    typing = s.get('pid') and typing_to.get(s['chat']) == s['pid']
    b = lambda text, k: {'text': text, 'callback_data': f's:{tok}:{k}'}  # noqa: E731
    rows = [[b('⎋ Esc', 'esc'), b('↑', 'up'), b('↓', 'dn'), b('⏎ Enter', 'ent')],
            [b('1', '1'), b('2', '2'), b('3', '3'), b('⇥', 'tab'), b('⇧⇥', 'btab'), b('⌫', 'bs'), b('^C', 'cc')],
            [b('🔄', 'ref'), b('⏸' if live else '▶️', 'live')]
            + ([b('⌨️✓' if typing else '⌨️', 'kb')] if s.get('pid') else [])
            + [b('📸', 'shot'), b('✖', 'x')]]
    return {'inline_keyboard': rows}


def screen_html(tok):
    s = screens[tok]
    text = term.capture(s['t'])
    if text is None:
        return None
    live = time.time() < s['live_until']
    head = f'🖥 <b>{esc(s["label"])}</b> · {time.strftime("%H:%M:%S")}' + (' · 🔴 live' if live else '')
    return head + '\n<pre>' + esc(text or ' ') + '</pre>'


def screen_refresh(tok, force=False):
    s = screens.get(tok)
    if not s:
        return False
    html = screen_html(tok)
    if html is None:
        tg.edit_html(s['chat'], s['mid'], f'🖥 <b>{esc(s["label"])}</b> — session has ended')
        screens.pop(tok, None)
        return False
    body = html.split('\n', 1)[1]
    if force or body != s.get('last'):
        s['last'] = body
        tg.edit_html(s['chat'], s['mid'], html, reply_markup=screen_kb(tok))
    return True


def screen_live(tok, seconds):
    s = screens.get(tok)
    if not s:
        return
    s['live_until'] = max(s['live_until'], time.time() + seconds)
    if s.get('thread') and s['thread'].is_alive():
        return

    def loop():
        while tok in screens and time.time() < screens[tok]['live_until']:
            if not screen_refresh(tok):
                return
            time.sleep(1.5)
        if tok in screens:
            screen_refresh(tok, force=True)      # drop the 🔴 live marker
    s['thread'] = threading.Thread(target=loop, daemon=True)
    s['thread'].start()


def open_screen(chat, t, label, pid=None):
    tok = secrets.token_hex(3)
    screens[tok] = {'t': t, 'label': label, 'chat': chat, 'mid': None, 'live_until': time.time() + 120,
                    'last': None, 'pid': pid}
    html = screen_html(tok)
    if html is None:
        screens.pop(tok, None)
        tg.send(chat, '⚠️ Could not read that terminal (tmux session gone?)')
        return
    screens[tok]['mid'] = tg.send_html(chat, html, reply_markup=screen_kb(tok), disable_notification='true')
    screens[tok]['last'] = html.split('\n', 1)[1]
    for old in [k for k, v in screens.items() if v['chat'] == chat and k != tok and v.get('pid') == pid]:
        o = screens.pop(old)
        tg.call('editMessageReplyMarkup', chat_id=chat, message_id=o['mid'], reply_markup={'inline_keyboard': []})
    screen_live(tok, 120)


def live_target(chat, token=''):
    """-> (pid, tmux target|None) for 'C2' or the active live session."""
    if token:
        m = re.fullmatch(r'[Cc]?(\d+)', token)
        pid = live_by_n(int(m.group(1))) if m else None
    else:
        a = state['active'].get(str(chat), '')
        pid = a[5:] if a.startswith('live:') else None
    if not pid or pid not in live_conns:
        return None, None
    return pid, live_conns[pid].get('t')


# ---------------- commands ----------------
HELP = """**Claude Code on Telegram**

**Live sessions** (full terminal; start on the Mac with `ct` — short for `ctg run` — or here with /new)
/new `name [folder]` — start a new Claude Code session
/sessions — everything running · /use `C2` — switch
/screen — live terminal with a keypad (answer dialogs, menus)
/type — plain messages get typed into the terminal prompt (again to switch back to chat)
/esc — interrupt Claude (like pressing Esc)
/keys `Down Enter` — press any keys
Any other `/command` (`/compact`, `/model`, `/clear`, `/context`…) runs in the terminal. `//help` forces one.
/attach `3` — reopen a closed session (from /local) live
/kill — end the active live session
`@C2 message` — send to a session without switching

**Images** (rendered on the Mac, no extra tokens)
/shot — the terminal as an image · /mac `[2|file]` — screenshot of the Mac screen
/images `auto|text|image` — auto turns wide tables and long documents into images (📝 Text button keeps the text)
/footer `on|full|off` — status bar under messages (compact: model · ctx · 5h usage; full adds branch, effort, week, reset, mode)

**Feed**: /mirror `on|all|off` — on = sessions you use from here

**Headless sessions**: /bot `name [folder]`, /mode `ask|auto|full`, /cwd, /model, /stop, /reset, /rename, /delete

**Files**: send photos/files (saved to the bridge inbox, path passed to Claude) · /get `path`"""

LIVE_OWN = {'start', 'help', 'sessions', 'use', 'new', 'bot', 'local', 'attach', 'get', 'tools', 'mirror', 'screen',
            'type', 'kb', 'esc', 'keys', 'kill', 'stop', 'pair', 'status', 'shot', 'mac', 'images', 'footer'}


def expand(path, base):
    p = os.path.expanduser(path.strip().strip('"'))
    if not os.path.isabs(p):
        p = os.path.join(base, p)
    return os.path.realpath(p)


def active(chat):
    with lock:
        name = state['active'].get(str(chat)) or 'main'
        if name.startswith('live:'):
            if name[5:] in live_conns:
                return name
            name = 'main'
        if name not in state['sessions']:
            name = next(iter(state['sessions']))
        return name


def spawn_live(chat, name, cwd, args=(), note=''):
    if not os.path.isdir(cwd):
        tg.send(chat, f'Not a folder: {cwd}'); return
    tname, err = term.spawn(name, cwd, args)
    if not tname:
        tg.send(chat, f'⚠️ Could not start tmux session: {err}'); return
    pending_activate[tname] = chat
    tg.send(chat, f'🚀 Starting **{tname}** in `{cwd}`…{note}\nOn the Mac: `ctg open {tname}` opens it.')

    def show():
        time.sleep(4)
        t = term.own_target(tname)
        if term.alive(t):
            open_screen(chat, t, tname)
    threading.Thread(target=show, daemon=True).start()


def sessions_view(chat):
    name = active(chat)
    lines, kb = [], []
    pids = live_list()
    if pids:
        lines.append('💻 **Live sessions**')
        for pid in pids:
            c = live_conns[pid]
            st = registry(pid).get('status', '?')
            mark = '▶' if name == f'live:{pid}' else '•'
            icon = {'busy': '⚙️', 'idle': '💤'}.get(st, '•')
            lines.append(f"{mark} **C{c['n']}** {live_label(pid)} {icon}{'' if c.get('t') else ' (chat only)'}\n"
                         f"    `{c['info'].get('cwd', '').replace(str(HOME), '~')}`")
            row = [{'text': f"▶ C{c['n']}", 'callback_data': f'u:{pid}'}]
            if c.get('t'):
                row.append({'text': f"🖥 C{c['n']}", 'callback_data': f'S:{pid}'})
            kb.append(row)
        lines.append('')
    lines.append('🤖 **Headless sessions**')
    for n, s in state['sessions'].items():
        mark = '▶' if n == name else '•'
        lines.append(f"{mark} {n} — {s.get('mode', 'ask')} — {'working' if n in running else 'idle'}\n"
                     f"    `{s.get('cwd', '').replace(str(HOME), '~')}`")
    connected = {live_conns[p]['info'].get('session_id') for p in pids}
    others = [x for x in live_sessions() if x['id'] not in connected]
    state['_last_live'] = others
    if others:
        lines.append('\n**Open on the Mac, not connected** (started without `ct`):')
        for i, x in enumerate(others, 1):
            lines.append(f"L{i}. {x['title'] or x['name']} ({x['status']})\n    `{x['cwd'].replace(str(HOME), '~')}`")
        lines.append('`/attach L1` continues a copy of one live here')
    tg.send(chat, '\n'.join(lines), reply_markup={'inline_keyboard': kb} if kb else None)


def handle_command(chat, text):
    parts = text.split(maxsplit=2)
    cmd = parts[0].split('@')[0].lower().lstrip('/')
    a1 = parts[1] if len(parts) > 1 else ''
    rest = text.split(maxsplit=1)[1] if len(parts) > 1 else ''
    name = active(chat)
    S = state['sessions']
    is_live = name.startswith('live:')

    if text.startswith('//'):                              # force into the terminal
        pid, t = live_target(chat)
        if not t:
            tg.send(chat, 'No active live session with a terminal. /sessions'); return
        term.type_text(t, text[1:])
        note_typed(pid, text[1:])
        tg.send(chat, f'⌨️ `{text[1:][:60]}` → C{live_conns[pid]["n"]}', disable_notification='true')
        return
    if is_live and cmd not in LIVE_OWN:                   # Claude Code's own slash commands
        pid, t = live_target(chat)
        if not t:
            tg.send(chat, 'That session runs without tmux, so slash commands can\'t reach it. Restart it with `ct`.'); return
        term.type_text(t, text)
        note_typed(pid, text)
        tg.send(chat, f'⌨️ `{text[:60]}` → C{live_conns[pid]["n"]}', disable_notification='true')
        threading.Thread(target=lambda: (time.sleep(1.2), open_screen(chat, t, live_label(pid), pid)), daemon=True).start()
        return

    if cmd in ('start', 'help'):
        tg.send(chat, HELP)
    elif cmd == 'sessions':
        sessions_view(chat)
    elif cmd == 'new':
        if not a1:
            tg.send(chat, 'Usage: /new `name [folder]` (folder defaults to ' + cfg['default_cwd'] + ')'); return
        cwd = expand(parts[2], cfg['default_cwd']) if len(parts) > 2 else cfg['default_cwd']
        spawn_live(chat, a1, cwd)
    elif cmd == 'bot':
        if not a1 or a1 in S:
            tg.send(chat, 'Usage: /bot `name [folder]` (new headless session; name must be new)'); return
        cwd = expand(parts[2], cfg['default_cwd']) if len(parts) > 2 else cfg['default_cwd']
        with lock:
            S[a1] = {'cwd': cwd, 'session_id': None, 'mode': cfg['default_mode'], 'model': None, 'always_allow': []}
            state['active'][str(chat)] = a1
        persist(); tg.send(chat, f'✅ Headless session "{a1}" in `{cwd}` (now active)')
    elif cmd == 'use':
        pid, _ = live_target(chat, a1) if re.fullmatch(r'[Cc]\d+', a1 or '') else (None, None)
        if pid:
            with lock:
                state['active'][str(chat)] = f'live:{pid}'
            persist(); tg.send(chat, f'▶ Active: 💻 **C{live_conns[pid]["n"]}** {live_label(pid)}'); return
        if a1 not in S:
            tg.send(chat, f'No session "{a1}". /sessions'); return
        with lock:
            state['active'][str(chat)] = a1
        persist(); tg.send(chat, f'▶ Active headless session: {a1} (`{S[a1]["cwd"]}`)')
    elif cmd == 'screen':
        pid, t = live_target(chat, a1)
        if not t:
            tg.send(chat, 'No live session with a terminal. Start one with /new or `ct` on the Mac.'); return
        open_screen(chat, t, live_label(pid), pid)
    elif cmd in ('type', 'kb'):
        pid, t = live_target(chat, a1)
        if typing_to.get(chat) and not a1:
            typing_to.pop(chat, None)
            tg.send(chat, '💬 Back to chat mode: messages go to Claude as Telegram messages.'); return
        if not t:
            tg.send(chat, 'No live session with a terminal.'); return
        typing_to[chat] = pid
        tg.send(chat, f'⌨️ Typing mode on C{live_conns[pid]["n"]}: your messages are typed into the terminal prompt '
                      f'exactly as if you were at the Mac. /type again to switch back.')
    elif cmd in ('esc', 'stop') and is_live:
        pid, t = live_target(chat, a1)
        if not t:
            tg.send(chat, 'That session has no terminal access (start it with `ct`).'); return
        term.keys(t, 'Escape')
        tg.send(chat, '⏹ Esc sent', disable_notification='true')
    elif cmd == 'esc':
        tg.send(chat, 'No active live session. For headless sessions use /stop.')
    elif cmd == 'keys':
        pid, t = live_target(chat)
        if not t or not a1:
            tg.send(chat, 'Usage: /keys `Down Down Enter` (tmux key names: Up Down Left Right Enter Escape Tab BTab '
                          'C-c C-o Space BSpace PageUp …) on the active live session'); return
        term.keys(t, *rest.split())
        threading.Thread(target=lambda: (time.sleep(0.6), open_screen(chat, t, live_label(pid), pid)), daemon=True).start()
    elif cmd == 'kill':
        pid, t = live_target(chat, a1)
        if not t:
            tg.send(chat, 'No live session with a terminal to end.'); return
        tg.send(chat, f'End **C{live_conns[pid]["n"]}** {live_label(pid)}? (its conversation can be reopened with /attach)',
                reply_markup={'inline_keyboard': [[{'text': '⏻ End session', 'callback_data': f'k:{pid}'},
                                                   {'text': 'Cancel', 'callback_data': 'noop'}]]})
    elif cmd == 'shot':
        pid, t = live_target(chat, a1)
        if not t:
            tg.send(chat, 'No live session with a terminal. /sessions'); return
        send_terminal_shot(chat, t, live_label(pid), pid)
    elif cmd == 'mac':
        send_mac_screenshot(chat, a1)
    elif cmd == 'images':
        if a1 not in ('auto', 'text', 'image'):
            tg.send(chat, f'Images: **{cfg["images"]}**. /images `auto` (wide tables + long docs) · `text` · `image` (always)'); return
        cfg['images'] = a1; save(CONFIG, cfg); tg.send(chat, f'Images → {a1}')
    elif cmd == 'footer':
        if a1 not in ('on', 'full', 'off'):
            pid, _ = live_target(chat)
            f = status_footer(live_sid(pid), short_label(pid)) if pid else None
            tg.send(chat, f'Footer: **{cfg["footer"]}**. /footer `on` (compact) · `full` · `off`',
                    footer_html=foot_html(f)); return
        cfg['footer'] = a1; save(CONFIG, cfg); _foot_cache.clear(); tg.send(chat, f'Footer → {a1}')
    elif cmd == 'mirror':
        if a1 not in ('on', 'all', 'off'):
            tg.send(chat, f'Feed is **{cfg["mirror"]}**. /mirror `on` (sessions you use from here) · `all` · `off`'); return
        cfg['mirror'] = a1; save(CONFIG, cfg)
        tg.send(chat, f'Feed → {a1}')
    elif cmd == 'local':
        items = local_sessions()
        state['_last_local'] = items
        tg.send(chat, '**Recent closed sessions**\n\n' + '\n'.join(
            f"{i}. {it['title']}\n    {it['time']} — `{it['cwd'].replace(str(HOME), '~')}`" for i, it in enumerate(items, 1))
            + '\n\n/attach `<number>` reopens one live.')
    elif cmd == 'attach':
        try:
            if a1.upper().startswith('L'):
                it = (state.get('_last_live') or live_sessions())[int(a1[1:]) - 1]
                args, note = ['--resume', it['id'], '--fork-session'], '\n(It is open on the Mac, so this is a copy.)'
            else:
                it = (state.get('_last_local') or local_sessions())[int(a1) - 1]
                args, note = ['--resume', it['id']], ''
        except Exception:
            tg.send(chat, 'Usage: /attach `<number>` (closed, see /local) or /attach `L<number>` (open, see /sessions)'); return
        nm = parts[2] if len(parts) > 2 else re.sub(r'\W+', '-', os.path.basename(it['cwd']) or 'claude')[:20]
        spawn_live(chat, nm, it['cwd'], args, note)
    elif cmd == 'get':
        base = live_conns[name[5:]]['info'].get('cwd', str(HOME)) if is_live else S[name]['cwd']
        p = expand(rest, base)
        fid, err = send_file(chat, p)
        if not fid:
            tg.send(chat, f'⚠️ {err}')
    elif cmd == 'tools':
        cfg['show_tools'] = (a1 != 'off'); save(CONFIG, cfg)
        tg.send(chat, f'headless tool activity {"shown" if cfg["show_tools"] else "hidden"}')
    elif cmd == 'status':
        r = [f'{n}: working' for n in running]
        r += [f'C{c["n"]} {live_label(p)}: {registry(p).get("status", "?")}' for p, c in live_conns.items()]
        tg.send(chat, '\n'.join(r or ['nothing running']) + f'\nactive: {name}')
    # ---- headless-session commands ----
    elif cmd == 'mode':
        if a1 not in ('ask', 'auto', 'full'):
            tg.send(chat, f'[{name}] mode is {S[name].get("mode")}. Use /mode ask|auto|full'); return
        with lock:
            S[name]['mode'] = a1
        persist()
        note = {'ask': 'I will ask you with buttons before risky actions.',
                'auto': "Claude Code's auto mode decides; anything it won't auto-approve comes to you.",
                'full': '⚠️ No permission checks — Claude can do anything on the Mac in this session.'}[a1]
        tg.send(chat, f'[{name}] mode → {a1}. {note}')
    elif cmd == 'cwd':
        if not a1:
            tg.send(chat, f'[{name}] folder: `{S[name]["cwd"]}`'); return
        p = expand(rest, S[name]['cwd'])
        if not os.path.isdir(p):
            tg.send(chat, f'Not a folder: {p}'); return
        with lock:
            S[name]['cwd'] = p
        persist(); tg.send(chat, f'[{name}] folder → `{p}`')
    elif cmd == 'model':
        with lock:
            S[name]['model'] = None if a1 in ('', 'default') else a1
        persist(); tg.send(chat, f'[{name}] model → {S[name]["model"] or "default"}')
    elif cmd == 'stop':
        p = running.get(name)
        with lock:
            queues.pop(name, None)
        if p:
            p.terminate(); tg.send(chat, f'⏹ [{name}] stopped')
        else:
            tg.send(chat, f'[{name}] nothing running')
    elif cmd == 'reset':
        with lock:
            S[name]['session_id'] = None; S[name]['always_allow'] = []
        persist(); tg.send(chat, f'🆕 [{name}] fresh conversation')
    elif cmd == 'rename':
        if len(parts) < 3 or a1 not in S or parts[2] in S:
            tg.send(chat, 'Usage: /rename <old> <new>'); return
        with lock:
            S[parts[2]] = S.pop(a1)
            for k, v in list(state['active'].items()):
                if v == a1:
                    state['active'][k] = parts[2]
        persist(); tg.send(chat, f'✅ {a1} → {parts[2]}')
    elif cmd == 'delete':
        if a1 not in S or len(S) == 1:
            tg.send(chat, 'Usage: /delete <name> (cannot delete the last headless session)'); return
        with lock:
            S.pop(a1)
            for k, v in list(state['active'].items()):
                if v == a1:
                    state['active'][k] = next(iter(S))
        persist(); tg.send(chat, f'🗑 removed "{a1}" from the bridge (the conversation history stays on the Mac)')
    else:
        tg.send(chat, 'Unknown command. /help')


# ---------------- incoming messages ----------------
def safe_name(fname, fallback):
    n = os.path.basename((fname or '').replace('\\', '/')).strip().lstrip('.')
    n = re.sub(r'[\x00-\x1f/:]', '_', n)[:120]
    return n or fallback


def download_file(file_id, fname):
    r = tg.call('getFile', file_id=file_id)
    if not r.get('ok'):
        raise RuntimeError(r.get('description') or 'getFile failed')
    fp = r['result']['file_path']
    d = INBOX / time.strftime('%Y-%m-%d')
    d.mkdir(parents=True, exist_ok=True)
    name = safe_name(fname, os.path.basename(fp))
    dest, stem, ext, i = d / name, Path(name).stem, Path(name).suffix, 2
    while dest.exists():
        dest = d / f'{stem}-{i}{ext}'; i += 1
    with urllib.request.urlopen(tg.file_url(fp), timeout=300) as resp:
        dest.write_bytes(resp.read())
    os.chmod(dest, 0o600)
    return str(dest)


def media(msg):
    if msg.get('photo'):
        return msg['photo'][-1]['file_id'], f'photo_{msg["message_id"]}.jpg'
    for k in ('document', 'voice', 'video', 'audio', 'video_note'):
        if msg.get(k):
            o = msg[k]
            ext = {'voice': '.ogg', 'video_note': '.mp4'}.get(k, '')
            return o['file_id'], o.get('file_name') or f'{k}_{msg["message_id"]}{ext}'
    return None, None


def handle_message(msg, edited=False):
    global pairing_code
    chat = msg['chat']['id']
    uid = msg.get('from', {}).get('id')
    text = (msg.get('text') or msg.get('caption') or '').strip()
    if uid not in cfg['allowed_user_ids']:
        if pairing_code and text.startswith('/pair') and text.split()[-1] == pairing_code:
            cfg['allowed_user_ids'].append(uid); save(CONFIG, cfg)
            pairing_code = None
            try:
                (BASE / 'PAIRING_CODE.txt').unlink()
            except FileNotFoundError:
                pass
            log('paired user', uid)
            tg.send(chat, '✅ Paired. Only you can use this bot now.\n\n' + HELP)
        else:
            log('ignored message from unknown user', uid)
        return
    if msg.get('chat', {}).get('type') != 'private':
        return
    fid, fname = media(msg)
    if text.startswith('/') and not fid:
        if not edited:
            handle_command(chat, text)
        return
    name = active(chat)
    m = re.match(r'^@([Cc]?\d+|[\w.-]+)\s+(.*)$', text, re.S)
    if m:
        pid, _ = live_target(chat, m.group(1)) if re.fullmatch(r'[Cc]?\d+', m.group(1)) else (None, None)
        if pid:
            name, text = f'live:{pid}', m.group(2)
        elif m.group(1) in state['sessions']:
            name, text = m.group(1), m.group(2)
    fpath = None
    if fid:
        try:
            fpath = download_file(fid, fname)
        except Exception as e:
            tg.send(chat, f'Could not download the file: {e}'); return
    if name.startswith('live:'):
        pid = name[5:]
        t = live_conns.get(pid, {}).get('t')
        if typing_to.get(chat) == pid and t and not edited and not m:
            line = text + (f' {fpath}' if fpath else '')
            if line.strip():
                term.type_text(t, line)
                note_typed(pid, line)
                tg.call('setMessageReaction', chat_id=chat, message_id=msg['message_id'],
                        reaction=[{'type': 'emoji', 'emoji': '✍'}])
            return
        if not text and not fpath:
            return
        if not to_live(pid, {'type': 'message', 'chat_id': chat, 'message_id': msg['message_id'], 'edited': edited,
                             'text': text or '(file attached)', 'file': fpath}):
            tg.send(chat, '⚠️ That live session is no longer connected. /sessions')
        return
    if fpath:
        text = (text + '\n\n' if text else '') + f'[The user sent a file from Telegram, saved at: {fpath}]'
    if not text:
        return
    if edited:
        text = f'[I edited my previous Telegram message; the corrected version is:]\n{text}'
    submit(chat, name, text)


chat_queues = {}


def enqueue(msg, edited):
    """Messages from one chat are handled strictly in order."""
    chat = msg.get('chat', {}).get('id')
    with lock:
        q = chat_queues.get(chat)
        if q is None:
            q = chat_queues[chat] = queue.Queue()

            def run():
                while True:
                    m, e = q.get()
                    try:
                        handle_message(m, e)
                    except Exception:
                        log('message error', traceback.format_exc())
            threading.Thread(target=run, daemon=True).start()
    q.put((msg, edited))


def handle_callback(cq):
    uid = cq.get('from', {}).get('id')
    if uid not in cfg['allowed_user_ids']:
        return
    data = cq.get('data', '')
    chat = cq['message']['chat']['id']
    mid = cq['message']['message_id']
    ack = lambda text=None: tg.call('answerCallbackQuery', callback_query_id=cq['id'], text=text)  # noqa: E731
    done = lambda label: tg.call('editMessageReplyMarkup', chat_id=chat, message_id=mid,  # noqa: E731
                                 reply_markup={'inline_keyboard': [[{'text': label, 'callback_data': 'noop'}]]})

    m = re.match(r'^s:(\w+):(\w+)$', data)               # screen keypad
    if m:
        tok, k = m.groups()
        s = screens.get(tok)
        if not s:
            ack('This screen has expired — /screen'); return
        if k == 'x':
            ack(); screens.pop(tok, None)
            tg.call('editMessageReplyMarkup', chat_id=chat, message_id=mid, reply_markup={'inline_keyboard': []}); return
        if k == 'ref':
            ack(); screen_refresh(tok, force=True); screen_live(tok, 30); return
        if k == 'shot':
            ack('Rendering…'); send_terminal_shot(chat, s['t'], s['label'], s.get('pid')); return
        if k == 'live':
            ack()
            if time.time() < s['live_until']:
                s['live_until'] = 0; time.sleep(0.1); screen_refresh(tok, force=True)
            else:
                screen_live(tok, 300)
            return
        if k == 'kb':
            if typing_to.get(chat) == s['pid']:
                typing_to.pop(chat, None); ack('Chat mode')
            else:
                typing_to[chat] = s['pid']; ack('Typing mode: your messages go into the terminal')
            screen_refresh(tok, force=True); return
        if k in KEYMAP:
            ack()
            term.keys(s['t'], *KEYMAP[k])
            time.sleep(0.35)
            screen_refresh(tok); screen_live(tok, 45)
            return
        ack(); return
    m = re.match(r'^t:(\w+)$', data)                       # image -> text version
    if m:
        md = text_store.get(m.group(1))
        ack(None if md else 'No longer available')
        if md:
            tg.send(chat, md)
        return
    m = re.match(r'^S:(\d+)$', data)                      # open screen
    if m:
        ack()
        pid = m.group(1)
        if pid in live_conns and live_conns[pid].get('t'):
            open_screen(chat, live_conns[pid]['t'], live_label(pid), pid)
        return
    m = re.match(r'^u:(\d+)$', data)                      # use live session
    if m:
        pid = m.group(1)
        if pid in live_conns:
            with lock:
                state['active'][str(chat)] = f'live:{pid}'
            persist(); ack(f'Active: C{live_conns[pid]["n"]}')
            tg.send(chat, f'▶ Active: 💻 **C{live_conns[pid]["n"]}** {live_label(pid)}', disable_notification='true')
        else:
            ack('That session is gone')
        return
    m = re.match(r'^k:(\d+)$', data)                      # end live session
    if m:
        pid = m.group(1)
        t = live_conns.get(pid, {}).get('t')
        if t:
            term.keys(t, 'Escape'); time.sleep(0.3); term.type_text(t, '/exit')
            ack('Ending…'); done('⏻ Ended')
        else:
            ack('That session is gone')
        return
    mc = re.match(r'^c:(\w+):([yn])$', data)              # live permission relay
    if mc and mc.group(1) in live_perm:
        pid, rid = live_perm.pop(mc.group(1))
        beh = 'allow' if mc.group(2) == 'y' else 'deny'
        to_live(pid, {'type': 'permission', 'request_id': rid, 'behavior': beh})
        label = '✅ Allowed' if beh == 'allow' else '❌ Denied'
        ack(label); done(label)
        return
    m = re.match(r'^p:(\w+):([yna])$', data)              # headless permission
    if m and m.group(1) in pending:
        rid, d = m.group(1), m.group(2)
        pend = pending[rid]
        pend['decision'] = d
        pend['event'].set()
        label = {'y': '✅ Allowed', 'n': '❌ Denied', 'a': f'✅ Always allowed {pend.get("key")}'}[d]
        ack(label); done(label)
        return
    ack('This request has expired' if data != 'noop' else None)
    if data == 'noop':
        tg.call('editMessageReplyMarkup', chat_id=chat, message_id=mid, reply_markup={'inline_keyboard': []})


def main():
    log('bridge starting')
    threading.Thread(target=perm_server, daemon=True).start()
    threading.Thread(target=chan_server, daemon=True).start()
    tg.call('setMyCommands', commands=[{'command': c, 'description': d} for c, d in [
        ('sessions', 'everything running'), ('screen', 'live terminal + keypad'), ('type', 'type into the terminal'),
        ('esc', 'interrupt Claude'), ('new', 'new session: /new name [folder]'), ('use', 'switch: /use C2'),
        ('compact', 'Claude Code /compact'), ('model', 'Claude Code /model'), ('context', 'Claude Code /context'),
        ('clear', 'Claude Code /clear'), ('local', 'closed sessions'), ('attach', 'reopen a session'),
        ('shot', 'terminal as an image'), ('mac', 'screenshot of the Mac'), ('images', 'auto|text|image'),
        ('footer', 'status footer on|off'),
        ('kill', 'end the live session'), ('mirror', 'activity feed on|all|off'), ('get', 'get a file'),
        ('help', 'all commands')]])
    offset = None
    while True:
        r = tg.call('getUpdates', http_timeout=70, offset=offset, timeout=50,
                    allowed_updates=['message', 'edited_message', 'callback_query'])
        if not r.get('ok'):
            log('getUpdates error', r.get('description')); time.sleep(5); continue
        for u in r['result']:
            offset = u['update_id'] + 1
            try:
                if 'message' in u:
                    enqueue(u['message'], False)
                elif 'edited_message' in u:
                    enqueue(u['edited_message'], True)
                elif 'callback_query' in u:
                    threading.Thread(target=handle_callback, args=(u['callback_query'],), daemon=True).start()
            except Exception:
                log('update error', traceback.format_exc())


if __name__ == '__main__':
    main()
