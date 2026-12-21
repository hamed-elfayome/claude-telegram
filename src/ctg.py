#!/usr/bin/env python3
"""ctg — Claude Code on Telegram.

  ctg setup              guided setup: bot token, pairing, background service, `ct` shortcut
  ctg run [--tmux] [claude args]  start Claude Code connected to Telegram (shortcut: ct)
  ctg open [name]        list / re-open sessions still running in the background
  ctg status | start | stop | restart | logs [-f]
  ctg pair               pair a (new) Telegram account
  ctg voice on|off       optional: transcribe Telegram voice notes on this Mac (~550 MB download)
  ctg doctor             check everything
  ctg uninstall [--purge]
  ctg version
"""
import getpass, json, os, platform, re, subprocess, sys, time, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths  # noqa: E402

VERSION = '1.0.0-beta.3'
STATE = paths.STATE
PLIST = paths.HOME / 'Library' / 'LaunchAgents' / f'{paths.LABEL}.plist'
DOMAIN = f'gui/{os.getuid()}'
CHANNEL_ARGS = ['--dangerously-load-development-channels', 'server:tgbridge']
RC_START, RC_END = '# >>> claude-telegram >>>', '# <<< claude-telegram <<<'

TTY = sys.stdout.isatty()
B, D, G, R, Y, X = (('\033[1m', '\033[2m', '\033[32m', '\033[31m', '\033[33m', '\033[0m') if TTY else ('',) * 6)


def say(msg=''):
    print(msg, flush=True)


def ok(msg):
    say(f'  {G}✓{X} {msg}')


def bad(msg, fix=''):
    say(f'  {R}✗{X} {msg}' + (f'\n    {D}→ {fix}{X}' if fix else ''))


def warn(msg, fix=''):
    say(f'  {Y}!{X} {msg}' + (f'\n    {D}→ {fix}{X}' if fix else ''))


def die(msg):
    say(f'{R}{msg}{X}')
    sys.exit(1)


def ask(prompt, default=''):
    try:
        v = input(f'{prompt}' + (f' [{default}]' if default else '') + ': ').strip()
    except EOFError:
        v = ''
    return v or default


def yes(prompt, default=True):
    v = ask(f'{prompt} ({"Y/n" if default else "y/N"})').lower()
    return default if not v else v.startswith('y')


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


# ---------------- pieces ----------------
def load_config():
    return paths.config()


def save_config(cfg):
    STATE.mkdir(parents=True, exist_ok=True)
    os.chmod(STATE, 0o700)
    p = STATE / 'config.json'
    tmp = p.with_suffix('.tmp')
    tmp.write_text(json.dumps(cfg, indent=2))
    os.chmod(tmp, 0o600)
    tmp.replace(p)


def get_token():
    r = run(['security', 'find-generic-password', '-s', paths.KEYCHAIN, '-a', 'bot', '-w'])
    return r.stdout.strip() if r.returncode == 0 else None


def store_token(tok):
    r = run(['security', 'add-generic-password', '-U', '-s', paths.KEYCHAIN, '-a', 'bot', '-w', tok,
             '-l', 'Claude Code Telegram bot'])
    return r.returncode == 0


def bot_info(tok):
    try:
        with urllib.request.urlopen(f'https://api.telegram.org/bot{tok}/getMe', timeout=15) as r:
            d = json.loads(r.read().decode())
        return d['result'] if d.get('ok') else None
    except Exception:
        return None


def mcp_registered():
    if not paths.CLAUDE:
        return False
    r = run([paths.CLAUDE, 'mcp', 'get', 'tgbridge'])
    return r.returncode == 0 and str(paths.CODE / 'channel_mcp.py') in r.stdout


def register_mcp():
    run([paths.CLAUDE, 'mcp', 'remove', 'tgbridge', '-s', 'user'])
    r = run([paths.CLAUDE, 'mcp', 'add', '-s', 'user', '-e', f'CTG_HOME={STATE}', 'tgbridge', '--',
             paths.PYTHON, '-I', str(paths.CODE / 'channel_mcp.py')])
    return r.returncode == 0, (r.stderr or r.stdout).strip()


def plist_xml():
    env = {'PATH': paths.run_path(), 'CTG_HOME': str(STATE), 'CTG_CODE': str(paths.CODE), 'CTG_PYTHON': paths.PYTHON}
    envx = ''.join(f'<key>{k}</key><string>{v}</string>' for k, v in env.items())
    log = STATE / 'bridge.out'
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>{paths.LABEL}</string>
  <key>ProgramArguments</key>
  <array><string>{paths.PYTHON}</string><string>-I</string><string>{paths.CODE / 'bridge.py'}</string></array>
  <key>WorkingDirectory</key><string>{STATE}</string>
  <key>EnvironmentVariables</key><dict>{envx}</dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>10</integer>
  <key>StandardOutPath</key><string>{log}</string>
  <key>StandardErrorPath</key><string>{log}</string>
