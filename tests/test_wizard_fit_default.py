"""
Wizard fit (KOORDINATION R42, fit hunt DEV-GUI-2 22.12.): every page of every wizard in the ttk theme 'default',
all 11 languages, 10 % wider fonts and normal fonts, window 820x580 (fits 1280x720). See tests/wizard_fit_base.py.
Needs a display (xvfb), about 1-2 minutes.
"""
import unittest

from tests.wizard_fit_base import FitMixin
from tests.display_ok import display_ok


class TestWizardFitDefault(FitMixin, unittest.TestCase):
    THEME = 'default'
    SCALES = (1.0, 1.1)


class TestFitCounterChecks(unittest.TestCase):
    """ the measure can fail, and the window parts that make the pages fit do their job """

    def setUp(self):
        import os
        import tkinter as tk
        if not display_ok():
            self.skipTest('no display (use xvfb-run)')
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def _window(self, wizard, lang=0):
        from core.wizard.model import WizardRun
        from gui.wizard.tk_wizard import WIN_H, WIN_W, WizardWindow
        run = WizardRun(wizard)
        win = WizardWindow(run, master=self.root, lang_key='', lang=lang)
        win.win.geometry(f'{WIN_W}x{WIN_H}+0+0')
        win.render()
        win.win.update()
        return win

    def test_measure_sees_a_cut(self):
        """ counter check: a page with a far too wide text is reported """
        from tkinter import ttk
        from unittest import mock
        from gui.wizard.tk_wizard import WizardWindow
        from tests.wizard_fit_base import measure
        orig = WizardWindow._render_body

        def too_wide(self):
            orig(self)
            ttk.Label(self._body, text='W' * 120).pack()
        with mock.patch.object(WizardWindow, '_render_body', too_wide):
            rows = measure('default', 1.0, ['access'])
        self.assertTrue(rows)

    def test_wide_field_gets_narrower(self):
        from tkinter import ttk
        from core.wizard.model import Field, Step, Wizard
        from gui.gui_classes.guiCL_fit import overflow
        steps = [Step('s', 'wz_cw_title', fields=[
            Field('a', 'text', 'wz_cw_title', help_key='wz_ac_tn_help', width=90)])]
        win = self._window(Wizard('w', 'wz_cw_title', steps, lambda s: [], lambda s, c: []))
        entry = [w for w in win._shrink if isinstance(w, ttk.Entry)][0]
        self.assertLess(int(entry.cget('width')), 90)
        self.assertEqual(overflow(win.win), [])
        # the hint is under the field (row below), not beside it
        hint = [w for w in win._col1_texts if str(w.cget('text')).startswith('Wie du dich')][0]
        self.assertEqual(int(hint.grid_info()['row']), int(entry.grid_info()['row']) + 1)

    def test_empty_error_line_takes_no_room(self):
        from core.wizard.model import Field, Step, Wizard
        steps = [Step('s', 'wz_cw_title', fields=[Field('a', 'text', 'wz_cw_title', required=True)]),
                 Step('t', 'wz_cw_title', fields=[Field('b', 'text', 'wz_cw_title')])]
        win = self._window(Wizard('w', 'wz_cw_title', steps, lambda s: [], lambda s, c: []))
        err = win._err_labels['a']
        self.assertFalse(err.winfo_ismapped())
        win._next()                         # required and empty: the error shows
        win.win.update()
        err = win._err_labels['a']
        self.assertTrue(err.winfo_ismapped())
        self.assertTrue(str(err.cget('text')).startswith('✖'))
        win._vars['a'].set('x')             # typing clears it, and it takes no room again
        win.win.update()
        self.assertFalse(err.winfo_ismapped())

    def test_heading_follows_the_default_font(self):
        """ the titles grow with the fonts (they had fixed points, so the +10 % measure missed them) """
        from core.wizard.model import Step, Wizard
        from gui.gui_classes.guiCL_fit import scale_fonts
        win = self._window(Wizard('w', 'wz_cw_title', [Step('s', 'wz_cw_title')], lambda s: [], lambda s, c: []))
        before = win._font(15, True)[1]
        scale_fonts(self.root, 1.2)
        self.assertGreater(abs(win._font(15, True)[1]), abs(before))
