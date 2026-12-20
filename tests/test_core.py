"""Offline tests: formatting, splitting, smart sending rules, footer, launchd plist, shell shortcut.
Run:  python3 -m unittest discover -s tests"""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.mkdtemp(prefix='ctg-test-')
os.environ.update(CTG_HOME=TMP, TELEGRAM_BOT_TOKEN='0:test', CTG_KEYCHAIN='ctg-test-never-used')
sys.path.insert(0, str(ROOT / 'src'))

import tgapi  # noqa: E402
from tgapi import md_to_html, split_md, split_plain, utf16_len, _table  # noqa: E402


class Formatting(unittest.TestCase):
    def test_markdown_to_telegram_html(self):
        h = md_to_html('## T\n**b** *i* `a<b>` [l](https://x.com/?a=1&b=2)\n- x\n> q')
        self.assertIn('<b>T</b>', h)
        self.assertIn('<code>a&lt;b&gt;</code>', h)
        self.assertIn('href="https://x.com/?a=1&amp;b=2"', h)
        self.assertIn('• x', h)
        self.assertIn('<blockquote>q</blockquote>', h)

    def test_code_block_kept_raw(self):
        h = md_to_html('```python\nif a < b:\n    x = "**not bold**"\n```')
        self.assertIn('language-python', h)
        self.assertIn('if a &lt; b', h)
        self.assertNotIn('<b>', h)

    def test_split_keeps_fences_balanced(self):
        big = 'intro\n```\n' + '\n'.join('line %d %s' % (i, 'x' * 60) for i in range(300)) + '\n```\nend'
        parts = split_md(big)
        self.assertGreater(len(parts), 3)
        for p in parts:
            self.assertEqual(p.count('```') % 2, 0)
            self.assertLessEqual(utf16_len(p), 3600)

    def test_split_counts_emoji_as_two(self):
        parts = split_plain('😀' * 5000)
        self.assertTrue(all(utf16_len(p) <= 4000 for p in parts))

    def test_table_aligns_emoji(self):
        t = _table(['| Item | Status |', '| Images | ✅ |', '| Footer | ✅ |']).split('\n')
        self.assertEqual(set(t[1].replace(' ', '')), {'─'})
        self.assertEqual(len(t[0]), len(t[1]))
        self.assertTrue(t[2].endswith('✅') and t[3].endswith('✅'))


class Bridge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import bridge
        cls.b = bridge
        cls.sent = []

        class Fake:
            def send(s, chat, text, md=True, footer_html=None, **kw):
                cls.sent.append(('text', text, footer_html)); return [1]

            def send_photo(s, chat, path, cap=None, as_document=False, **kw):
                cls.sent.append(('photo', cap, as_document)); return 2

            def send_html(s, *a, **k):
                cls.sent.append(('html',) + a[1:]); return 3

            def edit_html(s, *a, **k):
                return True

            def call(s, *a, **k):
                return {'ok': True}
        bridge.tg = Fake()

    def setUp(self):
        self.sent.clear()

    def test_model_names(self):
        p = self.b.pretty_model
        self.assertEqual(p('claude-opus-5-5'), 'Opus 5.5')
        self.assertEqual(p('claude-sonnet-4-20250514'), 'Sonnet 4')
        self.assertEqual(p('claude-haiku-4-5-20251001'), 'Haiku 4.5')

    def test_plain_chat_stays_text_with_footer(self):
        self.b.smart_send(1, 'Done.', footer='Opus 5.5 · ctx 3%')
        self.assertEqual(self.sent, [('text', 'Done.', '<code>Opus 5.5 · ctx 3%</code>')])

    def test_tables_in_code_are_not_tables(self):
        segs = self.b.md_segments('```\n| a | b | c | d |\n|---|---|---|---|\n```')
        self.assertEqual([k for k, _ in segs], ['text'])

    def test_wide_table_detection(self):
        self.assertTrue(self.b.wide_table('| a | b | c | d |\n|---|---|---|---|'))
        self.assertFalse(self.b.wide_table('| a | b |\n|---|---|'))

    def test_channel_turn_is_not_mirrored(self):
        conn = object()
        self.b.live_conns['42'] = {'conn': conn, 'n': 1, 'info': {}, 'title': 't'}
        self.b.cfg['mirror'] = 'all'
        m = self.b.Mirror('42', conn)
        m.process({'type': 'user', 'isMeta': True, 'origin': {'kind': 'channel'},
                   'message': {'content': '<channel source="tgbridge">hi</channel>'}})
        m.process({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'terminal-only answer'}]}})
        self.assertEqual(m.origin, 'telegram')
        self.assertFalse(any('terminal-only answer' in str(x) for x in self.sent))
        self.b.live_conns.pop('42')

    def test_safe_name_blocks_traversal(self):
        self.assertEqual(self.b.safe_name('../../.bash_profile', 'x'), 'bash_profile')
        self.assertEqual(self.b.safe_name('', 'fallback.jpg'), 'fallback.jpg')

    def test_replies_only_go_to_owner(self):
        self.b.cfg['allowed_user_ids'] = [111]
        self.assertEqual(self.b.safe_chat('999'), 111)
        self.assertEqual(self.b.safe_chat('111'), 111)


class Cli(unittest.TestCase):
    def ctg(self, *args, **env):
        e = dict(os.environ, **env)
        return subprocess.run([str(ROOT / 'bin' / 'ctg'), *args], capture_output=True, text=True, env=e)

    def test_version_and_help(self):
        self.assertIn('ctg 1.', self.ctg('version').stdout)
        self.assertIn('ctg setup', self.ctg('--help').stdout)

    def test_plist_is_valid(self):
        import ctg
        try:
            import plistlib
        except ImportError:
            self.skipTest('this Python has no working XML module')
        data = plistlib.loads(ctg.plist_xml().encode())
        self.assertEqual(data['Label'], 'com.claude-telegram')
        self.assertTrue(data['ProgramArguments'][-1].endswith('bridge.py'))
        self.assertEqual(data['EnvironmentVariables']['CTG_HOME'], TMP)

    def test_shell_shortcut_install_and_remove(self):
        import ctg
        home = Path(tempfile.mkdtemp())
        old_home, old_shell = ctg.paths.HOME, os.environ.get('SHELL')
        ctg.paths.HOME, os.environ['SHELL'] = home, '/bin/zsh'
        try:
            (home / '.zshrc').write_text('export A=1\n')
            ctg.rc_install()
            text = (home / '.zshrc').read_text()
            self.assertIn('ct() { ctg run "$@"; }', text)
            ctg.rc_install()                                   # idempotent
            self.assertEqual((home / '.zshrc').read_text().count(ctg.RC_START), 1)
            ctg.rc_remove()
            self.assertEqual((home / '.zshrc').read_text().strip(), 'export A=1')
        finally:
            ctg.paths.HOME = old_home
            if old_shell:
                os.environ['SHELL'] = old_shell


if __name__ == '__main__':
    unittest.main()
