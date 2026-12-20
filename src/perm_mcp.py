#!/usr/bin/env python3
"""MCP stdio server used as Claude Code's --permission-prompt-tool.
Forwards each permission request to the bridge (unix socket) and waits for the user's
Telegram decision. If the bridge can't be reached, the request is denied."""
import json, os, socket, sys

SOCK = os.environ.get('BRIDGE_SOCK', '')
SESSION = os.environ.get('BRIDGE_SESSION', '')

def send(o):
    sys.stdout.write(json.dumps(o) + "\n"); sys.stdout.flush()

def ask_bridge(args):
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(3600)
        s.connect(SOCK)
        s.sendall((json.dumps({'session': SESSION, 'tool_name': args.get('tool_name'),
                               'input': args.get('input', {})}) + "\n").encode())
        buf = b''
        while not buf.endswith(b"\n"):
            chunk = s.recv(65536)
            if not chunk: break
            buf += chunk
        s.close()
        d = json.loads(buf.decode() or '{}')
    except Exception as e:
        d = {'behavior': 'deny', 'message': f'Telegram bridge unreachable: {e}'}
    if d.get('behavior') == 'allow':
        d.setdefault('updatedInput', args.get('input', {}))
    return d

for line in sys.stdin:
    try:
        m = json.loads(line)
    except Exception:
        continue
    mid, meth = m.get('id'), m.get('method')
    if meth == 'initialize':
        send({"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": m.get("params", {}).get("protocolVersion", "2024-11-05"),
            "capabilities": {"tools": {}}, "serverInfo": {"name": "tgperm", "version": "1.0"}}})
    elif meth == 'tools/list':
        send({"jsonrpc": "2.0", "id": mid, "result": {"tools": [{
            "name": "approve",
            "description": "Ask the owner on Telegram to approve or deny a tool call.",
            "inputSchema": {"type": "object", "properties": {
                "tool_name": {"type": "string"}, "input": {"type": "object"},
                "tool_use_id": {"type": "string"}}, "required": ["tool_name", "input"]}}]}})
    elif meth == 'tools/call':
        d = ask_bridge(m["params"].get("arguments", {}))
        send({"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": json.dumps(d)}]}})
    elif mid is not None:
        send({"jsonrpc": "2.0", "id": mid, "result": {}})
