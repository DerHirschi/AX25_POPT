"""KOORDINATION>TESTWACHE-157 (R81 Mac fit run): tests/display_ok - aqua and Windows have no DISPLAY, Tk works."""
import unittest
from unittest import mock

from tests import display_ok as d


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
                mock.patch('tkinter.Tk', side_effect=__import__('tkinter').TclError('no display name')) as tk:
            self.assertFalse(d.display_ok())
            self.assertFalse(d.display_ok())
            self.assertEqual(tk.call_count, 1)

    def test_no_env_no_tk_try(self):
        with mock.patch.dict(d._CACHE, clear=True), mock.patch.object(d, 'has_display_env', return_value=False), \
                mock.patch('tkinter.Tk') as tk:
            self.assertFalse(d.display_ok())
            tk.assert_not_called()


if __name__ == '__main__':
    unittest.main()
