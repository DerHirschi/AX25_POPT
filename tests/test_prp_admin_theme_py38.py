"""
gui/prp/admin/theme.Fonts must work on Python 3.8: tkfont.nametofont(..., root=)
only exists from 3.10 on. Simulated by a nametofont that refuses the root argument.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import tkinter as tk
import tkinter.font as tkfont
import unittest
from unittest import mock
from tests.display_ok import display_ok


def _nametofont_38(name, *args, **kwargs):
    if kwargs or args:
        raise TypeError("nametofont() got an unexpected keyword argument 'root'")
    return tkfont.Font(name=name, exists=True)


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class ThemeFontsPy38(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()

    def test_fonts_without_nametofont_root(self):
        from gui.prp.admin import theme
        with mock.patch.object(tkfont, 'nametofont', _nametofont_38):
            fonts = theme.Fonts(self.root)
        self.assertGreater(abs(int(fonts.body.cget('size'))), 0)
        self.assertGreater(abs(int(fonts.mono.cget('size'))), 0)

    def test_fonts_bind_to_the_given_root(self):
        from gui.prp.admin import theme
        fonts = theme.Fonts(self.root)
        self.assertIs(fonts.body._tk, self.root.tk)


if __name__ == '__main__':
    unittest.main()
