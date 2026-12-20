"""
Wizard Tk display (DEV-Wizard S1): renders every step, errors at the field, tiles select, language
switch, cancel asks and writes nothing, finish calls apply once, every icon draws.
Needs a display: run headless with xvfb-run -a (skipped without DISPLAY).
"""
import os
import unittest
from unittest import mock

import tkinter as tk
from tkinter import ttk

from core.wizard import first_start
from core.wizard.model import ApplyResult, WizardRun


@unittest.skipUnless(os.environ.get('DISPLAY'), 'no display (use xvfb-run)')
class TestWizardWindow(unittest.TestCase):

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        self.applied = []
        wizard = first_start.build(themes=['clam'], cur_theme='clam', cur_lang=0)
        wizard.apply = lambda state, ctx: self.applied.append(dict(state)) or [ApplyResult(True, 'wz_res_station',
                                                                                             ('MD1ABC',))]
        self.run = WizardRun(wizard)
        self.closed = []
        from gui.wizard.tk_wizard import WizardWindow
        self.win = WizardWindow(self.run, master=self.root, lang=0, on_close=self.closed.append)
        self.root.update_idletasks()

    def tearDown(self):
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def _texts(self, widget=None):
        widget = widget or self.win.win
        out = []
        for child in widget.winfo_children():
            if isinstance(child, (ttk.Label, ttk.Button)):
                out.append(str(child.cget('text')))
            out += self._texts(child)
        return out

    def test_walk_through_and_finish(self):
        self.assertIn('Willkommen', self._texts())
        self.win._next()
        self.win._vars['call'].set('md1-a-b')
        self.win._next()
        self.assertTrue(any('kein gültiges Rufzeichen' in t for t in self._texts()))
        self.win._vars['call'].set('MD1ABC')
        self.win._next()
        self.assertEqual(self.run.current_step().id, 'way')
        self.win._choice_set('way', 'axip', rerender=True)
        self.assertTrue(any('● Über das Internet' in t for t in self._texts()))
        self.win._next()
        self.assertEqual(self.run.current_step().id, 'port_axip')
        self.win._next()
        self.assertTrue(self.run.is_preview())
        self.assertIn('Das wird jetzt gespeichert:', self._texts())
        self.assertEqual(self.applied, [])
        self.win._finish()
        self.assertEqual(len(self.applied), 1)
        self.assertIn('Geschafft! Alles ist gespeichert.', self._texts())
        self.win.close()
        self.assertEqual(self.closed, [self.run])

    def test_language_switch_rerenders(self):
        self.win._choice_set('lang', 1)
        self.assertIn('Welcome', self._texts())
        self.win._choice_set('lang', 2)
        self.assertIn('Welkom', self._texts())

    def test_cancel_asks_and_writes_nothing(self):
        with mock.patch('gui.wizard.tk_wizard.messagebox.askyesno', return_value=False):
            self.win._ask_cancel()
        self.assertFalse(self.run.cancelled)
        with mock.patch('gui.wizard.tk_wizard.messagebox.askyesno', return_value=True):
            self.win._ask_cancel()
        self.assertTrue(self.run.cancelled)
        self.assertEqual(self.applied, [])
        self.assertEqual(self.closed, [self.run])

    def test_back_via_step_list(self):
        self.run.set('call', 'MD1ABC')
        self.win._next()
        self.win._next()
        self.win._goto('welcome')
        self.assertEqual(self.run.current_step().id, 'welcome')


@unittest.skipUnless(os.environ.get('DISPLAY'), 'no display (use xvfb-run)')
class TestIcons(unittest.TestCase):

    def test_every_icon_draws(self):
        from gui.wizard.icons import NAMES, draw_icon, step_marker
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        try:
            canvas = tk.Canvas(root, width=64, height=64)
            for name in NAMES + ('unknown',):
                canvas.delete('all')
                draw_icon(canvas, name, 0, 0, 64, fg='#000000')
                self.assertTrue(canvas.find_all(), name)
            for state in ('done', 'current', 'todo'):
                canvas.delete('all')
                step_marker(canvas, state, 0, 0, 24, 3, '#000000', '#3a9a5b')
                self.assertTrue(canvas.find_all(), state)
        finally:
            root.destroy()


if __name__ == '__main__':
    unittest.main()