</dict>
</plist>
'''


def service_state():
    r = run(['launchctl', 'print', f'{DOMAIN}/{paths.LABEL}'])
    if r.returncode != 0:
        return None, None
    st = re.search(r'^\s*state = (\S+)', r.stdout, re.M)
    pid = re.search(r'^\s*pid = (\d+)', r.stdout, re.M)
    return (st.group(1) if st else '?'), (pid.group(1) if pid else None)


def service_install():
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    STATE.mkdir(parents=True, exist_ok=True)
    run(['launchctl', 'bootout', f'{DOMAIN}/{paths.LABEL}'])
    PLIST.write_text(plist_xml())
    r = run(['launchctl', 'bootstrap', DOMAIN, str(PLIST)])
    return r.returncode == 0, r.stderr.strip()


def rc_file():
    shell = os.path.basename(os.environ.get('SHELL', 'zsh'))
    return paths.HOME / ('.zshrc' if shell == 'zsh' else '.bash_profile' if shell == 'bash' else '.profile')


def rc_installed():
    f = rc_file()
    return f.exists() and RC_START in f.read_text()


def rc_install():
    f = rc_file()
    text = f.read_text() if f.exists() else ''
    if RC_START in text:
        return f
    ctg = sys.argv[0] if os.path.isabs(sys.argv[0]) else os.path.abspath(sys.argv[0])
    launcher = 'ctg' if os.path.basename(ctg) == 'ctg' and run(['/bin/sh', '-c', 'command -v ctg']).stdout.strip() \
        else f'"{os.environ.get("CTG_SELF") or ctg}"'
    lines = [RC_START, '# Claude Code on Telegram — `ct` = `ctg run` (claude connected to your bot)']
    if launcher != 'ctg':
        lines.append(f'ctg() {{ {launcher} "$@"; }}')
    lines += ['ct() { ctg run "$@"; }', RC_END]
    f.write_text(text.rstrip('\n') + '\n\n' + '\n'.join(lines) + '\n')
    return f


def rc_remove():
    f = rc_file()
    if not f.exists():
        return
    text = f.read_text()
    new = re.sub(r'\n*' + re.escape(RC_START) + r'.*?' + re.escape(RC_END) + r'\n?', '\n', text, flags=re.S)
    if new != text:
        f.write_text(new)


def wait_for_pairing(bot_user, timeout=600):
    code_file = STATE / 'PAIRING_CODE.txt'
    t0 = time.time()
    while not code_file.exists() and time.time() - t0 < 20:
        if load_config().get('allowed_user_ids'):
            return True
        time.sleep(0.5)
    if not code_file.exists():
        bad('The bridge did not start. See: ctg logs')
        return False
    code = code_file.read_text().strip()
    say(f'\n  {B}Pair your Telegram account{X}')
    say(f'  1. Open {B}https://t.me/{bot_user}{X} and press Start')
    say(f'  2. Send:  {B}/pair {code}{X}')
    say(f'  {D}Waiting… (Ctrl+C to do it later with `ctg pair`){X}')
    try:
        while time.time() - t0 < timeout:
            if load_config().get('allowed_user_ids'):
                ok('Paired. Only your Telegram account can use this bot.')
                return True
            time.sleep(1)
    except KeyboardInterrupt:
        say('')
    warn('Not paired yet', 'run `ctg pair` when ready')
    return False


# ---------------- commands ----------------
def cmd_setup(args):
    say(f'\n{B}Claude Code on Telegram — setup{X}  {D}v{VERSION}{X}\n')
    if platform.system() != 'Darwin':
        die('This tool supports macOS only (Keychain, launchd).')
    say(f'{B}1. Requirements{X}')
    if not paths.CLAUDE:
        die('  Claude Code not found. Install it first: https://claude.com/claude-code')
    ok(f'Claude Code  {D}{paths.CLAUDE}{X}')
    if not paths.TMUX:
        die('  tmux not found. Install it: brew install tmux')
    ok(f'tmux  {D}{paths.TMUX}{X}')
    if paths.CHROME and paths.MAGICK:
        ok('Chrome + ImageMagick (tables, documents and screenshots as images)')
    else:
        warn('Images disabled', 'install Google Chrome and `brew install imagemagick` to enable them')

    say(f'\n{B}2. Telegram bot{X}')
    tok = get_token()
    info = bot_info(tok) if tok else None
    if info and not yes(f'  Use the saved bot @{info["username"]}?'):
        info = None
    while not info:
        say(f'  {D}Create a bot: open https://t.me/BotFather → /newbot → copy the token it gives you.{X}')
        tok = getpass.getpass('  Bot token (hidden): ').strip()
        if not tok:
            die('  No token entered.')
        info = bot_info(tok)
        if not info:
            bad('Telegram did not accept that token (check it, and that this Mac is online).')
    if not store_token(tok):
        die('  Could not save the token in the Keychain.')
    ok(f'Bot @{info["username"]} saved in your Keychain')

    say(f'\n{B}3. Configuration{X}')
    cfg = load_config()
    cfg['claude_bin'], cfg['tmux_bin'] = paths.CLAUDE, paths.TMUX
    cfg.setdefault('default_cwd', str(paths.HOME))
    cfg.setdefault('allowed_user_ids', [])
    if cfg.get('bot_id') and cfg['bot_id'] != info['id']:
        cfg['allowed_user_ids'] = []                 # new bot: pair again
    cfg['bot_id'] = info['id']
    save_config(cfg)
    ok(f'Settings in {STATE}')
    good, err = register_mcp()
    if good:
        ok('Telegram channel registered with Claude Code (`tgbridge`, dormant unless started with ct)')
    else:
        die(f'  claude mcp add failed: {err}')

    say(f'\n{B}4. Background service{X}')
    good, err = service_install()
    if not good:
        die(f'  launchctl failed: {err}')
    ok('Bridge running, and it starts at login')

    if not cfg.get('allowed_user_ids'):
        wait_for_pairing(info['username'])
    else:
        ok('Already paired')

    say(f'\n{B}5. Shortcut{X}')
    if rc_installed():
        ok(f'`ct` already in {rc_file()}')
    elif run(['/bin/sh', '-c', 'command -v ct']).stdout.strip():
        warn('A `ct` command already exists on this Mac, so no shortcut was added', 'use `ctg run`')
    elif yes('  Add the `ct` shortcut (= ctg run) to your shell?'):
        ok(f'Added to {rc_install()} — open a new terminal tab to use it')

    say(f'\n{G}{B}Ready.{X} In a project folder run {B}ct{X} (or `ctg run`) instead of `claude`.')
    say(f'On Telegram send {B}/help{X}. Check everything any time with {B}ctg doctor{X}.\n')


def cmd_run(args):
    if not paths.CLAUDE:
        die('Claude Code not found. Run: ctg doctor')
    env = dict(os.environ, TGBRIDGE_CHANNEL='1', CTG_HOME=str(STATE))
    use_tmux = bool(args) and args[0] == '--tmux'
    if use_tmux:
        args = args[1:]
    argv = [paths.CLAUDE, *CHANNEL_ARGS, *args]
    if service_state()[0] != 'running':
        say(f'{Y}The Telegram bridge is not running — start it with `ctg start`.{X}')
    # Default: run natively in your terminal (keeps Warp/iTerm features, native scroll and selection).
    # --tmux adds remote screen, keypad and typing from the phone.
    if not use_tmux or os.environ.get('TMUX') or not paths.TMUX:
        os.execve(paths.CLAUDE, argv, env)
    slug = re.sub(r'[^A-Za-z0-9_-]', '-', os.path.basename(os.getcwd()))[:24].strip('-') or 'claude'
    os.execve(paths.TMUX, [paths.TMUX, '-L', paths.TMUX_SERVER, '-f', str(paths.CODE / 'tmux.conf'), 'new-session',
                           '-s', f'{slug}-{os.getpid()}', '-c', os.getcwd(), '-e', 'TGBRIDGE_CHANNEL=1',
                           '-e', f'CTG_HOME={STATE}', '--', *argv], env)


def cmd_open(args):
    t = [paths.TMUX or 'tmux', '-L', paths.TMUX_SERVER]
    if args:
        os.execv(t[0], t + ['attach', '-t', args[0]])
    r = run(t + ['ls', '-F', '#S  (#{?session_attached,open in a window,running in the background})'])
    if r.returncode != 0:
        say('No sessions running.'); return
    say(r.stdout.rstrip() + f'\n\n{D}ctg open <name> to open one · Ctrl+] then d to leave it running{X}')


def cmd_status(args):
    st, pid = service_state()
    cfg = load_config()
    say(f'bridge:   {G + "running" + X if st == "running" else R + (st or "not installed") + X}' + (f'  (pid {pid})' if pid else ''))
    say(f'paired:   {"yes" if cfg.get("allowed_user_ids") else "no — ctg pair"}')
    r = run([paths.TMUX or 'tmux', '-L', paths.TMUX_SERVER, 'ls', '-F', '#S'])
    n = len(r.stdout.split()) if r.returncode == 0 else 0
    say(f'sessions: {n} running in tmux')


def cmd_start(args):
    if not PLIST.exists():
        die('Not set up yet. Run: ctg setup')
    st, _ = service_state()
    if st is None:
        good, err = service_install()
        say('started' if good else f'failed: {err}')
    else:
        run(['launchctl', 'kickstart', f'{DOMAIN}/{paths.LABEL}'])
        say('started')


def cmd_stop(args):
    run(['launchctl', 'bootout', f'{DOMAIN}/{paths.LABEL}'])
    say('stopped (starts again at login, or with `ctg start`)')


def cmd_restart(args):
    if service_state()[0] is None:
        return cmd_start(args)
    run(['launchctl', 'kickstart', '-k', f'{DOMAIN}/{paths.LABEL}'])
    say('restarted')


def cmd_logs(args):
    f = STATE / 'bridge.log'
    if not f.exists():
        die('No log yet.')
    if '-f' in args:
        os.execv('/usr/bin/tail', ['tail', '-n', '40', '-f', str(f)])
    say(''.join(f.read_text().splitlines(True)[-40:]).rstrip())


def cmd_pair(args):
    cfg = load_config()
    if cfg.get('allowed_user_ids') and not yes('This removes the paired account and pairs a new one. Continue?', False):
        return
    cfg['allowed_user_ids'] = []
    save_config(cfg)
    try:
        (STATE / 'PAIRING_CODE.txt').unlink()
    except FileNotFoundError:
        pass
    run(['launchctl', 'kickstart', '-k', f'{DOMAIN}/{paths.LABEL}'])
    info = bot_info(get_token() or '')
    if not info:
        die('No working bot token. Run: ctg setup')
    wait_for_pairing(info['username'])


def cmd_doctor(args):
    say(f'{B}ctg doctor{X}  {D}v{VERSION} · code {paths.CODE} · state {STATE}{X}')
    fails = 0
    py = sys.version_info
    (ok if py >= (3, 9) else bad)(f'Python {py.major}.{py.minor}  {D}{paths.PYTHON}{X}')
    if paths.CLAUDE:
        v = run([paths.CLAUDE, '--version']).stdout.strip()
        ok(f'Claude Code {v}  {D}{paths.CLAUDE}{X}')
    else:
        bad('Claude Code not found', 'install Claude Code'); fails += 1
    if paths.TMUX:
        ok(f'{run([paths.TMUX, "-V"]).stdout.strip()}')
    else:
        bad('tmux not found', 'brew install tmux'); fails += 1
    if paths.CHROME and paths.MAGICK:
        ok('Image rendering (Chrome + ImageMagick)')
    else:
        warn('Image rendering off', 'install Google Chrome and `brew install imagemagick`')
    tok = get_token()
    info = bot_info(tok) if tok else None
    if info:
        ok(f'Bot @{info["username"]} (token in Keychain)')
    else:
        bad('No working bot token', 'ctg setup'); fails += 1
    if mcp_registered():
        ok('Channel registered with Claude Code')
    else:
        bad('Channel not registered with Claude Code', 'ctg setup'); fails += 1
    st, pid = service_state()
    if st == 'running':
        ok(f'Bridge running (pid {pid})')
    else:
        bad(f'Bridge {st or "not installed"}', 'ctg start  (details: ctg logs)'); fails += 1
    if load_config().get('allowed_user_ids'):
        ok('Telegram account paired')
    else:
        bad('No Telegram account paired', 'ctg pair'); fails += 1
    import stt
    if load_config().get('voice') == 'on':
        (ok if stt.available() else warn)('Voice notes on' + ('' if stt.available() else f' but {stt.why_unavailable()}'))
    else:
        say(f'  {D}·{X} Voice notes off (optional: ctg voice on)')
    if rc_installed() or run(['/bin/sh', '-c', 'command -v ct']).stdout.strip():
        ok('`ct` shortcut')
    else:
        warn('No `ct` shortcut', 'use `ctg run`, or run ctg setup again')
    say(f'\n{G}All good.{X}' if not fails else f'\n{R}{fails} problem(s).{X}')
    sys.exit(1 if fails else 0)


def cmd_uninstall(args):
    purge = '--purge' in args
    if not yes(f'Remove the background service, the Claude Code channel and the `ct` shortcut'
               f'{", and delete all bridge data and the bot token" if purge else ""}?', False):
        return
    run(['launchctl', 'bootout', f'{DOMAIN}/{paths.LABEL}'])
    try:
        PLIST.unlink()
    except FileNotFoundError:
        pass
    ok('Service removed')
    if paths.CLAUDE:
        run([paths.CLAUDE, 'mcp', 'remove', 'tgbridge', '-s', 'user'])
        ok('Channel unregistered')
    rc_remove()
    ok('Shortcut removed')
    run([paths.TMUX or 'tmux', '-L', paths.TMUX_SERVER, 'kill-server'])
    if purge:
        run(['security', 'delete-generic-password', '-s', paths.KEYCHAIN, '-a', 'bot'])
        import shutil
        shutil.rmtree(STATE, ignore_errors=True)
        ok('Data and token deleted')
    else:
        say(f'  {D}Kept {STATE} and the Keychain token (use --purge to delete them).{X}')
    say('Done. If you installed with Homebrew: brew uninstall claude-telegram')


def _download(url, dest):
    tmp = str(dest) + '.part'
    with urllib.request.urlopen(url, timeout=60) as r, open(tmp, 'wb') as out:
        total = int(r.headers.get('Content-Length') or 0)
        done = 0
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            out.write(chunk)
            done += len(chunk)
            if total and TTY:
                print(f'\r  downloading {done * 100 // total:3d}%  ({done >> 20} / {total >> 20} MB)', end='', flush=True)
    if TTY:
        print()
    os.replace(tmp, dest)


def cmd_voice(args):
    import stt
    action = args[0] if args else 'status'
    cfg = load_config()
    if action == 'on':
        brew = paths.find('brew')
        missing = [n for n, f in (('whisper-cpp', stt.whisper), ('ffmpeg', stt.ffmpeg)) if not f()]
        if missing:
            if not brew:
                die(f'Please install {" and ".join(missing)} first (Homebrew: brew install {" ".join(missing)}).')
            say(f'Installing {" and ".join(missing)} with Homebrew…')
            if run([brew, 'install', *missing]).returncode != 0:
                die('Homebrew install failed. Try: brew install ' + ' '.join(missing))
        if not stt.model():
            stt.MODEL_DIR.mkdir(parents=True, exist_ok=True)
            say('Downloading the speech model (Whisper large-v3-turbo, ~550 MB, one time)…')
            try:
                _download(stt.MODEL_URL, stt.MODEL_DIR / stt.MODEL_FILE)
            except Exception as e:
                die(f'Download failed: {e}')
        cfg['voice'] = 'on'
        save_config(cfg)
        run(['launchctl', 'kickstart', '-k', f'{DOMAIN}/{paths.LABEL}'])
        ok('Voice notes on: send one to your bot. It is transcribed on this Mac and sent to Claude as text.')
    elif action == 'off':
        cfg['voice'] = 'off'
        save_config(cfg)
        run(['launchctl', 'kickstart', '-k', f'{DOMAIN}/{paths.LABEL}'])
        if '--purge' in args and stt.MODEL_DIR.exists():
            import shutil
            shutil.rmtree(stt.MODEL_DIR, ignore_errors=True)
            ok('Voice notes off, speech model deleted')
        else:
            ok('Voice notes off' + (f'  {D}(model kept; `ctg voice off --purge` deletes it){X}' if stt.model() else ''))
    else:
        state_ = cfg.get('voice', 'off')
        say(f'voice notes: {state_}' + ('' if stt.available() else f'  ({stt.why_unavailable()})'))


COMMANDS = {'setup': cmd_setup, 'run': cmd_run, 'open': cmd_open, 'status': cmd_status, 'start': cmd_start,
            'stop': cmd_stop, 'restart': cmd_restart, 'logs': cmd_logs, 'pair': cmd_pair, 'doctor': cmd_doctor,
            'uninstall': cmd_uninstall, 'voice': cmd_voice}


def main():
    a = sys.argv[1:]
    if not a or a[0] in ('-h', '--help', 'help'):
        say(__doc__.strip()); return
    if a[0] in ('version', '-v', '--version'):
        say(f'ctg {VERSION}'); return
    fn = COMMANDS.get(a[0])
    if not fn:
        die(f'Unknown command "{a[0]}". ctg --help')
    fn(a[1:])


if __name__ == '__main__':
    main()
