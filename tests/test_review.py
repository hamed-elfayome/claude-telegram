"""Offline tests for code review (gitview) and page rendering helpers (pages). No network, no Chrome."""
import os, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault('CTG_HOME', tempfile.mkdtemp(prefix='ctg-test-'))
sys.path.insert(0, str(ROOT / 'src'))

import gitview  # noqa: E402
import pages    # noqa: E402

PATCH = """diff --git a/src/a.ts b/src/a.ts
index 1..2 100644
--- a/src/a.ts
+++ b/src/a.ts
@@ -1,4 +1,5 @@ export function a()
 const x = 1
-const y = 2
+const y = 3
+const z = 4
 return x
diff --git a/new.py b/new.py
new file mode 100644
--- /dev/null
+++ b/new.py
@@ -0,0 +1,2 @@
+print("hi")
+-- not a header, a removed-looking added line
"""


def git(cwd, *a):
    subprocess.run(['git', '-C', cwd, '-c', 'user.email=t@t', '-c', 'user.name=t', *a], check=True,
                   capture_output=True)


class Parse(unittest.TestCase):
    def test_counts_status_and_line_numbers(self):
        files = gitview.parse(PATCH)
        self.assertEqual([f['path'] for f in files], ['src/a.ts', 'new.py'])
        a, n = files
        self.assertEqual((a['status'], a['add'], a['dele']), ('M', 2, 1))
        self.assertEqual((n['status'], n['add'], n['dele']), ('A', 2, 0))
        kinds = [(k, o, nn) for k, o, nn, _ in a['hunks'][0]['lines']]
        self.assertEqual(kinds[:3], [(' ', 1, 1), ('-', 2, None), ('+', None, 2)])

    def test_structured_patch(self):
        f = gitview.from_structured_patch('x.py', [{'oldStart': 3, 'oldLines': 1, 'newStart': 3, 'newLines': 2,
                                                   'lines': ['-a', '+b', '+c']}])
        self.assertEqual((f['add'], f['dele']), (2, 1))

    def test_pages_keep_every_line(self):
        big = gitview.parse(gitview.synthetic_add(str(ROOT / 'src'), 'bridge.py', max_lines=600))[0]
        pgs = gitview.pages_for(big)
        self.assertGreater(len(pgs), 2)
        self.assertTrue(all(len(p) <= 3400 for p in pgs))
        self.assertEqual(sum(p.count('\n+') for p in pgs), big['add'])
        self.assertTrue(pgs[1].startswith('@@ … continued'))

    def test_table_fits_width(self):
        files = gitview.parse(PATCH) * 3
        rows = gitview.stat_table(files, width=34).split('\n')
        self.assertTrue(all(len(r) <= 34 for r in rows))

    def test_left_trunc_at_folders(self):
        self.assertEqual(gitview.left_trunc('/a/b/c/src/auth/session.ts', 21), '…/src/auth/session.ts')
        self.assertEqual(gitview.left_trunc('short.ts', 21), 'short.ts')

    def test_ref_validation(self):
        self.assertTrue(gitview.safe_ref('origin/main'))
        self.assertFalse(gitview.safe_ref('--output=/tmp/x'))


class Collect(unittest.TestCase):
    def test_scopes_on_a_real_repo(self):
        d = tempfile.mkdtemp()
        git(d, 'init', '-q'); git(d, 'checkout', '-q', '-b', 'main')
        Path(d, 'a.txt').write_text('one\ntwo\n')
        git(d, 'add', '-A'); git(d, 'commit', '-qm', 'init')
        git(d, 'checkout', '-q', '-b', 'feature')
        Path(d, 'a.txt').write_text('one\nTWO\n')
        git(d, 'commit', '-qam', 'change')
        Path(d, 'new.py').write_text('x = 1\n')               # untracked source
        Path(d, 'shot.png').write_bytes(b'\x89PNG\r\n')       # untracked binary
        work = gitview.collect(d, 'work')
        self.assertEqual(sorted(f['path'] for f in work['files']), ['new.py'])
        branch = gitview.collect(d, 'branch')
        self.assertEqual([f['path'] for f in branch['files']], ['a.txt'])   # tracked only
        self.assertEqual(branch['label'], 'feature vs main')
        last = gitview.collect(d, 'last')
        self.assertEqual(last['files'][0]['add'], 1)
        self.assertIn('error', gitview.collect(tempfile.mkdtemp(), 'work'))


class Highlight(unittest.TestCase):
    def test_comments_and_urls(self):
        self.assertIn('class="com"', pages.highlight_line('   * doc comment line', 'php'))
        h = pages.highlight_line("fetch('https://x.com/a')", 'ts')
        self.assertNotIn('class="com"', h)
        self.assertIn('class="kw"', pages.highlight_line('return x', 'py'))

    def test_diff_detection(self):
        self.assertTrue(pages.looks_like_diff(['-a', '+b', ' c']))
        self.assertFalse(pages.looks_like_diff(['def f():', '    return 1']))

    def test_session_colours(self):
        self.assertNotEqual(pages.accent(1), pages.accent(2))
        self.assertEqual(pages.dot(1), pages.dot(len(pages.DOTS) + 1))


if __name__ == '__main__':
    unittest.main()


class Voice(unittest.TestCase):
    def test_off_without_model(self):
        import stt
        os.environ.pop('CTG_STT_MODEL', None)
        if not stt.model():
            self.assertFalse(stt.available())
            self.assertIn('ctg voice on', stt.why_unavailable())
        self.assertTrue(stt.MODEL_URL.endswith(stt.MODEL_FILE))
