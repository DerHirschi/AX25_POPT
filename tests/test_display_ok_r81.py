"""KOORDINATION>TESTWACHE-157 (R81 Mac fit run): tests/display_ok - aqua and Windows have no DISPLAY, Tk works."""
import io
import os
import subprocess
import sys
import unittest
from unittest import mock

from tests import display_ok as d

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestDisplayEnv(unittest.TestCase):
    def test_platforms(self):
        self.assertTrue(d.has_display_env({}, 'darwin'))
        self.assertTrue(d.has_display_env({}, 'win32'))
        self.assertTrue(d.has_display_env({'DISPLAY': ':99'}, 'linux'))
        self.assertTrue(d.has_display_env({'WAYLAND_DISPLAY': 'wayland-0'}, 'linux'))
        self.assertFalse(d.has_display_env({}, 'linux'))
        self.assertFalse(d.has_display_env({'DISPLAY': ''}, 'linux'))
        self.assertFalse(d.has_display_env({}, 'freebsd13'))

    def test_tk_error_means_no_display_and_the_answer_is_kept(self):
        with mock.patch.dict(d._CACHE, clear=True), mock.patch.object(d, 'has_display_env', return_value=True), \
                mock.patch('tkinter.Tk', side_effect=__import__('tkinter').TclError('no display name')) as tk, \
                mock.patch('sys.stderr', new_callable=io.StringIO) as err:
            self.assertFalse(d.display_ok({'DISPLAY': ':7'}))
            self.assertFalse(d.display_ok({'DISPLAY': ':7'}))
            self.assertEqual(tk.call_count, 1)
        self.assertEqual(1, err.getvalue().count('WARNING [display_ok]'), err.getvalue())   # once per process
        self.assertIn("DISPLAY=':7'", err.getvalue())

    def test_required_display_missing_is_an_error(self):
        with mock.patch.dict(d._CACHE, clear=True), mock.patch.object(d, 'has_display_env', return_value=True), \
                mock.patch('tkinter.Tk', side_effect=__import__('tkinter').TclError('no display name')), \
                mock.patch('sys.stderr', new_callable=io.StringIO):
            with self.assertRaises(d.DisplayMissing):
                d.display_ok({'DISPLAY': ':7', d.REQUIRE: '1'})
            with self.assertRaises(d.DisplayMissing):                   # every caller, not only the first
                d.display_ok({'DISPLAY': ':7', d.REQUIRE: '1'})

    def test_switch_without_display_env_stays_a_skip(self):
        """ headless hosts without DISPLAY (vps without xvfb): the switch changes nothing there """
        with mock.patch.dict(d._CACHE, clear=True), mock.patch('tkinter.Tk') as tk, \
                mock.patch('sys.stderr', new_callable=io.StringIO) as err:
            self.assertFalse(d.display_ok({d.REQUIRE: '1'}) if sys.platform.startswith('linux') else False)
        if sys.platform.startswith('linux'):
            tk.assert_not_called()
            self.assertEqual('', err.getvalue())


class TestWrongDisplayInAChild(unittest.TestCase):
    """ counter test with a real process: DISPLAY names a display no X server serves """

    def _run(self, require):
        env = {k: v for k, v in os.environ.items() if k not in ('WAYLAND_DISPLAY', d.REQUIRE)}
        env.update(DISPLAY=':979', PYTHONPATH=ROOT)
        if require:
            env[d.REQUIRE] = '1'
        code = 'from tests.display_ok import display_ok; print("OK", display_ok())'
        return subprocess.run([sys.executable, '-c', code], cwd=ROOT, env=env, capture_output=True, text=True,
                              timeout=60)

    @unittest.skipUnless(sys.platform.startswith('linux'), 'X11 display names only on Linux')
    def test_without_the_switch_a_skip_with_one_warning(self):
        r = self._run(False)
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual('OK False', r.stdout.strip())
        self.assertEqual(1, r.stderr.count('WARNING [display_ok]'), r.stderr)

    @unittest.skipUnless(sys.platform.startswith('linux'), 'X11 display names only on Linux')
    def test_with_the_switch_an_error(self):
        r = self._run(True)
        self.assertNotEqual(0, r.returncode)
        self.assertIn('DisplayMissing', r.stderr)
        self.assertEqual('', r.stdout.strip())

    def test_no_env_no_tk_try(self):
        with mock.patch.dict(d._CACHE, clear=True), mock.patch.object(d, 'has_display_env', return_value=False), \
                mock.patch('tkinter.Tk') as tk:
            self.assertFalse(d.display_ok())
            tk.assert_not_called()


if __name__ == '__main__':
    unittest.main()
