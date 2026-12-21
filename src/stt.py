"""Optional local speech-to-text for Telegram voice notes (turn on with `ctg voice on`).
ffmpeg -> 16 kHz WAV -> whisper.cpp on the Mac's GPU. Nothing leaves the Mac."""
import json, os, shutil, subprocess, tempfile, time

import paths

MODEL_DIR = paths.STATE / 'models'
MODEL_URL = 'https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo-q5_0.bin'
MODEL_FILE = 'ggml-large-v3-turbo-q5_0.bin'           # Whisper large-v3-turbo, compressed (~550 MB)
# Vocabulary hint so technical words stay spelled right.
PROMPT = ('Claude Code, git, commit, push, branch, pull request, PR, merge, diff, review, deploy, '
          'test, bug, fix, API, Telegram, macOS, README.')


def whisper():
    return paths.find('whisper-cli', None, 'CTG_WHISPER')


def ffmpeg():
    return paths.find('ffmpeg', None, 'CTG_FFMPEG')


def model():
    cands = [os.environ.get('CTG_STT_MODEL', '')] + [str(MODEL_DIR / n) for n in
                                                     ('ggml-large-v3-turbo.bin', MODEL_FILE)]
    return next((m for m in cands if m and os.path.exists(m) and os.path.getsize(m) > 50_000_000), None)


def available():
    return bool(whisper() and ffmpeg() and model())


def why_unavailable():
    if not whisper():
        return 'whisper.cpp is not installed (ctg voice on)'
    if not ffmpeg():
        return 'ffmpeg is not installed (ctg voice on)'
    if not model():
        return 'no speech model downloaded (ctg voice on)'
    return ''


def transcribe(path, language='auto', timeout=600):
    """-> dict(text, language, seconds, took); raises RuntimeError with a readable reason."""
    if not available():
        raise RuntimeError(why_unavailable())
    d = tempfile.mkdtemp(prefix='stt-')
    try:
        wav = os.path.join(d, 'a.wav')
        r = subprocess.run([ffmpeg(), '-nostdin', '-y', '-loglevel', 'error', '-i', path, '-ar', '16000', '-ac', '1',
                            '-c:a', 'pcm_s16le', wav], capture_output=True, text=True, timeout=120)
        if r.returncode != 0 or not os.path.exists(wav):
            raise RuntimeError('could not read the audio: ' + (r.stderr.strip()[-200:] or 'ffmpeg failed'))
        seconds = max(0.0, (os.path.getsize(wav) - 44) / 32000)
        out = os.path.join(d, 'out')
        t0 = time.time()
        r = subprocess.run([whisper(), '-m', model(), '-f', wav, '-l', language, '-t', str(min(8, os.cpu_count() or 4)),
                            '-bs', '5', '-bo', '5', '-nt', '-np', '--prompt', PROMPT, '-oj', '-of', out],
                           capture_output=True, text=True, timeout=timeout)
        if r.returncode != 0 or not os.path.exists(out + '.json'):
            raise RuntimeError('transcription failed: ' + (r.stderr.strip()[-200:] or 'whisper error'))
        with open(out + '.json', encoding='utf-8', errors='replace') as fh:
            data = json.load(fh)
        text = ' '.join(' '.join(seg.get('text', '').strip() for seg in data.get('transcription', [])).split())
        lang = (data.get('result') or {}).get('language') or language
        return {'text': text, 'language': lang, 'seconds': seconds, 'took': time.time() - t0}
    finally:
        shutil.rmtree(d, ignore_errors=True)
