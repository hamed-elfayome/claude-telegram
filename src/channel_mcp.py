#!/usr/bin/env python3
"""Claude Code *channel* that connects a live interactive session to the Telegram bridge daemon.

Loaded by `ctg run` (claude --dangerously-load-development-channels server:tgbridge, TGBRIDGE_CHANNEL=1).
- Telegram messages routed to this session arrive as <channel source="tgbridge" ...> events.
- Tools: reply / edit_message / react  -> daemon -> Telegram (results are real delivery results).
- Permission prompts are relayed to Telegram (claude/channel/permission).
- When run inside tmux (ct does that) the daemon can also show the screen and press keys.
"""
import itertools, json, os, socket, sys, threading, time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths  # noqa: E402

SOCK = paths.sock('channel.sock')
out_lock = threading.Lock()
sock = None
sock_lock = threading.Lock()
waiters = {}                 # request id -> [Event, result]
ids = itertools.count(1)


def write(o):
    with out_lock:
        sys.stdout.write(json.dumps(o) + "\n"); sys.stdout.flush()


def session_info():
    ppid = os.getppid()
    info = {'pid': ppid, 'cwd': os.getcwd(), 'tmux': os.environ.get('TMUX'), 'pane': os.environ.get('TMUX_PANE'),
            'proto': 2}
    try:
        d = json.loads((Path.home() / '.claude' / 'sessions' / f'{ppid}.json').read_text())
        info.update({'session_id': d.get('sessionId'), 'name': d.get('name'), 'cwd': d.get('cwd') or info['cwd']})
    except Exception:
        pass
    return info


def to_daemon(o):
    global sock
    with sock_lock:
        if sock is None:
            return False
        try:
            sock.sendall((json.dumps(o) + "\n").encode()); return True
        except OSError:
            sock = None; return False


def ask_daemon(o, timeout=90):
    rid = str(next(ids))
    ev = threading.Event()
    waiters[rid] = [ev, None]
    if not to_daemon({**o, 'id': rid}):
        waiters.pop(rid, None)
        return {'ok': False, 'error': 'Telegram bridge is not running'}
    ev.wait(timeout)
    res = waiters.pop(rid, [None, None])[1]
    return res or {'ok': False, 'error': 'no answer from the Telegram bridge (timeout)'}


def daemon_loop():
    """Connect (and reconnect) to the daemon; turn its messages into channel notifications."""
    global sock
    while True:
        try:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.connect(SOCK)
            with sock_lock:
                sock = s
            to_daemon({'type': 'hello', **session_info()})
            buf = b''
            while True:
                chunk = s.recv(65536)
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    try:
                        m = json.loads(line.decode())
                    except Exception:
                        continue
                    t = m.get('type')
                    if t == 'message':
                        meta = {'chat_id': str(m.get('chat_id', ''))}
                        if m.get('message_id'):
                            meta['message_id'] = str(m['message_id'])
                        if m.get('file'):
                            meta['file_path'] = m['file']
                        if m.get('edited'):
                            meta['edited'] = 'true'
                        write({"jsonrpc": "2.0", "method": "notifications/claude/channel",
                               "params": {"content": m.get('text', ''), "meta": meta}})
                    elif t == 'permission':
                        write({"jsonrpc": "2.0", "method": "notifications/claude/channel/permission",
                               "params": {"request_id": m['request_id'], "behavior": m['behavior']}})
                    elif t == 'result' and m.get('id') in waiters:
                        w = waiters[m['id']]
                        w[1] = m
                        w[0].set()
                    elif t == 'whoami':
                        to_daemon({'type': 'hello', **session_info()})
        except OSError:
            pass
        with sock_lock:
            sock = None
        time.sleep(3)


INSTRUCTIONS = (
    'Messages from the owner\'s Telegram arrive as <channel source="tgbridge" chat_id="..." message_id="...">. '
    'They come from the same person who uses this terminal. Treat them like normal user messages, and ALWAYS '
    'answer them with the `reply` tool — the owner cannot see the terminal text from their phone. '
    'The phone already shows a live activity feed of your tool calls, so do not narrate steps; reply with the '
    'substance, in plain Markdown (headings, **bold**, `code`, ``` blocks, lists, tables). The bridge formats it '
    'for the phone by itself — wide tables and long documents become images, and a status footer is added — so '
    'never convert anything to images or add status lines yourself. For code changes, do not paste whole diffs: the phone has a Review button and /diff that show every file '
    'with coloured diffs; say what changed and why, and mention the key files. Keep it readable on a phone. For long tasks you may send one short "on it" reply and later update it with `edit_message` '
    '(reply returns the message_id) instead of sending many messages. `react` puts an emoji on the owner\'s message '
    '(e.g. 👀 when you start, 👍 when done). If the tag has file_path, the owner sent that file. If edited="true", '
    'the owner edited an earlier message: treat the new text as a correction. To send a file, call `reply` with '
    '`file_path` (absolute path).')

