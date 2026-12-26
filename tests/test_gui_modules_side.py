"""
N131 M1: the side frame hides the pages of hidden GUI modules (set_module_pages_off), apart from the user's own
right click choice (gui_cfg_rtab_hidden): not stored, not in the menu, back when the module is shown again.
'all' (nothing off) leaves the side frame as it is.
"""
import tkinter as tk
import unittest
from tkinter import ttk

import gui.gui_modules as gm
from gui.guiMain.frames import side_pages as sp


class TestModulePages(unittest.TestCase):
    def setUp(self):
        from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.addCleanup(self.root.destroy)
        side = SideTabbedFrame.__new__(SideTabbedFrame)
        side._tabControl = ttk.Notebook(self.root)
        side._pages, side._hidden, side._sub_nbs, side._getTabStr = {}, [], {}, lambda k: k
        for item in sp.main_row(sp.PAGES):
            if item in sp.GROUPS:
                inner = side._add_group(side._tabControl, item)
                for page in sp.GROUPS[item]:
                    side._add_page(inner, page, ttk.Frame(inner))
            else:
                side._add_page(side._tabControl, item, ttk.Frame(side._tabControl))
        side._tabControl.pack()
        self.side = side
        self.all_tabs = self.shown()

    def shown(self, nb=None):
        nb = nb or self.side._tabControl
        return [nb.tab(t, 'text') for t in nb.tabs() if nb.tab(t, 'state') != 'hidden']

    def test_all_changes_nothing(self):
        self.side.set_module_pages_off(gm.off_keys('side', {'profile': 'all'}))
        self.assertEqual(self.shown(), self.all_tabs)
        self.assertEqual(self.side.hidden_pages(), [])

    def test_term_and_back(self):
        self.side.select_page('routing')
        self.side.set_module_pages_off(gm.off_keys('side', {'profile': 'term'}))
        self.assertEqual(self.shown(), [sp.GROUP_SHORT['settings'], sp.SHORT['connects'], sp.SHORT['mh'],
                                        sp.SHORT['monitor']])
        self.assertEqual(self.side._page_now(), 'kanal')
        self.assertEqual(self.side.hidden_pages(), [])                 # not stored
        self.assertFalse(self.side.select_page('bbs'))
        self.side.set_module_pages_off(set())
        self.assertEqual(self.shown(), self.all_tabs)                  # counter-check: all back

    def test_user_choice_kept_apart(self):
        self.side.show_page('mh', False)                               # the user hides MH
        self.side.set_module_pages_off(gm.off_keys('side', {'profile': 'term_mail'}))
        self.assertNotIn(sp.SHORT['mh'], self.shown())
        self.assertIn(sp.GROUP_SHORT['post'], self.shown())            # Post with BBS and Box
        inner = self.side._sub_nbs['post']
        self.assertEqual(self.shown(inner), [sp.SHORT['bbs'], sp.SHORT['boxmail']])
        self.side.set_module_pages_off(set())
        self.assertNotIn(sp.SHORT['mh'], self.shown())                 # still the user's choice
        self.assertEqual(self.side.hidden_pages(), ['mh'])

    def test_saved_page_of_a_hidden_module(self):
        self.side.set_module_pages_off({'plot'})
        self.side.set_tab_index(sp.code_of('plot'))
        self.assertEqual(self.side._page_now(), 'kanal')


if __name__ == '__main__':
    unittest.main()
