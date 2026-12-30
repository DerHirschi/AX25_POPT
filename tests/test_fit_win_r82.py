"""
Windows fit stage 1 (KOORDINATION>TESTWACHE-178): tests/fit_win.py. Each case in its own interpreter, as the test
runner starts it. Without POPT_FUNK_FIT_WIN nothing is patched (the existing fits stay exactly as they are); with it
Tk uses Selawik 9 at 96 DPI, a font fontconfig does not take is an error, a missing font folder a skip with the
reason, and every fit method runs once per Windows scaling (POPT_FUNK_FIT_PART slices them).
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import fit_win  # noqa: E402  (POPT_FUNK_FIT_WIN unset in this process: does nothing)

FONTS = fit_win.fonts_dir()


def _run(code: str, **env) -> dict:
    full = {k: v for k, v in os.environ.items() if not k.startswith('POPT_FUNK_FIT_') and k != 'FONTCONFIG_FILE'}
    full.update(env)
    full['PYTHONPATH'] = os.pathsep.join((ROOT, HERE))
    out = subprocess.run([sys.executable, '-c', 'import tk_main_thread_gc\n' + code], cwd=ROOT, env=full,
                         capture_output=True, text=True, timeout=120)
    last = [line for line in out.stdout.splitlines() if line.startswith('{')]
    if not last:
        raise AssertionError(f'no result, rc={out.returncode}\n{out.stderr[-2000:]}')
    return json.loads(last[-1])


PATCHED = '''
import json, tkinter, unittest, os
print(json.dumps({'tk': getattr(tkinter.Tk.__init__, '_fit_win', False),
                  'loader': getattr(unittest.TestLoader.getTestCaseNames, '_fit_win', False),
                  'fc': os.environ.get('FONTCONFIG_FILE', '')}))
'''

ROOT_FONTS = '''
import json, tkinter, tkinter.font as tf
try:
    root = tkinter.Tk()
except Exception as ex:
    print(json.dumps({'error': type(ex).__name__, 'text': str(ex)})); raise SystemExit
f = {n: tf.Font(root=root, name=n, exists=True).actual() for n in ('TkDefaultFont', 'TkHeadingFont', 'TkMenuFont')}
print(json.dumps({'fonts': f, 'scaling': float(root.tk.call('tk', 'scaling'))}))
root.destroy()
'''

SCALES = '''
import json, unittest, fit_win
seen = []
class T(unittest.TestCase):
    def test_page_fit(self):
        seen.append(fit_win._state['scale'])
    def test_save(self):
        seen.append('plain')
suite = unittest.TestLoader().loadTestsFromTestCase(T)
unittest.TextTestRunner(stream=open('/dev/null', 'w')).run(suite)
from gui.gui_classes import guiCL_fit
sizes, own = guiCL_fit.SIZES, fit_win._sizes(((800, 600),))
print(json.dumps({'seen': seen, 'after': fit_win._state['scale'], 'sizes': sizes, 'own': own,
                  'sizes150': (fit_win.set_scale(150), fit_win._sizes(((1280, 720), (1536, 810))))[1]}))
'''


THEMES = '''
import json, tkinter
from tkinter import ttk
import fit_themes
root = tkinter.Tk(); got = fit_themes.ready(ttk.Style(root)); root.destroy()
print(json.dumps({'themes': list(got)}))
'''


class Off(unittest.TestCase):
    def test_nothing_patched_without_the_switch(self):
        got = _run(PATCHED)
        self.assertEqual(got, {'tk': False, 'loader': False, 'fc': ''})

    def test_switch_other_than_1_is_off(self):
        self.assertEqual(_run(PATCHED, POPT_FUNK_FIT_WIN='0'), {'tk': False, 'loader': False, 'fc': ''})


class Config(unittest.TestCase):
    def test_fontconfig_file_includes_the_system_and_the_folder(self):
        with tempfile.TemporaryDirectory() as where:
            text = open(fit_win.fontconfig_file('/x/selawik', where), encoding='utf-8').read()
        self.assertIn('<include ignore_missing="yes">/etc/fonts/fonts.conf</include>', text)
        self.assertIn('<dir>/x/selawik</dir>', text)

    def test_bad_scale_is_an_error(self):
        with mock.patch.dict(os.environ, {fit_win.ENV_SCALE: '110', fit_win.ENV_AWARE: '1'}):
            with self.assertRaises(ValueError):
                fit_win.scales()
        with mock.patch.dict(os.environ, {fit_win.ENV_SCALE: '150'}):
            os.environ.pop(fit_win.ENV_AWARE, None)
            self.assertEqual(fit_win.scales(), [100])      # the steps only in the DPI-aware information run


@unittest.skipUnless(sys.platform.startswith('linux'), 'fontconfig: Linux only')
class On(unittest.TestCase):
    @unittest.skipUnless(FONTS, 'no Selawik in ~/popt-ci/fonts/selawik (the Windows fit needs it on the host)')
    def test_tk_uses_selawik_at_96_dpi(self):
        got = _run(ROOT_FONTS, POPT_FUNK_FIT_WIN='1', POPT_FUNK_FIT_WIN_SCALE='125')    # not DPI-aware: 96 DPI
        self.assertNotIn('error', got, got)
        self.assertAlmostEqual(got['scaling'], 96 / 72, delta=0.01)
        got = _run(ROOT_FONTS, POPT_FUNK_FIT_WIN='1', POPT_FUNK_FIT_WIN_SCALE='125', POPT_FUNK_FIT_WIN_DPI_AWARE='1')
        for name, font in got['fonts'].items():
            self.assertEqual((font['family'], font['size']), ('Selawik', 9), name)
        self.assertEqual(got['fonts']['TkHeadingFont']['weight'], 'bold')
        self.assertEqual(got['fonts']['TkDefaultFont']['weight'], 'normal')
        self.assertAlmostEqual(got['scaling'], 96 / 72 * 1.25, delta=0.01)     # Tk rounds over the screen mm

    def test_font_fontconfig_does_not_take_is_an_error(self):
        with tempfile.TemporaryDirectory() as folder:
            open(os.path.join(folder, 'selawk.ttf'), 'wb').close()      # no font in it
            got = _run(ROOT_FONTS, POPT_FUNK_FIT_WIN='1', POPT_FUNK_FIT_WIN_FONTS=folder)
        self.assertEqual(got.get('error'), 'RuntimeError', got)
        self.assertIn('not Selawik', got['text'])

    def test_missing_font_folder_skips_with_the_reason(self):
        got = _run(ROOT_FONTS, POPT_FUNK_FIT_WIN='1', POPT_FUNK_FIT_WIN_FONTS='no-such-folder')
        self.assertEqual(got.get('error'), 'SkipTest', got)
        self.assertIn('no Selawik font', got['text'])

    @unittest.skipUnless(FONTS, 'no Selawik in ~/popt-ci/fonts/selawik')
    def test_themes_default_only_or_all(self):
        self.assertEqual(_run(THEMES, POPT_FUNK_FIT_WIN='1')['themes'], ['default'])
        self.assertGreaterEqual(len(_run(THEMES, POPT_FUNK_FIT_WIN='1', POPT_FUNK_FIT_WIN_THEMES='all')['themes']), 4)

    def test_measuring_model_96_dpi_logical_screens(self):
        """ TESTWACHE-180: not DPI-aware - one run at 96 DPI, the default sizes are the logical Windows screens """
        got = _run(SCALES, POPT_FUNK_FIT_WIN='1', POPT_FUNK_FIT_WIN_FONTS='no-such-folder')
        self.assertEqual(sorted(got['seen'], key=str), sorted([100, 'plain'], key=str))
        self.assertEqual(got['sizes'], [[1280, 720], [1366, 768], [1536, 864]])
        self.assertEqual(got['own'], [[800, 600]])           # a module with its own sizes keeps them

    def test_fit_methods_once_per_scaling(self):
        got = _run(SCALES, POPT_FUNK_FIT_WIN='1', POPT_FUNK_FIT_WIN_FONTS='no-such-folder',
                   POPT_FUNK_FIT_WIN_DPI_AWARE='1')
        self.assertEqual(sorted(got['seen'], key=str), sorted([100, 125, 150, 'plain'], key=str))
        self.assertEqual(got['after'], 100)               # back to the first scaling
        self.assertEqual(got['sizes150'], [[1280, 720], [1366, 768], [1536, 864], [1920, 1080]])

    def test_part_slices_the_scalings(self):
        seen = [_run(SCALES, POPT_FUNK_FIT_WIN='1', POPT_FUNK_FIT_WIN_FONTS='no-such-folder',
                     POPT_FUNK_FIT_WIN_DPI_AWARE='1', POPT_FUNK_FIT_PART=f'{i}.3')['seen'] for i in (1, 2, 3)]
        self.assertEqual([[s for s in got if s != 'plain'] for got in seen], [[100], [125], [150]])


if __name__ == '__main__':
    unittest.main()
