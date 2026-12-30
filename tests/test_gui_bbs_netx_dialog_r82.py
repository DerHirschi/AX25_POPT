"""
KOORDINATION>BBS-262 a: the window 'NETX exchange' of a partner with WP asking (wp_ask_auto, wp_ask_gap_h, 'For all
partners') and the NETX switches (netx, routes, links, interval; netx_udb hidden). OK writes into the window config
(K1: only a change), Cancel drops everything - also 'For all partners'; a bad gap keeps the window open. Calls
MD<n>xxx only. Needs xvfb.
"""
import unittest

import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
from tests.test_gui_bbs_netx_t1_r79 import _Tab


class Dialog(_Tab):
    def entry(self, call='MD2BBS'):
        return self.cfg['fwd_bbs_cfg'][call]

    def test_netx_kinds_only_while_the_switch_is_on(self):
        dlg = self.open()
        self.assertFalse(dlg.form_now()['netx'])
        self.assertTrue(dlg._chk_routes.instate(['disabled']))
        self.assertEqual(str(dlg._netx_combo.cget('state')), 'disabled')
        dlg._netx.set(True)
        dlg._netx_changed()
        self.assertFalse(dlg._chk_routes.instate(['disabled']))
        self.assertEqual(str(dlg._netx_combo.cget('state')), 'readonly')

    def test_ok_writes_netx_and_wp_asking(self):
        dlg = self.open()
        dlg._netx.set(True)
        dlg._routes.set(True)
        dlg._netx_iv.set(dlg._tr('bbs_netx_monthly'))
        dlg._ask.set(True)
        dlg._gap.set('12')
        self.assertTrue(dlg.ok())
        e = self.entry()
        self.assertEqual((e['netx'], e['netx_routes'], e['netx_interval'], e['wp_ask_auto'], e['wp_ask_gap_h']),
                         (True, True, 'monthly', True, 12))
        self.assertNotIn('netx_links', e)                                  # K1: untouched stays missing
        self.assertNotIn('netx_udb', e)
        self.assertTrue(self.tab.has_changes())

    def test_bad_gap_keeps_the_window(self):
        dlg = self.open()
        for text in ('0', '169', 'x', ''):
            with self.subTest(text=text):
                dlg._gap.set(text)
                self.assertFalse(dlg.ok())
                self.assertIs(self.tab._netx_win, dlg)
                self.assertIn(dlg._tr('bbs_err_k1_range'), dlg._note.get())
        self.assertNotIn('wp_ask_gap_h', self.entry())
        dlg._gap.set('168')
        self.assertTrue(dlg.ok())                                          # counter test: the edge passes
        self.assertEqual(self.entry()['wp_ask_gap_h'], 168)

    def test_for_all_partners_and_cancel_puts_back(self):
        dlg = self.open()
        dlg._ask.set(True)
        self.assertEqual(dlg.ask_all(), ['MD2BBS', 'MD4BBS'])
        self.assertTrue(all(e['wp_ask_auto'] is True for e in self.cfg['fwd_bbs_cfg'].values()))
        self.assertIn('2', dlg._note.get())
        dlg.close()                                                        # Cancel: nothing of it stays
        self.assertTrue(all('wp_ask_auto' not in e for e in self.cfg['fwd_bbs_cfg'].values()))
        self.assertFalse(self.tab.has_changes())

    def test_for_all_partners_kept_with_ok(self):
        dlg = self.open()
        dlg._ask.set(True)
        dlg.ask_all()
        dlg.ok()
        self.assertTrue(self.entry('MD4BBS')['wp_ask_auto'])
        self.assertTrue(self.tab.has_changes())

    def test_udb_switch_r83(self):
        """ R83 A6: the switch netx_udb is there, shut while NETX is off, OK writes it """
        dlg = self.open()
        self.assertTrue(dlg._chk_udb.instate(['disabled']))
        self.assertEqual(str(dlg._chk_udb.cget('text')), dlg._tr('bbs_netx_udb'))
        dlg._netx.set(True)
        dlg._netx_changed()
        self.assertFalse(dlg._chk_udb.instate(['disabled']))
        dlg._udb.set(True)
        self.assertTrue(dlg.ok())
        self.assertIs(self.entry()['netx_udb'], True)


if __name__ == '__main__':
    unittest.main()
