"""
KOORDINATION>BBS-262 b: the dialog 'Exchange / reroute ...' from the Housekeeping tab of the BBS settings window.
OK writes the changed box keys into the window's copy and the window saves them over apply_cfg (K1: untouched keys
stay missing); Cancel writes nothing; a number out of range keeps the dialog open; one dialog at a time. Calls
MD<n>xxx. Needs a display (xvfb).
"""
import cli  # noqa: F401  (import order)
import unittest

from test_bbs_settings_bs3 import TestWindow


class BoxKeys(TestWindow):
    def dialog(self):
        hk = self.win._tab_list['hk_settings']
        self.win._tabControl.select(hk)
        self.win.update()
        return hk, hk.open_box_keys()

    def test_shows_old_values_of_a_kept_config(self):
        _hk, dlg = self.dialog()
        self.assertEqual(dlg.form_now(), {'wp_server': False, 'wp_ask': False, 'fwd_auto_reroute': False, 'noroute_reroute': False,
                                          'noroute_block_days': 30, 'netx_change_update': True,
                                          'netx_change_quiet_min': 30, 'netx_tell_ip_links': False,
                                          'pn_auto_path_pn_only': True, 'pn_auto_path_days': 90,
                                          'route_auto': 0})                     # R83 A6: kept config = off

    def test_ok_writes_the_change_and_the_window_saves_it(self):
        _hk, dlg = self.dialog()
        dlg._vars['wp_server'].set(True)
        dlg._vars['noroute_block_days'].set('90')
        self.assertTrue(dlg.ok())
        self.assertNotIn('netx_change_update', self.win._pms_cfg)            # K1: untouched stays missing
        self.assertTrue(self.win.has_changes())
        self.win._ok_btn()
        cfg = self.bbs.apply_cfg.call_args[0][0]
        self.assertEqual((cfg['wp_server'], cfg['noroute_block_days']), (True, 90))
        self.assertNotIn('noroute_reroute', cfg)

    def test_cancel_writes_nothing(self):
        _hk, dlg = self.dialog()
        dlg._vars['noroute_reroute'].set(True)
        dlg.close()
        self.assertNotIn('noroute_reroute', self.win._pms_cfg)
        self.assertFalse(self.win.has_changes())

    def test_out_of_range_keeps_the_dialog(self):
        hk, dlg = self.dialog()
        for text in ('0', '366', 'x'):
            with self.subTest(text=text):
                dlg._vars['noroute_block_days'].set(text)
                self.assertFalse(dlg.ok())
                self.assertIs(hk._box_keys_win, dlg)
                self.assertIn('1-365', dlg._note.get())
        dlg._vars['noroute_block_days'].set('365')
        self.assertTrue(dlg.ok())                                           # counter test: the edge passes
        self.assertEqual(self.win._pms_cfg['noroute_block_days'], 365)
        self.assertIsNone(hk._box_keys_win)

    def test_autopath_keys(self):
        """ PRIO 185 G: the AutoPath group - written only when changed (K1), the days 1-3650 """
        hk, dlg = self.dialog()
        dlg._vars['pn_auto_path_days'].set('3651')
        self.assertFalse(dlg.ok())
        self.assertIn('1-3650', dlg._note.get())
        dlg._vars['pn_auto_path_days'].set('30')
        dlg._vars['pn_auto_path_pn_only'].set(False)
        self.assertTrue(dlg.ok())
        self.assertEqual((self.win._pms_cfg['pn_auto_path_days'], self.win._pms_cfg['pn_auto_path_pn_only']),
                         (30, False))
        self.assertIsNone(hk._box_keys_win)

    def test_one_at_a_time(self):
        hk, dlg = self.dialog()
        self.assertIs(hk.open_box_keys(), dlg)
        dlg.close()
        self.assertIsNot(hk.open_box_keys(), dlg)

    def test_button_text_and_tip(self):
        hk, _dlg = self.dialog()
        self.assertEqual(hk._box_keys_btn.cget('text'), hk._get('bbs_bk_btn'))


for _name in [n for n in dir(TestWindow) if n.startswith('test') and n not in BoxKeys.__dict__]:
    setattr(BoxKeys, _name, None)           # the tests of TestWindow run in their own module
del TestWindow


if __name__ == '__main__':
    unittest.main()
