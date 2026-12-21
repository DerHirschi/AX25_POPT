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
        self.assertFalse(vars_['fwd_on_beacon_var'].get())                  # PRIO 9 F7

    def test_saved(self):
        vars_ = self.win._bbs_vars['MD7BOX']
        vars_['sf_pw_type_var'].set('MD5')
        vars_['fwd_in_l4_var'].set(True)
        vars_['fwd_mode_var'].set('W0RLI')
        vars_['fwd_on_beacon_var'].set(True)
        self.win.save_config()
        self.assertTrue(self.saved['MD7BOX']['fwd_on_beacon'])
        self.assertEqual(self.saved['MD7BOX']['sf_pw_type'], 'MD5')
        self.assertTrue(self.saved['MD7BOX']['fwd_in_l4'])
        self.assertEqual(self.saved['MD7BOX']['fwd_mode'], 'W0RLI')

    def test_unknown_value_is_off(self):
        self.win._bbs_vars['MD7BOX']['sf_pw_type_var'].set('MD2')
        self.win._bbs_vars['MD7BOX']['fwd_mode_var'].set('BATCH')
        self.win.save_config()
        self.assertEqual(self.saved['MD7BOX']['sf_pw_type'], 'OFF')
        self.assertEqual(self.saved['MD7BOX']['fwd_mode'], 'AUTO')


class TestMailBeaconSettings(unittest.TestCase):
    """ PRIO 9: tab MAIL beacon, off by default per port (F1), round trip of all values. """
    def setUp(self):
        from unittest.mock import patch
        from cfg.default_config import getNew_BBS_cfg
        from gui.bbs_gui.bbs_settings.guiBBS_MailBeacon_Settings import BBSMailBeaconSettings
        p = patch('gui.bbs_gui.bbs_settings.guiBBS_MailBeacon_Settings.POPT_CFG')
        cfg = p.start()
        self.addCleanup(p.stop)
        cfg.get_port_CFGs.return_value = {0: {}, 1: {}}
        cfg.get_guiCFG_language.return_value = 1
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        self.pms_cfg = dict(getNew_BBS_cfg(), mail_beacon={1: {'enabled': True, 'text': '%20\nMail for:$Q\n',
                                                                'extra': 'kept'}})
        root_win = SimpleNamespace(get_root_pms_cfg=lambda: self.pms_cfg)
        self.win = BBSMailBeaconSettings(ttk.Notebook(self.root), root_win)

    def test_defaults_and_round_trip(self):
        from bbs import bbs_mail_beacon as mb
        self.assertFalse(self.win._port_vars[0]['enabled'].get())                # off by default
        self.assertEqual(self.win._port_vars[0]['text'].get('1.0', 'end-1c'), mb.DEFAULT_TEMPLATE)
        self.win.save_config()
        ports = self.pms_cfg['mail_beacon']
        self.assertFalse(ports[0]['enabled'])
        self.assertTrue(ports[1]['enabled'])
        self.assertEqual(ports[1]['text'], '%20\nMail for:$Q\n')
        self.assertEqual(ports[1]['extra'], 'kept')                              # unknown key kept
        self.assertEqual((self.pms_cfg['mail_beacon_calls'], self.pms_cfg['mail_beacon_days']), (20, 7))
        self.assertTrue(self.pms_cfg['mail_beacon_rx'])
        self.assertTrue(self.pms_cfg['mail_beacon_rx_known_only'])
        self.assertEqual(self.pms_cfg['mail_beacon_fwd_delay'], [60, 600])

    def test_input_normalised(self):
        self.win._calls_var.set('999')
        self.win._days_var.set('x')
        self.win._rx_calls_var.set('md5box-2, MD6BOX md5box')
        self.win._dmin_var.set('900')
        self.win._dmax_var.set('30')
        self.win.save_config()
        self.assertEqual(self.pms_cfg['mail_beacon_calls'], 50)
        self.assertEqual(self.pms_cfg['mail_beacon_days'], 7)
        self.assertEqual(self.pms_cfg['mail_beacon_rx_calls'], ['MD5BOX', 'MD6BOX'])
        self.assertEqual(self.pms_cfg['mail_beacon_fwd_delay'], [30, 900])

    def test_text_capped(self):
        from bbs import bbs_mail_beacon as mb
        text = self.win._port_vars[0]['text']
        text.delete('1.0', 'end')
        text.insert('1.0', 'x' * (mb.TEXT_MAX + 50))
        self.win.save_config()
        self.assertEqual(len(self.pms_cfg['mail_beacon'][0]['text']), mb.TEXT_MAX)


if __name__ == '__main__':
    unittest.main()
