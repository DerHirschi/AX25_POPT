"""GUI-2-69: gui/fonts.py, the one choice of the packet text font (user: "a unicode font everywhere, also in the
message center, else the ASCII art breaks"). The chain, the size, init() on TkFixedFont and cfg.constant.FONT,
the message center's mail text (A-/A+ keep the family), and the R49 fit acceptance of the message center again
with init() applied (1280x720, 1536x810, 11 languages, every theme, +10 % fonts, no scroll)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import tkinter as tk
import unittest
from unittest import mock

import cfg.constant as constant
import test_gui_msgcenter_fit_r49 as _fit
from gui import fonts
from gui.guiMain.frames import text_font
from tests.display_ok import display_ok


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestFonts(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        text_font.forget()
        self.addCleanup(text_font.forget)
        patch = mock.patch.object(text_font, 'wanted_family', return_value='')
        patch.start()
        self.addCleanup(patch.stop)
        font0 = constant.FONT
        self.addCleanup(setattr, constant, 'FONT', font0)

    def have(self, *names):
        text_font.forget()
        return mock.patch.object(text_font, 'installed', return_value={n.lower() for n in names})

    def test_chain_first_installed(self):
        for names, want in ((('Courier New', 'Menlo', 'Consolas'), 'Consolas'),        # Windows
                            (('Menlo', 'Courier New'), 'Menlo'),                        # macOS
                            (('Liberation Mono', 'Noto Sans Mono'), 'Noto Sans Mono'),  # Linux
                            ((), constant.FONT)):                                       # nothing: as before
            with self.subTest(names=names), self.have(*names):
                self.assertEqual(fonts.mono_family(self.root), want)

    def test_setting_wins(self):
        with self.have('DejaVu Sans Mono', 'Liberation Mono'), \
                mock.patch.object(text_font, 'wanted_family', return_value='Liberation Mono'):
            self.assertEqual(fonts.mono_family(self.root), 'Liberation Mono')

    def test_mono_tuple_and_size(self):
        with self.have('Noto Sans Mono'):
            self.assertEqual(fonts.mono(self.root, 12), ('Noto Sans Mono', 12))
            self.assertEqual(fonts.mono(self.root, 10, 'italic'), ('Noto Sans Mono', 10, 'italic'))
            fixed = tk.font.Font(root=self.root, name='TkFixedFont', exists=True)
            self.assertEqual(fonts.mono(self.root)[1], abs(int(fixed.cget('size'))))
            font = fonts.mono_font(self.root, 14)
            self.assertEqual((font.cget('family'), font.cget('size')), ('Noto Sans Mono', 14))

    def test_init_sets_tkfixedfont_and_the_constant(self):
        family = sorted(n for n in text_font.CHAIN if n.lower() in text_font.installed(self.root))[0]
        with self.have(family):
            self.assertEqual(fonts.init(self.root), family)
        fixed = tk.font.Font(root=self.root, name='TkFixedFont', exists=True)
        self.assertEqual(fixed.cget('family'), family)
        self.assertEqual(constant.FONT, family)
        text = tk.Text(self.root)                               # a text widget without font=: the packet font
        self.assertEqual(tk.font.Font(root=self.root, font=text.cget('font')).actual('family'), family)

    def test_unicode_and_fixed(self):
        """ the chosen family is monospace, box drawing and arrows have the width of an 'x' (ASCII art) """
        font = fonts.mono_font(self.root, 12)
        self.assertTrue(font.metrics('fixed'))
        width = font.measure('x')
        for sign in '─│┌┐└┘═║╔╗▒█←→':
            self.assertEqual(font.measure(sign), width, sign)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestMessageCenterText(_fit.TestMessageCenterFit):
    """ the R49 fit acceptance of the message center with the packet font applied (fonts.init), plus: the mail
    text is in the packet font and A-/A+ only change its size """

    def setUp(self):
        super().setUp()
        text_font.forget()
        fonts.init(self.root)
        self.addCleanup(text_font.forget)

    def test_mail_text_font(self):
        win = self.open()
        family = fonts.mono_family(self.root)
        self.assertEqual(win._text_font.cget('family'), family)
        self.assertNotEqual(family.lower(), 'tktextfont')
        size = win._text_font.cget('size')
        with mock.patch('gui.guiMain.ui_access.gui_cfg_set'):              # no stored config in the test
            win.change_text_size(-1)
        self.assertEqual(win._text_font.cget('family'), family)          # A-/A+ keep the family
        self.assertEqual(win._text_font.cget('size'), size - 1)


if __name__ == '__main__':
    unittest.main()
