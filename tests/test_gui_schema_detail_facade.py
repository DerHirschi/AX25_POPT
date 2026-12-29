"""GUI-2-68: the detail windows of the system schema read over the S2 facade (schema.circuits, schema.converse,
schema.mcast with core_query_then) - no core object; one query at a time; refused: the window keeps its picture;
the windows fit (1280x720, 11 languages, +10 % fonts, no scroll)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import importlib
import os
import sys
import tkinter as tk
import tkinter.font as tkfont
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from cfg.popt_config import POPT_CFG
from test_gui_schema_detail_mcast import facade
from test_schema_ui_port import full_core
from tests.display_ok import display_ok


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestDetailWindowsOverTheFacade(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        self.lang = 0
        patch = mock.patch.object(POPT_CFG, 'get_guiCFG_language', lambda: self.lang)
        patch.start()
        self.addCleanup(patch.stop)
        self.asked = []

    def open(self, kind, then=None):
        detail_win = importlib.import_module('gui.schema.detail_win')     # the module in sys.modules
        manager = NS(**{f'schema_detail_{kind}': None})
        root_win = NS(main_win=self.root, toplevel_manager=manager, style=None)    # no get_PH_mainGUI
        # patch.object on the module in sys.modules, not a text path (Python 3.8 mock, R64 block 28)
        patch = mock.patch.object(detail_win, 'core_query_then',
                                  then or facade(full_core(), self.asked))
        patch.start()
        self.addCleanup(patch.stop)
        win = detail_win.DETAILS[kind](root_win)
        win.geometry('1000x620+0+0')
        self.addCleanup(lambda: win.winfo_exists() and win.destroy_win())
        win._next = 0.0
        win.tasker()
        for _ in range(3):
            win.update()
        return win

    def test_each_window_draws_from_its_query(self):
        for kind, query in (('router', 'schema.circuits'), ('converse', 'schema.converse'),
                            ('mcast', 'schema.mcast')):
            with self.subTest(kind=kind):
                self.asked.clear()
                win = self.open(kind)
                self.assertEqual(self.asked, [query])
                self.assertTrue(win.frame._view.nodes, kind)
                self.assertFalse(win.frame._view.empty, kind)
                win.destroy_win()

    def test_one_query_at_a_time_and_refused(self):
        pending = []

        def later(owner, name, done, **args):
            pending.append(done)
            return 7                    # job id: the answer comes with job_done
        win = self.open('mcast', later)
        for _ in range(3):
            win._next = 0.0
            win.tasker()
        self.assertEqual(len(pending), 1)                       # no second query while one is open
        pending[0](True, '', {'off': True})
        win._next = 0.0
        win.tasker()
        self.assertEqual(len(pending), 2)
        self.assertTrue(win.frame._view.empty)                  # the server is off
        pending[1](False, 'core gone', None)
        win._next = 0.0
        win.tasker()
        self.assertTrue(win.frame._view.empty)                  # no answer: the picture stays

        refused = []
        win2 = self.open('converse', lambda owner, name, done, **a: refused.append(name) or 0)
        win2._next = 0.0
        win2.tasker()
        self.assertEqual(refused, ['schema.converse', 'schema.converse'])   # refused: asked again next tick
        self.assertTrue(win2.frame._view.empty)

    def test_fits_in_every_language(self):
        from cfg.constant import LANG_IND
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        bad = []
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            for lang in range(len(LANG_IND)):
                self.lang = lang
                for kind in ('router', 'converse', 'mcast'):
                    win = self.open(kind)
                    win.frame.redraw()
                    bad += [(lang, kind, r) for r in guiCL_fit.fit_report(win)]
                    win.destroy_win()
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        self.assertEqual(bad, [], bad[:4])

    def test_no_core_access_left(self):
        dw = importlib.import_module('gui.schema.detail_win')
        import gui.schema.frame as fr
        for mod in (dw, fr):
            with open(mod.__file__, encoding='utf-8') as file:
                source = file.read()
            for word in ('get_PH_mainGUI', 'set_guiPARM_main', 'Background('):
                self.assertNotIn(word, source, (mod.__name__, word))


if __name__ == '__main__':
    unittest.main()
