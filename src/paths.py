"""Where things live. Nothing is hard-coded to one Mac: binaries are found on PATH and in the usual
install locations, and every location can be overridden with an environment variable."""
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

HOME = Path.home()
CODE = Path(os.environ.get('CTG_CODE') or Path(__file__).resolve().parent)       # this package's files
STATE = Path(os.environ.get('CTG_HOME') or HOME / '.claude-telegram')            # config, sessions, logs, inbox
KEYCHAIN = os.environ.get('CTG_KEYCHAIN', 'claude-telegram')                     # Keychain service of the bot token
PYTHON = os.environ.get('CTG_PYTHON') or sys.executable
TMUX_SERVER = 'ctg'                                                               # tmux -L <name> used for sessions
LABEL = 'com.claude-telegram'                                                     # launchd job

EXTRA_PATH = ['/opt/homebrew/bin', '/usr/local/bin', str(HOME / '.local' / 'bin'), str(HOME / '.claude' / 'local'),
              str(HOME / '.npm-global' / 'bin'), '/usr/bin', '/bin', '/usr/sbin', '/sbin']

CHROMES = ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
           '/Applications/Chromium.app/Contents/MacOS/Chromium',
           '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
           '/Applications/Brave Browser.app/Contents/MacOS/Brave Browser',
           str(HOME / 'Applications' / 'Google Chrome.app' / 'Contents' / 'MacOS' / 'Google Chrome')]


def config():
    try:
        return json.loads((STATE / 'config.json').read_text())
    except Exception:
        return {}


def search_path():
    return os.pathsep.join(dict.fromkeys(os.environ.get('PATH', '').split(os.pathsep) + EXTRA_PATH))


def find(name, cfg_key=None, env=None):
    """env var > config.json > PATH + common install folders."""
    for v in (os.environ.get(env) if env else None, config().get(cfg_key) if cfg_key else None):
        if v and os.path.exists(v):
            return v
    return shutil.which(name, path=search_path())


CLAUDE = find('claude', 'claude_bin', 'CTG_CLAUDE')
TMUX = find('tmux', 'tmux_bin', 'CTG_TMUX')
MAGICK = find('magick', None, 'CTG_MAGICK')
CHROME = os.environ.get('CTG_CHROME') or next((c for c in CHROMES if os.path.exists(c)), None)


def sock(name):
    """Unix socket path. macOS caps these at 104 bytes, so a long CTG_HOME uses a short private folder."""
    p = STATE / name
    if len(str(p).encode()) < 100:
        return str(p)
    d = Path(f'/tmp/ctg-{os.getuid()}-{hashlib.sha1(str(STATE).encode()).hexdigest()[:8]}')
    d.mkdir(mode=0o700, exist_ok=True)
    os.chmod(d, 0o700)
    return str(d / name)


def run_path():
    """PATH for processes the bridge starts (launchd gives a minimal one)."""
    dirs = [os.path.dirname(p) for p in (CLAUDE, TMUX, MAGICK) if p]
    return os.pathsep.join(dict.fromkeys(dirs + search_path().split(os.pathsep)))
