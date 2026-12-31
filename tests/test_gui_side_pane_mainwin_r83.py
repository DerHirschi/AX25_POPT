import cli  # noqa: F401  (import order: avoids circular imports)
""" KOORDINATION>DIREWOLF-76 (user 31.12., GUI-330, ecb13b670): the divider of the side frames in the REAL main
window at 1280x720 and 1536x810, 11 languages x 6 themes, fonts +10 %: dragged to the bottom, the top and the middle,
every pane keeps its tab rows whole (both levels: Post > BBS below, Set > Kanal above) - the folded one with its
margin below them (TAB_MARGIN_PX, the sash taken into account) -
and the big pane takes the rest of the side frame. The window is built by tests/tools/gui_side_pane_mainwin_r83.py in a
fresh work folder with a real core (as R81), one process per theme. Prints the tightest rest per position. """
import json
import os
import subprocess
import sys
import tempfile
import unittest

from gui.guiMain.frames import side_pane_guard as guard
from test_gui_only_close_r81 import _work_dir

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
THEMES = ('default', 'clam', 'alt', 'classic', 'awdark', 'awlight')
ROW_MAX = 90            # px: two tab rows and the margin, more is no tab row any more (the guard keeps the big pane)


def run_theme(theme, langs=None):
    env = dict(os.environ, GO_ROOT=ROOT)
    if langs is not None:
        env['SP_LANGS'] = ','.join(str(i) for i in langs)
    from fit_themes import awthemes_dir
    from cfg.constant import STYLES_AWTHEMES_PATH
    with tempfile.TemporaryDirectory(prefix='side_pane_') as base:
        work = _work_dir(base)
        if awthemes_dir():          # the main window loads them from data/awthemes-10.4.0 of its folder
            os.symlink(awthemes_dir(), os.path.join(work, STYLES_AWTHEMES_PATH))
        proc = subprocess.run([sys.executable, os.path.join(HERE, 'tools', 'gui_side_pane_mainwin_r83.py'), theme],
                              cwd=work, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, timeout=1500)
    rows = [json.loads(ln[len('RESULT '):]) for ln in proc.stdout.splitlines() if ln.startswith('RESULT ')]
    return rows, proc


@unittest.skipUnless(os.environ.get('DISPLAY'), 'needs a display (xvfb)')
class TestMainWindow(unittest.TestCase):
    def test_divider_bottom_top_middle_every_language_theme_size(self):
        from fit_themes import awthemes_dir
        themes = [t for t in THEMES if not t.startswith('aw') or awthemes_dir()]
        langs = [int(x) for x in os.environ['SP_LANGS'].split(',')] if os.environ.get('SP_LANGS') else None
        bad, tight, seen = [], {}, set()
        for theme in themes:
            rows, proc = run_theme(theme, langs)
            self.assertTrue(rows, proc.stderr[-2000:])
            for row in rows:
                got, where = row['got'], (row['theme'], row['lang'], row['size'])
                self.assertNotIn('error', got, (where, got))
                self.assertEqual(row['style'], theme, where)          # the window really uses the theme
                seen.add((row['style'], row['size']))
                for pos, m in got.items():
                    for pane in ('upper', 'lower'):
                        if m[pane] < 0:
                            bad.append((where, pos, pane, m))
                        key = (row['size'], pos)
                        if m[pane] < tight.get(key, (1 << 30,))[0]:
                            tight[key] = (m[pane], pane, row['theme'], row['lang'])
                    small = {'bottom': 'lower', 'top': 'upper'}.get(pos)
                    if small:       # the folded pane: only its tab rows and the margin; the other one the rest
                        self.assertLessEqual(m[small + '_h'], ROW_MAX, (where, pos, m))
                        if m[small] < guard.TAB_MARGIN_PX - 1:
                            bad.append((where, pos, small, 'margin', m))
        print('FIT-REST side divider, main window (px):', json.dumps(
            {f'{s} {p}': v for (s, p), v in sorted(tight.items())}))
        print('styles used:', sorted(seen))
        self.assertEqual(bad, [], bad[:4])
        self.assertEqual({s for _st, s in seen}, {'1280x720', '1536x810'})


if __name__ == '__main__':
    unittest.main()