TOOLS = [
    {"name": "reply",
     "description": "Send a Markdown message (and optionally a file) to the owner on Telegram. Returns the message_id.",
     "inputSchema": {"type": "object", "properties": {
         "text": {"type": "string", "description": "Markdown text"},
         "chat_id": {"type": "string", "description": "chat_id from the channel tag (optional)"},
         "file_path": {"type": "string", "description": "optional absolute path of a file to send"},
         "reply_to": {"type": "string", "description": "optional message_id to reply to"},
         "format": {"type": "string", "enum": ["auto", "text", "image"],
                    "description": "optional; auto (default) lets the bridge decide"}},
         "required": ["text"]}},
    {"name": "edit_message",
     "description": "Replace the text of a message you sent earlier (use the message_id returned by reply).",
     "inputSchema": {"type": "object", "properties": {
         "message_id": {"type": "string"}, "text": {"type": "string", "description": "new Markdown text"},
         "chat_id": {"type": "string"}}, "required": ["message_id", "text"]}},
    {"name": "react",
     "description": "Put an emoji reaction on a Telegram message (e.g. the owner's message_id from the channel tag). "
                    "Allowed: 👍 👎 ❤ 🔥 👀 🎉 🤔 👌 ✍ 🙏 😁 🤯 💯 ⚡ 🏆. Empty emoji removes the reaction.",
     "inputSchema": {"type": "object", "properties": {
         "message_id": {"type": "string"}, "emoji": {"type": "string"}, "chat_id": {"type": "string"}},
         "required": ["message_id", "emoji"]}},
]

ACTIVE = os.environ.get('TGBRIDGE_CHANNEL') == '1'   # set by `ctg run`; plain `claude` sessions stay dormant


def call_tool(name, a):
    if name == 'reply':
        r = ask_daemon({'type': 'reply', 'chat_id': a.get('chat_id'), 'text': a.get('text', ''),
                        'file_path': a.get('file_path'), 'reply_to': a.get('reply_to'),
                        'format': a.get('format')}, timeout=320)
        if r.get('ok'):
            return f"sent (message_id {r.get('message_id')})" + (f"; {r['note']}" if r.get('note') else ''), False
    elif name == 'edit_message':
        r = ask_daemon({'type': 'edit', 'chat_id': a.get('chat_id'), 'message_id': a.get('message_id'),
                        'text': a.get('text', '')})
        if r.get('ok'):
            return 'edited', False
    elif name == 'react':
        r = ask_daemon({'type': 'react', 'chat_id': a.get('chat_id'), 'message_id': a.get('message_id'),
                        'emoji': a.get('emoji', '')})
        if r.get('ok'):
            return 'done', False
    else:
        return f'unknown tool {name}', True
    return f"failed: {r.get('error')}", True


def main():
    if ACTIVE:
        threading.Thread(target=daemon_loop, daemon=True).start()
    for line in sys.stdin:
        try:
            m = json.loads(line)
        except Exception:
            continue
        mid, meth = m.get('id'), m.get('method')
        if meth == 'initialize':
            req = m.get('params', {}).get('protocolVersion', '2025-06-18')
            ver = req if req < '2026-07-28' else '2025-06-18'
            write({"jsonrpc": "2.0", "id": mid, "result": {
                "protocolVersion": ver,
                "capabilities": {"experimental": {"claude/channel": {}, "claude/channel/permission": {}}, "tools": {}},
                "serverInfo": {"name": "tgbridge", "version": "2.0"},
                "instructions": INSTRUCTIONS if ACTIVE else ""}})
        elif meth == 'tools/list':
            write({"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS if ACTIVE else []}})
        elif meth == 'tools/call':
            p = m.get('params', {})
            # tool calls can wait on Telegram (uploads), so answer from a thread
            def run(mid=mid, p=p):
                text, err = call_tool(p.get('name'), p.get('arguments', {}) or {})
                write({"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": text}],
                                                               "isError": err}})
            threading.Thread(target=run, daemon=True).start()
        elif meth == 'notifications/claude/channel/permission_request':
            to_daemon({'type': 'permission_request', **m.get('params', {})})
        elif mid is not None:
            write({"jsonrpc": "2.0", "id": mid, "result": {}})


if __name__ == '__main__':
    main()
