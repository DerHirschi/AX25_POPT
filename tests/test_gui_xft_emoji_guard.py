"""R53 (user find, KOORDINATION): the exe on Ubuntu 20.04 (libXft 2.3.3) ended right after 'GuiIcons: Init Icon Tabs'
with 'X Error ... BadLength ... RenderAddGlyphs': libXft < 2.3.5 cannot draw colour emoji glyphs and X ends the
process. gui/xft_emoji_guard checks the libXft Tk uses and, if old, rejects colour fonts via fontconfig before the
first Tk window - for every character (the icons of the windows and emoji in received texts). Checked: version
logic, the library really loaded, the configuration (includes the usual one, rejects colour fonts; functional with
fc-list and in a real Tk), INFO once, never raises, and the guard before every Tk root of the program."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import ast
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from gui import xft_emoji_guard as guard
from log_assert import assert_no_logs
from tests.display_ok import display_ok

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def reset():
    guard._state.update(done=False, result=None)


class TestVersion(unittest.TestCase):
    def test_threshold(self):
        self.assertTrue(guard.needs_guard(20303))           # Ubuntu 20.04
        self.assertTrue(guard.needs_guard(20304))
        self.assertFalse(guard.needs_guard(20305))
        self.assertFalse(guard.needs_guard(20306))
        self.assertFalse(guard.needs_guard(0))              # not asked: Tk without Xft
        self.assertEqual(guard.version_text(20303), '2.3.3')
        self.assertEqual(guard.version_text(0), 'unknown')

    def test_loaded_library_from_the_maps(self):
        with tempfile.NamedTemporaryFile('w', suffix='.maps', delete=False) as maps:
            maps.write('7f00-7f01 r-xp 0 08:01 1 /usr/lib/x86_64-linux-gnu/libtk8.6.so\n\n'
                       '7f02-7f03 r-xp 0 08:01 2 /opt/popt/_internal/libXft.so.2\n')
        self.addCleanup(os.remove, maps.name)
        self.assertEqual(guard.loaded_xft(maps.name), '/opt/popt/_internal/libXft.so.2')
        self.assertIsNone(guard.loaded_xft(maps.name + '.missing'))
        self.assertEqual(guard.xft_version(None), 0)
        self.assertEqual(guard.xft_version('/nonexistent/libXft.so.2'), 0)

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux')
    def test_real_library_of_tk(self):
        import tkinter  # noqa: F401
        path = guard.loaded_xft()
        if path is None:
            self.skipTest('Tk without Xft')
        self.assertGreater(guard.xft_version(path), 20000)


class TestApply(unittest.TestCase):
    def setUp(self):
        reset()
        self.addCleanup(reset)
        self.files = []
        self.addCleanup(lambda: [os.remove(f) for f in self.files if os.path.exists(f)])

    def run_apply(self, version, environ, platform='linux'):
        with mock.patch.object(guard, 'loaded_xft', return_value='/x/libXft.so.2'), \
                mock.patch.object(guard, 'xft_version', return_value=version):
            result = guard.apply(environ=environ, platform=platform)
        if 'FONTCONFIG_FILE' in environ and environ['FONTCONFIG_FILE'].startswith(tempfile.gettempdir()):
            self.files.append(environ['FONTCONFIG_FILE'])
        return result

    def test_old_xft_rejects_colour_fonts_once(self):
        env = {}
        with self.assertLogs('PoPT', 'INFO') as logs:
            self.assertEqual(self.run_apply(20303, env), ('guarded', 20303))
            self.assertEqual(self.run_apply(20303, env), ('guarded', 20303))      # once per process
        self.assertEqual(len(logs.output), 1)
        self.assertIn('2.3.3', logs.output[0])
        with open(env['FONTCONFIG_FILE'], encoding='utf-8') as conf:
            text = conf.read()
        self.assertIn(f'<include ignore_missing="yes">{guard.BASE_CONF}</include>', text)
        self.assertIn('<patelt name="color"><bool>true</bool></patelt>', text)
        self.assertIn('<string>Noto Color Emoji</string>', text)

    def test_own_fontconfig_file_kept_inside(self):
        env = {'FONTCONFIG_FILE': '/home/md1xyz/fonts.conf'}
        self.run_apply(20303, env)
        with open(env['FONTCONFIG_FILE'], encoding='utf-8') as conf:
            self.assertIn('<include ignore_missing="yes">/home/md1xyz/fonts.conf</include>', conf.read())

    def test_fixed_xft_changes_nothing(self):
        env = {}
        with self.assertLogs('PoPT', 'INFO') as logs:
            self.assertEqual(self.run_apply(20306, env), ('fixed', 20306))
        self.assertEqual(env, {})
        self.assertIn('2.3.6', logs.output[0])

    def test_other_platform_and_no_xft(self):
        env = {}
        with assert_no_logs(self, 'PoPT', 'INFO'):
            self.assertEqual(self.run_apply(20303, env, platform='win32'), ('off', 0))
        reset()
        with mock.patch.object(guard, 'loaded_xft', return_value=None), assert_no_logs(self, 'PoPT', 'INFO'):
            self.assertEqual(guard.apply(environ=env, platform='linux'), ('no_xft', 0))
        self.assertEqual(env, {})

    def test_never_raises(self):
        env = {}
        with mock.patch.object(guard, 'loaded_xft', side_effect=RuntimeError('boom')), \
                self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(guard.apply(environ=env, platform='linux'), ('error', 0))
        self.assertEqual(env, {})


@unittest.skipUnless(shutil.which('fc-list'), 'fontconfig tools')
class TestFontconfig(unittest.TestCase):
    """ the configuration really works with fontconfig (no colour font needed on the host: a plain family is
    rejected the same way) """
    def conf(self, families):
        fd, path = tempfile.mkstemp(suffix='.conf')
        self.addCleanup(os.remove, path)
        with mock.patch.object(guard, 'COLOR_FAMILIES', families), os.fdopen(fd, 'w', encoding='utf-8') as conf:
            conf.write(guard.conf_text(os.environ.get('FONTCONFIG_FILE') or guard.BASE_CONF))
        return dict(os.environ, FONTCONFIG_FILE=path)

    @staticmethod
    def families(env, pattern=':'):
        out = subprocess.run(['fc-list', pattern, 'family'], env=env, capture_output=True, text=True, timeout=60)
        return {line.split(',')[0] for line in out.stdout.splitlines() if line}

    def test_usual_fonts_stay_rejected_ones_go(self):
        before = self.families(os.environ)
        if not before:
            self.skipTest('no fonts')
        victim = sorted(before)[0]
        after = self.families(self.conf(guard.COLOR_FAMILIES + (victim,)))
        self.assertNotIn(victim, after)
        # the usual configuration stays included (a font with several family names may show another first one)
        self.assertGreaterEqual(len(after & before), len(before) - 3)

    def test_no_colour_font_left(self):
        env = self.conf(guard.COLOR_FAMILIES)
        self.assertEqual(self.families(env, ':color=true'), set())

    @unittest.skipUnless(display_ok(), 'display')
    def test_tk_does_not_see_a_rejected_family(self):
        before = self.families(os.environ)
        if not before:
            self.skipTest('no fonts')
        victim = sorted(before)[0]
        code = ('import tkinter, tkinter.font as f; r = tkinter.Tk(); '
                f'print({victim!r} in f.families(r)); r.destroy()')
        out = subprocess.run([sys.executable, '-c', code], env=self.conf(guard.COLOR_FAMILIES + (victim,)),
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.stdout.strip(), 'False', out.stderr)


# Tk roots that need no guard: they show plain text only and run before anything else
EXEMPT = {
    ('core/frozen_workdir.py', 'show_and_exit'): 'plain message before the start, core must not import gui',
    ('gui/gui_classes/guiCL_status_icons.py', '__init__'): "demo under __main__ ('TestApp')",
}
SOURCES = ('PoPT.py', 'gui', 'setup_wizard', 'core', 'cli', 'fnc', 'cfg')


def tk_roots():
    """ [(file, function, Tk() line, [guard lines in that function])] """
    rows = []
    for top in SOURCES:
        start = os.path.join(ROOT, top)
        files = [start] if top.endswith('.py') else [os.path.join(d, f) for d, _s, fs in os.walk(start)
                                                     for f in fs if f.endswith('.py')]
        for path in files:
            with open(path, encoding='utf-8') as src:
                tree = ast.parse(src.read())
            for fnc in ast.walk(tree):
                if not isinstance(fnc, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                calls = [n for n in ast.walk(fnc) if isinstance(n, ast.Call)]
                roots = [c.lineno for c in calls
                         if (isinstance(c.func, ast.Attribute) and c.func.attr == 'Tk' and not c.args)
                         or (isinstance(c.func, ast.Name) and c.func.id == 'Tk')]
                guards = [c.lineno for c in calls if isinstance(c.func, ast.Name) and c.func.id == 'xft_guard']
                for line in roots:
                    # '/' on every computer: EXEMPT names the files so (Windows relpath gives '\\')
                    rows.append((os.path.relpath(path, ROOT).replace(os.sep, '/'), fnc.name, line, guards))
    return rows


class TestEveryTkRootGuarded(unittest.TestCase):
    def test_guard_before_every_tk_root(self):
        rows = tk_roots()
        self.assertGreaterEqual(len(rows), 5)
        missing = [(f, n, line) for f, n, line, guards in rows
                   if (f, n) not in EXEMPT and not any(g < line for g in guards)]
        self.assertEqual(missing, [])

    def test_main_guards_before_the_wizard(self):
        """ PoPT.main: the guard right after the log start, before wizard, message boxes and the main window """
        rows = {(f, n): guards for f, n, _line, guards in tk_roots()}
        self.assertIn(('PoPT.py', '_show_gui_error'), rows)
        with open(os.path.join(ROOT, 'PoPT.py'), encoding='utf-8') as src:
            text = src.read()
        main = text[text.index('\ndef main('):]
        self.assertLess(main.index('xft_guard()'), main.index('_first_start'))

    def test_exempt_still_exist(self):
        rows = {(f, n) for f, n, _line, _g in tk_roots()}
        self.assertEqual(set(EXEMPT) - rows, set())


if __name__ == '__main__':
    unittest.main()
