import cli  # noqa: F401  (import order: avoids circular imports)
"""Security Center, tab Rules (three sub tabs) without cut widgets at 1280x720 and 1536x810, also with 10 % wider
fonts, in all eleven GUI languages and the built-in themes (R42 fit check, DEV-GUI-2; SECURITY>GUI-2-3), with the
longest rule help shown. The ban time sits in one column beside the rule list, the editor below both: in two columns
beside list and editor the sub tab was 36-109 px too wide (FR/RU/UA), below them 54 px too high (classic, +10 %)."""
import os
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from unittest.mock import MagicMock, patch

from cfg.constant import LANG_IND

SIZES = ((1280, 720), (1536, 810))
from fit_themes import THEMES  # noqa: E402  built in + awdark/awlight where the host has awthemes (GUI-2-101)
from tests.display_ok import display_ok
LANG = 'gui.security.model.POPT_CFG.get_guiCFG_language'


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestSecurityRulesFits(unittest.TestCase):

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

    def build(self, width, height):
        from gui.security.tab_rules import RulesTab
        top = tk.Toplevel(self.root)
        top.geometry(f'{width}x{height}+0+0')
        self.addCleanup(top.destroy)
        ttk.Label(top, text='status').pack(side=tk.BOTTOM, fill=tk.X, padx=8, pady=(0, 4))
        book = ttk.Notebook(top)
        book.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        tab = RulesTab(book, MagicMock())
        book.add(tab, text='Rules')
        tab._rule_help.configure(text=self.longest_help())     # worst case: the longest rule help is shown
        for _ in range(3):
            top.update()
        return top, tab

    @staticmethod
    def longest_help() -> str:
        from gui.security import model
        from cfg.string_tab_security import STR_TABLE_SECURITY
        keys = [k for k in STR_TABLE_SECURITY if k.startswith('sec_rule_help_')]
        return max((model.tr(k) for k in keys), key=len, default='')

    def misfits(self):
        from gui.gui_classes import guiCL_fit
        style = ttk.Style(self.root)
        __import__('fit_themes').ready(style)          # GUI-2-101: awdark/awlight loaded
        theme0 = style.theme_use()
        rows = []
        try:
            for theme in [t for t in THEMES if t in style.theme_names()]:
                style.theme_use(theme)
                for lang in range(len(LANG_IND)):
                    with patch(LANG, return_value=lang):
                        for width, height in SIZES:
                            top, _tab = self.build(width, height)
                            for path in guiCL_fit.each_tab(top):
                                top.update()
                                rows += [(theme, lang, width, path, r) for r in guiCL_fit.overflow(top)]
                            top.destroy()
        finally:
            style.theme_use(theme0)
        return rows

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

    def test_rule_help_beside_the_editor_and_f2b_on_a_free_cell(self):
        with patch(LANG, return_value=0):
            _top, tab = self.build(*SIZES[0])
            help_row = tab._rule_help.master
            self.assertIn(tab._rule_help, help_row.pack_slaves())
            self.assertEqual(tab._rule_help.pack_info()['side'], 'left')
            inc = [w for w in tab._f2b_widget.master.grid_slaves()]
            cells = {}
            for w in inc:
                info = w.grid_info()
                for col in range(int(info['column']), int(info['column']) + int(info['columnspan'])):
                    self.assertNotIn((int(info['row']), col), cells, w)     # nothing lies on top of another
                    cells[(int(info['row']), col)] = w

    def test_ban_time_beside_the_rule_list_editor_below(self):
        with patch(LANG, return_value=1):
            _top, tab = self.build(*SIZES[0])
            page = tab._pages['rules']
            lists, form_row = page.pack_slaves()
            left, ban_col = lists.pack_slaves()
            self.assertIn(tab._rules, left.pack_slaves())
            self.assertIs(tab._f2b_widget.master.master, ban_col)
            self.assertGreater(ban_col.winfo_x(), tab._rules.winfo_x() + tab._rules.winfo_width() - 1)
            self.assertIs(tab._rule_help.master, form_row)
            self.assertGreaterEqual(form_row.winfo_y(), lists.winfo_y() + lists.winfo_height())


if __name__ == '__main__':
    unittest.main()
