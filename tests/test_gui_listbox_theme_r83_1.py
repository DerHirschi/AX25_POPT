import cli  # noqa: F401  (import order: avoids circular imports)
""" R83-1 C17 (Mac fit of the TX lock window): ttk does not style tk.Listbox - its rule list stayed white in a dark
theme next to the dark ttk fields. apply_theme_background (GUI-64, once after theme_use) now gives every list made
after it the field colours of the theme and no light border; a theme chosen later in the same Tk (first start
wizard, fit tests) leaves nothing of the one before; a list that chose its colours keeps them. Two stand-in themes
(a dark and a light one on 'clam'), so the test needs no awthemes. Needs xvfb. """
import unittest
import tkinter as tk
from tkinter import ttk

from fnc.str_fnc import get_strTab
from gui.guiToplevelBase import LIGHT_FIELD, apply_theme_background

DARK = ('#202325', '#15181a', '#e6e6e6')        # frame, field, text
LIGHT = ('#e8e8e7', '#fdfdfd', '#101010')


def _rgb(widget, colour):
    return widget.winfo_rgb(colour)


class TestListboxTheme(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as ex:
            raise unittest.SkipTest(f'Tk not available: {ex}')
        cls.root.withdraw()
        cls.style = ttk.Style(cls.root)
        for name, (frame, field, text) in (('c17dark', DARK), ('c17light', LIGHT)):
            if name not in cls.style.theme_names():
                cls.style.theme_create(name, parent='clam', settings={
                    'TFrame': {'configure': {'background': frame}},
                    'TEntry': {'configure': {'fieldbackground': field, 'foreground': text}},
                    'TLabel': {'configure': {'foreground': text}}})
        cls.old = cls.style.theme_use()

    @classmethod
    def tearDownClass(cls):
        cls.style.theme_use(cls.old)
        apply_theme_background(cls.root)
        cls.root.destroy()

    def use(self, theme):
        self.style.theme_use(theme)
        apply_theme_background(self.root)

    def tx_lock_list(self):
        from gui.settings.port_settings.txlock_views import TxLockDialog
        parent = tk.Toplevel(self.root)
        self.addCleanup(parent.destroy)
        dialog = TxLockDialog(parent, lambda key: get_strTab(key, 9), None)      # uk, as seen in the Mac fit
        self.addCleanup(dialog.close)
        return dialog._list

    def assertColours(self, lb, frame, field, text):
        self.assertEqual(_rgb(lb, lb.cget('background')), _rgb(lb, field))
        self.assertEqual(_rgb(lb, lb.cget('foreground')), _rgb(lb, text))
        self.assertEqual(_rgb(lb, lb.cget('highlightbackground')), _rgb(lb, frame))

    def test_dark_then_light(self):
        self.use('c17dark')
        self.assertColours(self.tx_lock_list(), *DARK)
        self.use('c17light')
        self.assertColours(self.tx_lock_list(), *LIGHT)

    def test_light_then_dark(self):
        self.use('c17light')
        self.assertColours(self.tx_lock_list(), *LIGHT)
        self.use('c17dark')
        self.assertColours(self.tx_lock_list(), *DARK)

    def test_theme_without_field_colour_after_a_dark_one(self):
        self.use('c17dark')
        self.use('alt')                                         # names no field colour: Tk's light list again
        lb = tk.Listbox(self.root)
        self.addCleanup(lb.destroy)
        self.assertEqual(_rgb(lb, lb.cget('background')), _rgb(lb, LIGHT_FIELD))
        self.assertNotEqual(_rgb(lb, lb.cget('foreground')), _rgb(lb, DARK[2]))

    def test_chosen_colour_stays(self):
        self.use('c17dark')
        lb = tk.Listbox(self.root, background='#aa0000')
        self.addCleanup(lb.destroy)
        self.assertEqual(_rgb(lb, lb.cget('background')), _rgb(lb, '#aa0000'))

    def test_ttk_fields_follow_the_theme(self):
        self.use('c17dark')
        self.assertEqual(_rgb(self.root, self.style.lookup('TEntry', 'fieldbackground')), _rgb(self.root, DARK[1]))
        self.use('c17light')
        self.assertEqual(_rgb(self.root, self.style.lookup('TEntry', 'fieldbackground')), _rgb(self.root, LIGHT[1]))


if __name__ == '__main__':
    unittest.main()
