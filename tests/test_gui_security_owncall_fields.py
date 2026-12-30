import cli  # noqa: F401  (import order: avoids circular imports)
"""N4 (gap audit R42 follow-up, DEV-Cleanup): own_call_guard ssid_map and own_session_grace_s were only reachable
by a config import. The Rules tab, sub tab System, shows both in one row: loaded from the config, stored by Save,
a grace outside 0..3600 is refused with a status line and stores nothing. The fit of the row is checked by
test_gui_security_rules_fit (all sub tabs, languages, themes, +10 % fonts)."""
import copy
import os
import tkinter as tk
import unittest
from tkinter import ttk
from unittest.mock import MagicMock, patch
from tests.display_ok import display_ok

LANG = 'gui.security.model.POPT_CFG.get_guiCFG_language'


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestOwnCallFields(unittest.TestCase):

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

    def build(self, guard):
        from gui.security.tab_rules import RulesTab
        from core.security.config import getNew_security_cfg
        patcher = patch(LANG, return_value=0)
        patcher.start()
        self.addCleanup(patcher.stop)
        top = tk.Toplevel(self.root)
        self.addCleanup(top.destroy)
        book = ttk.Notebook(top)
        book.pack()
        win = MagicMock()
        cfg = getNew_security_cfg()
        cfg['own_call_guard'] = guard
        # R63: the tab reads the config over the facade (win.query_then('security.cfg')); the answer comes at once here
        win.link.pending.return_value = False
        win.query_then.side_effect = lambda name, on_done=None, **_a: on_done({'cfg': copy.deepcopy(cfg)}, None)
        tab = RulesTab(book, win)
        book.add(tab, text='Rules')
        tab._load()
        return tab, win

    def test_loaded_from_the_config(self):
        tab, _win = self.build({'measure': True, 'ssid_map': 'n+1', 'own_session_grace_s': 900})
        self.assertEqual(tab._oc_map.get(), 'n+1')
        self.assertEqual(tab._oc_grace.get(), '900')

    def test_factory_values_without_a_stored_guard(self):
        tab, _win = self.build({})
        self.assertEqual(tab._oc_map.get(), tab._oc_map_labels()[0])     # 'both'
        self.assertEqual(tab._oc_grace.get(), '300')

    def test_collect_stores_both(self):
        tab, _win = self.build({'measure': True, 'warn': True, 'known': ['MD1ABC']})
        tab._oc_map.set(tab._oc_map_labels()[3])                          # 'off'
        tab._oc_grace.set('0')
        with patch.object(tab, '_wl_store', return_value=True), patch.object(tab, '_px_store', return_value=True):
            self.assertTrue(tab._collect())
        guard = tab._edit['own_call_guard']
        self.assertEqual((guard['ssid_map'], guard['own_session_grace_s']), ('off', 0))
        self.assertEqual(guard['known'], ['MD1ABC'])                    # other keys stay
        self.assertTrue(guard['measure'])

    def test_grace_out_of_range_refused(self):
        for bad in ('3601', '-1', 'abc', ''):
            tab, win = self.build({'own_session_grace_s': 300})
            tab._oc_grace.set(bad)
            with patch.object(tab, '_wl_store', return_value=True), patch.object(tab, '_px_store', return_value=True):
                self.assertFalse(tab._collect(), bad)
            self.assertEqual(tab._edit['own_call_guard'], {'own_session_grace_s': 300}, bad)
            self.assertEqual(win.set_status.call_args[0][1], 'login', bad)


if __name__ == '__main__':
    unittest.main()
