import cli  # noqa: F401  (import order: avoids circular imports)
"""Routing window without cut widgets at 1280x720 and 1536x810, also with wider fonts (user 22.12., approved sketch
'Einstellungen ohne Scrollbalken'; GUI smoke on vps with DejaVu Sans: Network filter row +46 px, Configuration IP
+8 px, +52/+46 px with 10 % wider fonts):
* Network: text filter and counter in the row of the schema/map options (DEV-NetRom 4784068d), the legend of the
  schema wraps at 760 px; exactly one text filter (a merge of two fixes once left a dead second one, 22.12.);
* Configuration: the hints 'my IP', 'no IP links' and 'status beacon' behind ⓘ (same string keys);
* Statistics: the sub-tabs events / flaps / link availability below the chart (NETROM-84 K).
The tabs sit in the area and sub notebooks of the routing window, as RoutingWindow builds them.
All eleven GUI languages, normal and 10 % wider fonts; the four switches of the filter in a row of their own
(FR/PT/RU/UK were too wide in one row)."""
import os
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from unittest.mock import MagicMock, patch

from cfg.constant import LANG_IND
from fit_themes import each_theme  # noqa: E402
from tests.display_ok import display_ok

SIZES = ((1280, 720), (1536, 810))
LANG = 'gui.routing.tab_network.POPT_CFG.get_guiCFG_language'


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
@each_theme      # GUI-2-101: every ttk theme, awdark/awlight where the host has them
class TestRoutingFits(unittest.TestCase):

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

    def build(self, cls, width, height):
        top = tk.Toplevel(self.root)
        top.geometry(f'{width}x{height}+0+0')
        self.addCleanup(top.destroy)
        ttk.Label(top, text='status').pack(side=tk.BOTTOM, fill=tk.X, padx=6, pady=(0, 4))
        areas = ttk.Notebook(top)
        areas.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        sub = ttk.Notebook(areas)
        areas.add(sub, text='Area')
        window = MagicMock()
        window.own_station_calls = lambda: ['MD1TES']
        window.popt = None
        tab = cls(sub, window)
        sub.add(tab, text='Tab')
        for _ in range(3):
            top.update()
        return top, tab

    def misfits(self):
        from gui.gui_classes import guiCL_fit
        from gui.routing.tab_config import ConfigTab
        from gui.routing.tab_network import NetworkTab
        from gui.routing.tab_stats import StatsTab
        from gui.routing.tab_links import LinksTab
        rows = []
        for lang in range(len(LANG_IND)):           # all GUI languages (GUI>GUI-2-8)
            with patch(LANG, return_value=lang):
                for cls in (NetworkTab, ConfigTab, StatsTab, LinksTab):
                    for width, height in SIZES:
                        top, _tab = self.build(cls, width, height)
                        for path in guiCL_fit.each_tab(top):
                            rows += [(lang, cls.__name__, width, path, r) for r in guiCL_fit.overflow(top)]
                        top.destroy()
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

    def test_network_has_one_text_filter_and_one_counter(self):
        from fnc.str_fnc import get_strTab
        from gui.routing.tab_network import NetworkTab
        with patch(LANG, return_value=1):
            _top, tab = self.build(NetworkTab, *SIZES[0])
        entries, labels = [], []

        def walk(w):
            if w.winfo_class() == 'TEntry':
                entries.append(str(w.cget('textvariable')))
            elif w.winfo_class() == 'TLabel':
                labels.append(w)
            for c in w.winfo_children():
                walk(c)
        walk(tab)
        self.assertEqual(entries.count(str(tab._f_text)), 1)
        self.assertEqual(len([e for e in entries if e != str(tab._f_text)]), 0, entries)   # no dead second filter
        filter_text = get_strTab('rt_filter', 1) + ':'
        self.assertEqual([str(w.cget('text')) for w in labels].count(filter_text), 1)
        self.assertEqual([w for w in labels if w is tab._count], [tab._count])
        self.assertTrue(tab._count.winfo_ismapped())

    def test_config_hints_are_info_icons(self):
        from fnc.str_fnc import get_strTab
        from gui.gui_classes.guiCL_info import INFO
        from gui.routing.tab_config import ConfigTab
        with patch(LANG, return_value=1):
            _top, tab = self.build(ConfigTab, *SIZES[0])
        found, labels = [], []

        def walk(w):
            if w.winfo_class() == 'TLabel':
                if w.cget('text') == INFO:
                    found.append(getattr(w, 'info_text', None))
                else:
                    labels.append(str(w.cget('text')))
            for c in w.winfo_children():
                walk(c)
        walk(tab)
        for key in ('rt_hint_my_ip', 'rt_hint_no_ip_links', 'rt_hint_beacon'):
            self.assertIn(get_strTab(key, 1), found, key)
            self.assertNotIn(get_strTab(key, 1), labels, key)


if __name__ == '__main__':
    unittest.main()
