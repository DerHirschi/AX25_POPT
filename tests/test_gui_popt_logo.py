import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 33: PoPT logo in the start splash - small copy, Pillow or tk subsample, cache per Tk root, no logo
without a file."""
import builtins
import os
import tkinter as tk
import unittest
from unittest import mock

from gui import guiSplash
from gui import popt_logo as lg


class _Root(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()


class TestLogoFile(unittest.TestCase):
    def test_small_copy_for_small_sizes(self):
        self.assertTrue(os.path.isfile(lg.LOGO_SMALL))
        self.assertTrue(os.path.isfile(lg.LOGO_FULL))
        self.assertEqual(lg.logo_file(96), lg.LOGO_SMALL)
        self.assertEqual(lg.logo_file(256), lg.LOGO_FULL)
        with mock.patch.object(lg, 'LOGO_SMALL', '/nonexistent/popt_logo_128.png'):
            self.assertEqual(lg.logo_file(96), lg.LOGO_FULL)

    def test_subsample_step(self):
        self.assertEqual([lg.subsample_step(w, 96) for w in (128, 96, 50, 1024)], [2, 1, 1, 11])


class TestLogoImage(_Root):
    def test_size_and_cache(self):
        img = lg.logo_image(self.root, 96)
        self.assertIsNotNone(img)
        self.assertLessEqual(max(img.width(), img.height()), 96)
        self.assertGreater(img.width(), 80)
        self.assertIs(lg.logo_image(tk.Toplevel(self.root), 96), img)       # one per root and size

    def test_without_pillow_tk_subsample(self):
        real_import = builtins.__import__

        def no_pil(name, *args, **kwargs):
            if name == 'PIL' or name.startswith('PIL.'):
                raise ImportError(name)
            return real_import(name, *args, **kwargs)
        with mock.patch('builtins.__import__', no_pil):
            img = lg.logo_image(self.root, 64)
        self.assertIsInstance(img, tk.PhotoImage)
        self.assertEqual(img.width(), 64)                                    # 128 / 2

    def test_no_file_no_logo(self):
        with mock.patch.object(lg, 'LOGO_SMALL', '/nonexistent/a.png'), \
                mock.patch.object(lg, 'LOGO_FULL', '/nonexistent/b.png'):
            self.assertIsNone(lg.logo_image(self.root, 48))


class TestWindowIcon(_Root):
    def test_icon_from_the_cache(self):
        from gui.guiToplevelBase import set_popt_icon
        calls = []
        with mock.patch.object(tk.PhotoImage, '__init__', side_effect=AssertionError('decoded anew')), \
                mock.patch.object(lg, 'logo_image', side_effect=lambda w, s: calls.append(s) or 'icon'):
            win = tk.Toplevel(self.root)
            with mock.patch.object(win, 'iconbitmap', side_effect=tk.TclError('no ico')), \
                    mock.patch.object(win, 'iconphoto') as photo:
                set_popt_icon(win)
        self.assertEqual(calls, [lg.ICON_SIZE])
        photo.assert_called_once_with(False, 'icon')


class TestNoFullLogoPerWindow(unittest.TestCase):
    """PRIO 28: DEV-GUI windows take the window icon from the cache (set_popt_icon), never decode popt.png
    (1024 px, 2.4 MB) at every open. The routing window did."""

    def test_routing_window(self):
        import inspect
        from gui.routing import routing_window
        src = inspect.getsource(routing_window)
        self.assertNotIn("PhotoImage(file='popt.png')", src)
        self.assertIn('set_popt_icon(self._window)', src)


class TestStartSplashLogo(_Root):
    def labels_with_image(self, win):
        out, todo = [], [win]
        while todo:
            w = todo.pop()
            todo.extend(w.winfo_children())
            if w.winfo_class() == 'TLabel' and str(w.cget('image')):
                out.append(w)
        return out

    def test_logo_shown(self):
        start = guiSplash.StartSplash(self.root, 'Version 9.9.9')
        self.assertIsNotNone(start.logo)
        self.assertEqual(len(self.labels_with_image(start._win)), 1)
        self.assertTrue(start._win.winfo_ismapped())
        start.close()

    def test_without_logo_text_only(self):
        with mock.patch.object(guiSplash, 'logo_image', return_value=None):
            start = guiSplash.StartSplash(self.root, 'Version 9.9.9')
        self.assertEqual(self.labels_with_image(start._win), [])
        start.step('splash_start_icons')
        self.assertEqual(start._step_var.get(), guiSplash._tr('splash_start_icons'))
        start.close()


if __name__ == '__main__':
    unittest.main()
