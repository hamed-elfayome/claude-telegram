"""tmux control: read a Claude Code terminal screen and press keys in it."""
import os, re, subprocess, time

from paths import CLAUDE, CODE, STATE, TMUX, TMUX_SERVER

CONF = str(CODE / 'tmux.conf')
OWN = TMUX_SERVER          # tmux server (-L) used by `ctg run` and by sessions started from Telegram
CHANNEL_ARGS = ['--dangerously-load-development-channels', 'server:tgbridge']


def _run(sock, *args, timeout=10):
    base = [TMUX or 'tmux', '-S', sock] if sock else [TMUX or 'tmux', '-L', OWN]
    try:
        r = subprocess.run(base + list(args), capture_output=True, text=True, timeout=timeout)
        return r.returncode == 0, r.stdout, r.stderr.strip()
    except Exception as e:
        return False, '', str(e)


def from_env(tmux_env, pane):
    """TMUX env looks like '/private/tmp/tmux-501/tgbridge,1234,0'."""
    if not tmux_env or not pane:
        return None
    return {'sock': tmux_env.split(',')[0], 'target': pane}


def alive(t):
    ok, out, _ = _run(t['sock'], 'display-message', '-p', '-t', t['target'], '#{pane_id}')
    return ok and out.strip() != ''


def session_name(t):
    ok, out, _ = _run(t['sock'], 'display-message', '-p', '-t', t['target'], '#S')
    return out.strip() if ok else ''


PHONE_COLS = 44            # monospace columns that fit a phone-width Telegram <pre> without wrapping
_RULE = re.compile(r'[─━═╌┄]{8,}')
_BOXLINE = re.compile(r'^\s*[╭╰┌└][─━═]+[╮╯┐┘]\s*$')


def _phone_line(l, cols=PHONE_COLS):
    """Fit one terminal line to a phone: shrink long horizontal rules and box edges, and break
    status-bar style lines ('a | b | c') at their separators instead of mid-word."""
    if _BOXLINE.match(l) or (_RULE.search(l) and not _RULE.sub('', l).strip()):
        return ['─' * cols]
    l = _RULE.sub(lambda m: m.group(0)[0] * min(len(m.group(0)), cols), l)
    if len(l) <= cols or ' | ' not in l:
        return [l]
    out, cur = [], ''
    for part in l.split(' | '):
        cand = part if not cur else cur + ' | ' + part
        if cur and len(cand) > cols:
            out.append(cur)
            cur = '  ' + part.strip()
        else:
            cur = cand
    return out + [cur]


def capture(t, max_chars=3600, phone=True):
    ok, out, err = _run(t['sock'], 'capture-pane', '-p', '-t', t['target'])
    if not ok:
        return None
    lines = [l.rstrip() for l in out.split('\n')]
    if phone:
        fitted = []
        for l in lines:
            for p in _phone_line(l):
                if p.startswith('─' * 8) and fitted and fitted[-1] == p:
                    continue        # one divider is enough
                fitted.append(p)
        lines = fitted
    while lines and not lines[-1]:
        lines.pop()
    # drop the long runs of blank lines Claude Code leaves above its prompt
    squeezed, blank = [], 0
    for l in lines:
        blank = blank + 1 if not l else 0
        if blank <= 1:
            squeezed.append(l)
    text = '\n'.join(squeezed)
    if len(text) > max_chars:
        text = '…\n' + text[-max_chars:].split('\n', 1)[-1]
    return text


def keys(t, *names):
    return _run(t['sock'], 'send-keys', '-t', t['target'], *names)[0]


def type_text(t, text, enter=True):
    """Type text as real keystrokes (so Claude sees a typed prompt, not a paste). Line breaks use
    Claude Code's backslash+Enter newline; very long text falls back to a bracketed paste."""
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    if len(text) > 2000:
        ok = _run(t['sock'], 'set-buffer', '-b', 'tgbridge-in', '--', text)[0]
        ok = ok and _run(t['sock'], 'paste-buffer', '-p', '-d', '-b', 'tgbridge-in', '-t', t['target'])[0]
    else:
        ok = True
        lines = text.split('\n')
        for i, line in enumerate(lines):
            if line:
                ok = ok and _run(t['sock'], 'send-keys', '-t', t['target'], '-l', '--', line)[0]
            if i < len(lines) - 1:
                ok = ok and _run(t['sock'], 'send-keys', '-t', t['target'], '-l', '--', '\\')[0]
                ok = ok and keys(t, 'Enter')
    if ok and enter:
        time.sleep(0.3)
        ok = keys(t, 'Enter')
    return ok


def spawn(name, cwd, extra_args=(), cols=70, rows=42):
    """Start an interactive, Telegram-connected Claude Code session in a detached tmux session."""
    name = re.sub(r'[^A-Za-z0-9_-]', '-', name)[:40] or 'claude'
    base = name
    i = 2
    while _run(None, 'has-session', '-t', '=' + name)[0]:
        name = f'{base}-{i}'; i += 1
    ok, _, err = _run(None, '-f', CONF, 'new-session', '-d', '-s', name, '-c', cwd, '-x', str(cols), '-y', str(rows),
                      '-e', 'TGBRIDGE_CHANNEL=1', '-e', f'CTG_HOME={STATE}', '--', CLAUDE or 'claude',
                      *CHANNEL_ARGS, *extra_args)
    return (name if ok else None), err


def own_target(name):
    return {'sock': None, 'target': '=' + name + ':'}


def capture_ansi(t):
    """Screen with colours (ANSI) and the pane width, for rendering as an image."""
    ok, out, _ = _run(t['sock'], 'capture-pane', '-e', '-p', '-t', t['target'])
    if not ok:
        return None, 80
    ok2, w, _ = _run(t['sock'], 'display-message', '-p', '-t', t['target'], '#{pane_width}')
    return out, int(w.strip()) if ok2 and w.strip().isdigit() else 80
