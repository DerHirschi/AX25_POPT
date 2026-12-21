"""BBS forward settings (GUI): S&F password method and 'forward over NET/ROM L4' are saved."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace

from cfg.default_config import getNew_BBS_FWD_cfg


def _tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as ex:   # no display
        raise unittest.SkipTest(f'no display: {ex}')
    root.withdraw()
    return root


class TestFwdSettings(unittest.TestCase):
    def setUp(self):
        from gui.bbs_gui.bbs_settings.guiBBS_FWD_Settings import BBS_FWD_Settings
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        cfg = getNew_BBS_FWD_cfg()
        cfg.update(dest_call='MD7BOX', port_id=0)
        self.pms_cfg = {'fwd_bbs_cfg': {'MD7BOX': cfg}}
        self.saved = {}
        root_win = SimpleNamespace(style=None, add_win=None,
                                   get_popt_handler=lambda: SimpleNamespace(get_all_ports=lambda: {0: None}),
                                   get_root_pms_cfg=lambda: self.pms_cfg,
                                   set_fwdBBS_cfg=lambda k, c: self.saved.__setitem__(k, c))
        tabctl = ttk.Notebook(self.root)
        self.win = BBS_FWD_Settings(tabctl, root_win)

    def test_defaults_off(self):
        vars_ = self.win._bbs_vars['MD7BOX']
        self.assertEqual(vars_['sf_pw_type_var'].get(), 'OFF')
        self.assertFalse(vars_['fwd_in_l4_var'].get())
        self.assertEqual(vars_['fwd_mode_var'].get(), 'AUTO')

    def test_saved(self):
        vars_ = self.win._bbs_vars['MD7BOX']
        vars_['sf_pw_type_var'].set('MD5')
        vars_['fwd_in_l4_var'].set(True)
        vars_['fwd_mode_var'].set('W0RLI')
        self.win.save_config()
        self.assertEqual(self.saved['MD7BOX']['sf_pw_type'], 'MD5')
        self.assertTrue(self.saved['MD7BOX']['fwd_in_l4'])
        self.assertEqual(self.saved['MD7BOX']['fwd_mode'], 'W0RLI')

    def test_unknown_value_is_off(self):
        self.win._bbs_vars['MD7BOX']['sf_pw_type_var'].set('MD2')
        self.win._bbs_vars['MD7BOX']['fwd_mode_var'].set('BATCH')
        self.win.save_config()
        self.assertEqual(self.saved['MD7BOX']['sf_pw_type'], 'OFF')
        self.assertEqual(self.saved['MD7BOX']['fwd_mode'], 'AUTO')


if __name__ == '__main__':
    unittest.main()
