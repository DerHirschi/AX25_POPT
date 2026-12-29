import cli  # noqa: F401  (import order: avoids circular imports)
"""Link dialog fits on 1280x720 (GUI-2>NETROM-8: 'New link' was up to 240 px higher than the screen, the buttons
out of reach, the dialog not resizable). The hints behind ⓘ, export filter and transit lock side by side, their
check texts wrapped. Every GUI language, the four Tk themes, normal and 10 % wider fonts, with eight link calls
in both lists."""
import os
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from unittest.mock import patch

from cfg.constant import LANG_IND
from tests.display_ok import display_ok

LANG = 'gui.routing.link_dialog.POPT_CFG.get_guiCFG_language'
PORTS = {0: ('AXIP0', 'AXIP'), 1: ('PORT1', 'KISS')}
CALLS = [f'MD2L{chr(65 + i)}{chr(65 + i)}' for i in range(8)]
TITLE_BAR = 40           # px window decoration
MAX_W, MAX_H = 1280, 720 - TITLE_BAR


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestLinkDialogFits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()
        cls.style = ttk.Style(cls.root)
        __import__('fit_themes').ready(cls.style)          # GUI-2-101: awdark/awlight loaded
        cls.theme = cls.style.theme_use()

    @classmethod
    def tearDownClass(cls):
        cls.style.theme_use(cls.theme)
        cls.root.destroy()

    def sizes(self):
        from gui.routing import link_dialog
        rows = []
        themes = [t for t in ('default', 'clam', 'alt', 'classic') if t in self.style.theme_names()]
        for theme in themes:
            self.style.theme_use(theme)
            for lang in range(len(LANG_IND)):
                with patch(LANG, return_value=lang), patch.object(link_dialog.LinkDialog, 'grab_set'):
                    dlg = link_dialog.LinkDialog(self.root, PORTS, None, lambda *_a: None, [], new=True,
                                                 link_calls=CALLS)
                dlg.update_idletasks()
                rows.append((theme, lang, dlg.winfo_reqwidth(), dlg.winfo_reqheight()))
                dlg.destroy()
        return rows

    def misfits(self):
        return [r for r in self.sizes() if r[2] > MAX_W or r[3] > MAX_H]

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

    def test_hints_are_info_icons(self):
        from fnc.str_fnc import get_strTab
        from gui.routing import link_dialog
        with patch(LANG, return_value=1), patch.object(link_dialog.LinkDialog, 'grab_set'):
            dlg = link_dialog.LinkDialog(self.root, PORTS, None, lambda *_a: None, [], new=True, link_calls=CALLS)
        self.addCleanup(dlg.destroy)
        icons, labels = [], []

        def walk(w):
            if hasattr(w, 'info_text'):
                icons.append(w.info_text)
            elif w.winfo_class() == 'TLabel':
                labels.append(str(w.cget('text')))
            for c in w.winfo_children():
                walk(c)
        walk(dlg)
        for key in ('rt_hint_export_filter', 'rt_hint_transit_lock', 'rt_hint_self_only_test', 'rt_hint_axip_empty'):
            text = get_strTab(key, 1)
            self.assertIn(text, icons, key)
            self.assertNotIn(text, labels, key)


if __name__ == '__main__':
    unittest.main()
