"""BBS forward queue window (gui/bbs_gui/guiBBS_fwd_q.py): the buttons beside the list stay inside the window at
1280x720 and 1536x810, also with 10 % wider fonts, in all eleven GUI languages and the built-in themes (R42 fit
audit, DEV-GUI-2; BBS>GUI-2-12). Packed after the list they were pushed 6 px out by its fixed column widths
(theme clam, +10 %, 1536).
R45: the columns of the list fit it too (they were 1295 px in about 1040 px, the right ones cut off).
R82 (KOORDINATION>BBS-253): no heading is cut ('Msg-Size' was in every theme and language)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from unittest import mock

from bbs.bbs_main import BBS
from cfg.constant import LANG_IND
from cfg.popt_config import POPT_CFG

SIZES = ((1280, 720), (1536, 810))
from fit_themes import THEMES  # noqa: E402  built in + awdark/awlight where the host has awthemes (GUI-2-101)
from tests.display_ok import display_ok


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestFwdQueueFits(unittest.TestCase):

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
        bbs = mock.MagicMock()
        bbs.get_fwdPort_vars.return_value = {}
        bbs.get_bbsQ_vars.return_value = {}
        ph = mock.MagicMock()
        ph.get_bbs.return_value = bbs
        self.root_win = mock.MagicMock(main_win=self.root, style=None)
        self.root_win.get_PH_mainGUI.return_value = ph
        for patch in (mock.patch.object(POPT_CFG, 'get_guiCFG_language', lambda: self.lang),
                      mock.patch('tests.bbs_fwdq_window.FwdQWindow.tasker', lambda _self: None)):
            patch.start()
            self.addCleanup(patch.stop)

    def build(self, width, height):
        from tests.bbs_fwdq_window import FwdQWindow as BBS_fwd_Q
        win = BBS_fwd_Q(self.root_win)
        win.geometry(f'{min(1430, width)}x420+0+0')
        for _ in range(3):
            win.update()
        return win

    def misfits(self):
        from gui.gui_classes import guiCL_fit
        style = ttk.Style(self.root)
        __import__('fit_themes').ready(style)          # GUI-2-101: awdark/awlight loaded
        theme0 = style.theme_use()
        rows = []
        try:
            for theme in list(__import__('fit_themes').ready(style)):
                style.theme_use(theme)
                for lang in range(len(LANG_IND)):
                    self.lang = lang
                    for width, height in SIZES:
                        win = self.build(width, height)
                        win._tabctl.select(0)
                        # R50: the longest answer of "start forward" (every reason, five partners) in the hint
                        win._show_fwd_result({f'MD{i}BBS': (i == 1, key) for i, key in enumerate(
                            [BBS.FWD_START_OK, BBS.FWD_START_OK, BBS.FWD_START_RUNNING, BBS.FWD_START_NO_CONNECT,
                             BBS.FWD_START_FAILED, BBS.FWD_START_CONNECTED], 1)})
                        win.update()
                        rows += [(theme, lang, width, r) for r in guiCL_fit.overflow(win)]
                        rows += [(theme, lang, width, 'columns', r) for r in self.tree_cuts(win._tree)]
                        rows += [(theme, lang, width, 'heading', r) for r in self.heading_cuts(win._tree)]
                        win.destroy()
        finally:
            style.theme_use(theme0)
        return rows

    @staticmethod
    def tree_cuts(tree):
        # R45 (GUI-2 TREE_FIT_R45): the shown columns fit the list, it has no horizontal scroll bar; same rule as
        # guiCL_fit.tree_cuts (#0 counts, the tree is shown), 4 px tolerance
        total = sum(int(tree.column(col, 'width')) for col in ('#0',) + tuple(tree.cget('columns')))
        width = tree.winfo_width()
        return [(total, width)] if width > 1 and total - width > 4 else []

    @staticmethod
    def heading_cuts(tree):
        # KOORDINATION>BBS-253 (TESTWACHE-166): a heading text wider than its column is cut ('Msg-Size' was in every
        # theme and language); measured in the heading font of the theme, 8 px for the theme's padding
        name = ttk.Style(tree).lookup('Treeview.Heading', 'font') or 'TkHeadingFont'
        font = tkfont.nametofont(name) if name in tkfont.names(tree) else tkfont.Font(root=tree, font=name)
        return [(col, tree.heading(col, 'text'), int(tree.column(col, 'width')))
                for col in tree.cget('columns')
                if font.measure(str(tree.heading(col, 'text'))) + 8 > int(tree.column(col, 'width'))]

    def test_fits(self):
        self.assertEqual(self.misfits(), [])

    def test_fits_with_ten_percent_wider_fonts(self):
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            self.assertEqual(self.misfits(), [])
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)


if __name__ == '__main__':
    unittest.main()
