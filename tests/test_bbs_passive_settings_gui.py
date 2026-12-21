"""BBS settings, tab passive forward (PRIO 57): off by default, list empty, private mail held; partners are
only a suggestion (P2). Calls are free inventions (MD<n>xxx)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest.mock import patch

from cfg.default_config import getNew_BBS_cfg


def _tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as ex:   # no display
        raise unittest.SkipTest(f'no display: {ex}')
    root.withdraw()
    return root


class TestPassiveSettings(unittest.TestCase):
    def setUp(self):
        from gui.bbs_gui.bbs_settings.guiBBS_Passive_Settings import BBSPassiveFwdSettings
        p = patch('gui.bbs_gui.bbs_settings.guiBBS_Passive_Settings.POPT_CFG')
        cfg = p.start()
        self.addCleanup(p.stop)
        cfg.get_guiCFG_language.return_value = 1
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        self.pms_cfg = dict(getNew_BBS_cfg(), fwd_bbs_cfg={'MD2AAA': {}, 'MD3BBB': {}})
        root_win = SimpleNamespace(get_root_pms_cfg=lambda: self.pms_cfg)
        self.win = BBSPassiveFwdSettings(ttk.Notebook(self.root), root_win)

    def test_defaults(self):
        self.assertEqual(self.win.collect(), {'passive_fwd': False, 'passive_fwd_calls': [],
                                              'passive_fwd_hold_p': True})

    def test_partners_are_a_suggestion_and_calls_are_normalized(self):
        self.win._calls_var.set('md4ccc-2, MD4CCC bad!call')
        self.win._add_partners()
        self.win._on_var.set(True)
        self.win.save_config()
        self.assertEqual(self.pms_cfg['passive_fwd_calls'], ['MD2AAA', 'MD3BBB', 'MD4CCC'])
        self.assertTrue(self.pms_cfg['passive_fwd'])
        self.assertEqual(set(self.pms_cfg['fwd_bbs_cfg']), {'MD2AAA', 'MD3BBB'})     # partners untouched

    def test_tab_registered(self):
        from gui.bbs_gui.bbs_settings import guiBBS_Settings_Main as main
        from gui.bbs_gui.bbs_settings.guiBBS_Passive_Settings import BBSPassiveFwdSettings
        self.assertIn('BBSPassiveFwdSettings', dir(main))
        self.assertIs(main.BBSPassiveFwdSettings, BBSPassiveFwdSettings)


if __name__ == '__main__':
    unittest.main()
