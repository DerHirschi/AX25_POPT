import cli  # noqa: F401  (import order: avoids circular imports)
"""
R50 (user, KOORDINATION>GUI-2-46/48/49): side page 'Monitor' with two inner tabs instead of three. The first,
'Display + Filter', holds the frames 'Display' and 'Filter' one BELOW the other; the second is 'TX (UI)'. Room as on
Set > CH (N149). It fits the lower notebook at its factory divider position (page 993 x 399 px at 1280x720, 993 x 444
at 1536x810, measured on ws) without scrolling: 11 languages, all themes, +10 % fonts, 0 / 4 / 8 ports. Width: not
wider than the page Set > CH asks (DEV_W, its dev look up to 758 px): the side frame can never be narrower than that
page, so Monitor (at most ~460 px, PL, classic, +10 %) never sets the side frame width. Calls: none.
"""
import re
import tkinter as tk
from tkinter import font, ttk
import unittest
from unittest import mock

from fnc.str_fnc import get_strTab
from gui.guiMain.frames import side_monitor as sm
from tests.test_gui_side_kanal_mon import DEV_W, _Base
from tests.test_gui_side_pages import _themes

LOWER_PAGE_H = 399          # the lower side notebook's page at 1280x720, factory divider (1536x810: 444)


def _first_px(value) -> int:
    """ first number of a Tk padding / pady value (int, tuple, Tcl_Obj or '<pixel object: 8>') """
    return int(re.findall(r'\d+', str(value))[0])


class _Mon(_Base):
    def build(self, parent, ports=8):
        nb = ttk.Notebook(parent)
        nb.pack(padx=2, pady=0, anchor='nw')
        sm.build_mon_tx(nb, self.side, ['0XF0>NO L3', '0XCF>NETROM'], ['0', '1', '2'])
        sm.build_mon_options(nb, self.side, list(range(ports)))
        return nb


class TestTwoTabs(_Mon):
    def test_display_above_filter_in_the_first_tab(self):
        nb = self.build(tk.Frame(self.root))
        self.assertEqual([nb.tab(t, 'text') for t in nb.tabs()], ['mon_sub_display + mon_sub_filter', 'TX (UI)'])
        self.assertEqual(nb.select(), nb.tabs()[0])                 # the first tab is shown
        page = nb.nametowidget(nb.tabs()[0])
        frames = {str(f.cget('text')): f for f in page.winfo_children() if isinstance(f, ttk.LabelFrame)}
        self.assertEqual(sorted(frames), ['mon_sub_display', 'mon_sub_filter'])
        disp, filt = frames['mon_sub_display'].grid_info(), frames['mon_sub_filter'].grid_info()
        self.assertEqual((int(disp['row']), int(disp['column'])), (0, 0))
        self.assertEqual((int(filt['row']), int(filt['column'])), (1, 0))          # below, not beside
        self.assertEqual(_first_px(filt['pady']), sm.GROUP_GAP)
        self.assertEqual(_first_px(page.cget('padding')), sm.PAGE_PAD)
        self.assertTrue(hasattr(self.side, 'mon_pause_box'))
        ports = [w for w in frames['mon_sub_filter'].grid_slaves()
                 if isinstance(w, ttk.Checkbutton) and w.cget('text').startswith('Port')]
        self.assertEqual(len(ports), 8)


class TestFitsTheLowerNotebook(_Mon):
    def test_every_language_theme_font_and_port_count(self):
        self.root.deiconify()
        fonts = [font.nametofont(n) for n in ('TkDefaultFont', 'TkTextFont', 'TkHeadingFont')]
        sizes = [f.cget('size') for f in fonts]
        bad = {}
        try:
            for theme in _themes(self.root):
                ttk.Style(self.root).theme_use(theme)
                for scale in (1.0, 1.1):
                    for f, size in zip(fonts, sizes):
                        f.configure(size=int(round(size * scale)))
                    for lang in range(11):
                        self.side._getTabStr = lambda k, lang=lang: get_strTab(k, lang)
                        with mock.patch('gui.prp.prp_mon_option.POPT_CFG.get_guiCFG_language', return_value=lang):
                            for ports in (0, 4, 8):
                                frame = tk.Frame(self.root)
                                nb = self.build(frame, ports)
                                self.root.update()
                                w, h = nb.winfo_reqwidth(), nb.winfo_reqheight()
                                if w > DEV_W or h > LOWER_PAGE_H:
                                    bad[f'{theme} x{scale} lang {lang} ports {ports}'] = (w, h)
                                frame.destroy()
        finally:
            for f, size in zip(fonts, sizes):
                f.configure(size=size)
        self.assertEqual(bad, {})


if __name__ == '__main__':
    unittest.main()
