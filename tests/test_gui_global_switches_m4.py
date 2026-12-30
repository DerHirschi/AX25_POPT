import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""N131 M4 e (SKIZZE_GUI_MODULE 3, gui/gui_modules.OWNER['global']): the switches of the side tab Global whose GUI
module is hidden leave the tab - FWD (bbs), Tracer + Auto (aprs), DX mode (auto), RX echo (node); sound, bell,
beacon, DX alarm are 'term' and stay. Only the view: the states stay, shown again in place."""
import os
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace as NS

import test_gui_side_pages as base
from gui import gui_modules as gm
from tests.display_ok import display_ok

TERM = gm.make_cfg(gm.PROFILES['term'])


@unittest.skipUnless(display_ok(), 'no display')
class TestGlobalSwitches(base.TestGlobalTab):
    def texts(self):
        groups = self.tab.frame.grid_slaves(row=0)
        return [w.cget('text') for g in sorted(groups, key=lambda g: int(g.grid_info()['column']))
                for row in g.pack_slaves() for w in row.winfo_children() if isinstance(w, ttk.Checkbutton)]

    def test_term_hides_the_module_switches_and_back(self):
        everything = self.texts()
        self.tab.set_module_switches_off(gm.off_keys('global', TERM))
        left = self.texts()
        for text in ('gtab_glb_fwd', 'gtab_glb_dx', 'Tracer', 'Auto', 'RX-Echo'):
            self.assertIn(text, everything)
            self.assertNotIn(text, left)
        for text in ('beacon', 'DX-Alarm', 'Sound', 'Bell', 'gtab_glb_block'):
            self.assertIn(text, left)
        self.assertEqual(left, [t for t in everything if t in left])        # order kept
        self.tab.set_module_switches_off(frozenset())
        self.assertEqual(self.texts(), everything)                         # back in place

    def test_state_untouched(self):
        self.tab.fwd_var.set(True)
        self.main.setting_rx_echo.set(True)
        self.tab.set_module_switches_off(gm.off_keys('global', TERM))
        self.assertTrue(self.tab.fwd_var.get())
        self.assertTrue(self.main.setting_rx_echo.get())

    def test_all_hides_nothing(self):
        everything = self.texts()
        self.tab.set_module_switches_off(gm.off_keys('global', gm.make_cfg(gm.MODULE_IDS)))
        self.assertEqual(self.texts(), everything)


class TestApplyModuleViews(unittest.TestCase):
    def test_both_side_frames_get_the_global_keys(self):
        from gui.guiMain.guiMain import PoPT_GUI_Main
        got = []
        side = lambda: NS(set_module_pages_off=lambda pages: None,       # noqa: E731
                          _global=NS(set_module_switches_off=got.append))
        win = NS(_guiUtils=NS(modules_cfg=lambda: TERM), tabbed_sideFrame=side(), tabbed_sideFrame2=side(),
                 Alarm_Frame=None)
        PoPT_GUI_Main.apply_module_views(win)
        self.assertEqual(got, [gm.off_keys('global', TERM)] * 2)


if __name__ == '__main__':
    unittest.main()
