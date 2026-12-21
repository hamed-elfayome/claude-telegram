"""Git changes for the phone: scopes, unified-diff parsing, compact summaries. Standard library only.
All git calls use argv lists; user-supplied refs are validated (no leading '-')."""
import os, re, subprocess

SCOPES = {
    'work':   'Uncommitted changes',
    'branch': 'Branch vs base',
    'staged': 'Staged changes',
    'last':   'Last commit',
}


def git(cwd, *args, timeout=20):
    try:
        r = subprocess.run(['git', '-C', cwd, *args], capture_output=True, text=True, timeout=timeout,
                           env=dict(os.environ, GIT_PAGER='cat', GIT_TERMINAL_PROMPT='0', LC_ALL='C'))
        return r.returncode, r.stdout, r.stderr.strip()
    except Exception as e:
        return 1, '', str(e)


def safe_ref(ref):
    return bool(ref) and not ref.startswith('-') and re.fullmatch(r'[\w./@~^{}-]+', ref) is not None


def repo_info(cwd):
    rc, top, _ = git(cwd, 'rev-parse', '--show-toplevel')
    if rc != 0:
        return None
    top = top.strip()
    _, br, _ = git(top, 'rev-parse', '--abbrev-ref', 'HEAD')
    return {'root': top, 'name': os.path.basename(top), 'branch': br.strip() or 'HEAD', 'base': base_branch(top)}


def base_branch(root):
    rc, out, _ = git(root, 'symbolic-ref', '--quiet', '--short', 'refs/remotes/origin/HEAD')
    if rc == 0 and out.strip():
        return out.strip()
    for b in ('origin/main', 'origin/master', 'main', 'master', 'origin/develop', 'develop'):
        if git(root, 'rev-parse', '--verify', '--quiet', b)[0] == 0:
            return b
    return None


def scope_args(root, scope, base=None):
    """git diff arguments for a scope, or (None, reason)."""
    if scope == 'staged':
        return ['--cached'], None
    if scope == 'last':
        if git(root, 'rev-parse', '--verify', '--quiet', 'HEAD~1')[0] != 0:
            return None, 'no previous commit'
        return ['HEAD~1', 'HEAD'], None
    if scope == 'branch':
        base = base or base_branch(root)
        if not base or not safe_ref(base):
            return None, 'no base branch found'
        rc, mb, _ = git(root, 'merge-base', base, 'HEAD')
        if rc != 0:
            return None, f'no merge base with {base}'
        return [mb.strip()], None          # merge-base .. working tree (commits + uncommitted)
    if git(root, 'rev-parse', '--verify', '--quiet', 'HEAD')[0] != 0:
        return ['--cached'], None
    return ['HEAD'], None


SKIP_UNTRACKED = {'.csv', '.tsv', '.log', '.lock', '.map', '.min.js', '.sql'}
BINARY_EXT = {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.ico', '.pdf', '.zip', '.gz', '.mp4', '.mov', '.mp3', '.wav',
              '.dmg', '.app', '.a', '.o', '.so', '.dylib', '.woff', '.woff2', '.ttf', '.otf', '.sqlite', '.db', '.heic'}


def untracked(root):
    rc, out, _ = git(root, 'ls-files', '--others', '--exclude-standard', '-z')
    return [p for p in out.split('\0') if p] if rc == 0 else []


def synthetic_add(root, path, max_lines=400):
    """A unified diff for an untracked (new) file."""
    full = os.path.join(root, path)
    try:
        if os.path.getsize(full) > 512 * 1024:
            return None
        text = open(full, encoding='utf-8').read()
    except (OSError, UnicodeDecodeError):
        return None
    lines = text.split('\n')
    if lines and lines[-1] == '':
        lines.pop()
    shown = lines[:max_lines]
    body = '\n'.join('+' + l for l in shown)
    more = f'\n+… {len(lines) - max_lines} more lines' if len(lines) > max_lines else ''
    return (f'diff --git a/{path} b/{path}\nnew file mode 100644\n--- /dev/null\n+++ b/{path}\n'
            f'@@ -0,0 +1,{len(lines)} @@\n{body}{more}\n')


def collect(cwd, scope='work', base=None, context=3):
    """-> dict(repo, scope, label, files=[...], patch=str) or dict(error=...)."""
    info = repo_info(cwd)
    if not info:
        return {'error': 'not a git repository'}
    root = info['root']
    args, why = scope_args(root, scope, base)
    if args is None:
        return {'error': why, 'repo': info}
    rc, patch, err = git(root, 'diff', '--no-color', '--no-ext-diff', f'-U{context}', '-M', *args, timeout=60)
    if rc != 0:
        return {'error': err or 'git diff failed', 'repo': info}
    if scope == 'work':
        added = 0
        for p in untracked(root)[:400]:              # skip binaries (screenshots…) before capping
            if added >= 30:
                break
            if os.path.splitext(p)[1].lower() in BINARY_EXT | SKIP_UNTRACKED:
                continue
            extra = synthetic_add(root, p)
            if extra:
                patch += extra
                added += 1
    label = SCOPES.get(scope, scope)
    if scope == 'branch':
        label = f"{info['branch']} vs {(base or info['base'] or '?').replace('origin/', '')}"
    files = parse(patch)
    return {'repo': info, 'scope': scope, 'label': label, 'files': files, 'patch': patch}


# ---------------- parsing ----------------
HUNK = re.compile(r'^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$')


def parse(patch):
    """Unified diff -> [{path, old, status, add, dele, binary, hunks:[{header, old, new, ctx, lines:[(kind, oldno, newno, text)]}]}]"""
    files, cur, hunk = [], None, None
    o = n = 0
    for line in patch.split('\n'):
        if line.startswith('diff --git '):
            m = re.match(r'diff --git a/(.*) b/(.*)$', line)
            cur = {'path': m.group(2) if m else line[11:], 'old': m.group(1) if m else '', 'status': 'M',
                   'add': 0, 'dele': 0, 'binary': False, 'hunks': []}
            files.append(cur)
            hunk = None
            continue
        if cur is None:
            continue
        if hunk is None:
            if line.startswith('new file'):
                cur['status'] = 'A'
            elif line.startswith('deleted file'):
                cur['status'] = 'D'
            elif line.startswith('rename from'):
                cur['status'] = 'R'
            elif line.startswith('Binary files'):
                cur['binary'] = True
        m = HUNK.match(line)
        if m:
            o, n = int(m.group(1)), int(m.group(3))
            hunk = {'header': line, 'old': o, 'new': n, 'ctx': m.group(5).strip(), 'lines': []}
            cur['hunks'].append(hunk)
            continue
        if hunk is None:
            continue
        if line.startswith('+'):
            hunk['lines'].append(('+', None, n, line[1:])); n += 1; cur['add'] += 1
        elif line.startswith('-'):
            hunk['lines'].append(('-', o, None, line[1:])); o += 1; cur['dele'] += 1
        elif line.startswith(' '):
            hunk['lines'].append((' ', o, n, line[1:])); o += 1; n += 1
        elif line.startswith('\\'):
            continue
    return files


def from_structured_patch(path, sp):
    """Claude Code's Edit/Write toolUseResult.structuredPatch -> parse() file dict."""
    f = {'path': path, 'old': path, 'status': 'M', 'add': 0, 'dele': 0, 'binary': False, 'hunks': []}
    for h in sp or []:
        o, n = h.get('oldStart', 1), h.get('newStart', 1)
        hk = {'header': f"@@ -{o},{h.get('oldLines', 0)} +{n},{h.get('newLines', 0)} @@", 'old': o, 'new': n,
              'ctx': '', 'lines': []}
        for l in h.get('lines', []):
            k, t = (l[:1] or ' '), l[1:]
            if k == '+':
                hk['lines'].append(('+', None, n, t)); n += 1; f['add'] += 1
            elif k == '-':
                hk['lines'].append(('-', o, None, t)); o += 1; f['dele'] += 1
            else:
                hk['lines'].append((' ', o, n, t)); o += 1; n += 1
        f['hunks'].append(hk)
    return f


# ---------------- phone text ----------------
def left_trunc(s, w):
    """Shorten a path from the left at folder boundaries: '…/auth/session.ts'."""
    if len(s) <= w:
        return s
    parts = s.split('/')
    tail = parts[-1]
    for seg in reversed(parts[:-1]):
        if len(seg) + 1 + len(tail) + 2 > w:
            break
        tail = seg + '/' + tail
    out = '…/' + tail
    return out if len(out) <= w else '…' + s[-(w - 1):]


def stat_table(files, width=38, limit=12, start=0):
    """Aligned monospace table: 'M path        +12 −3' plus a total line (totals cover all files)."""
    rows = []
    if start:
        rows.append(f'  … {start} files above')
    for f in files[start:start + limit]:
        nums = (f"+{f['add']}" if f['add'] else '') + (f" −{f['dele']}" if f['dele'] else '')
        nums = 'bin' if f['binary'] else nums.strip() or '±0'
        room = width - 2 - len(nums) - 1
        rows.append(f"{f['status']} {left_trunc(f['path'], room).ljust(room)} {nums}")
    if len(files) > start + limit:
        rows.append(f'  … {len(files) - start - limit} more files')
    ta, td = sum(f['add'] for f in files), sum(f['dele'] for f in files)
    total = f'+{ta} −{td}'
    label = f"{len(files)} file{'s' if len(files) != 1 else ''}"
    rows.append('─' * width)
    rows.append(label + total.rjust(width - len(label)))
    return '\n'.join(rows)


def hunk_text(h, max_chars=3300):
    """A hunk as diff text for <pre><code class=language-diff>."""
    out, size = [h['header']], len(h['header'])
    for k, _, _, t in h['lines']:
        line = f'{k}{t}'
        if size + len(line) + 1 > max_chars:
            out.append(' … (more in the image or the .patch)')
            break
        out.append(line)
        size += len(line) + 1
    return '\n'.join(out)


def pages_for(f, max_chars=3300):
    """A file's diff as message-sized pages. Big hunks continue on the next page (nothing is dropped)."""
    pages, cur, size = [], [], 0

    def flush():
        nonlocal cur, size
        if cur:
            pages.append('\n'.join(cur))
        cur, size = [], 0
    for h in f['hunks']:
        if cur and size + len(h['header']) + 80 > max_chars:
            flush()
        cur.append(h['header']); size += len(h['header']) + 1
        for k, o, n, t in h['lines']:
            line = f'{k}{t}'
            if len(line) > 700:
                line = line[:700] + ' …'
            if size + len(line) + 1 > max_chars:
                flush()
                cont = f"@@ … continued from line {n or o} @@"
                cur.append(cont); size = len(cont) + 1
            cur.append(line); size += len(line) + 1
    flush()
    return pages or ['(no text changes)']


LANG = {'.py': 'python', '.js': 'javascript', '.ts': 'typescript', '.tsx': 'tsx', '.jsx': 'jsx', '.swift': 'swift',
        '.php': 'php', '.rb': 'ruby', '.go': 'go', '.rs': 'rust', '.java': 'java', '.kt': 'kotlin', '.c': 'c',
        '.h': 'c', '.cpp': 'cpp', '.cs': 'csharp', '.sh': 'bash', '.json': 'json', '.yml': 'yaml', '.yaml': 'yaml',
        '.toml': 'toml', '.md': 'markdown', '.html': 'html', '.css': 'css', '.sql': 'sql', '.vue': 'vue'}


def lang_of(path):
    return LANG.get(os.path.splitext(path)[1].lower(), '')
