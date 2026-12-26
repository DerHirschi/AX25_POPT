"""Block A S2 (GO DEV-Koordination 22.12., model DEV-BBS bbs/bbs_fwd_window.py): BBS settings, tab Routing -
time windows per partner (call / PN / bulletins), dialog, state 'waiting for window'. Calls MD<n>xxx only.
Needs a display (xvfb)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import time
import unittest
from tkinter import ttk
from types import SimpleNamespace

from cfg.default_config import getNew_BBS_cfg
from fnc.str_fnc import get_strTab
from tests.test_bbs_settings_bs3 import _partner, _tk_root
from bbs_settings_link import DirectLink

NIGHT = {'window_from': '22:00', 'window_to': '06:00', 'window_days': [0, 4]}


class TestWindows(unittest.TestCase):
    def setUp(self):
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        self.cfg = dict(getNew_BBS_cfg(), user='MD1BBS', fwd_bbs_cfg={
            'MD2BBS': _partner('MD2BBS', bl_window=dict(NIGHT)),
            'MD4BBS': _partner('MD4BBS', pn_fwd=False),
        })
        self.states = {}
        bbs = SimpleNamespace(get_partner_states=lambda: self.states)
        root_win = SimpleNamespace(style=None, get_root_pms_cfg=lambda: self.cfg, get_bbs_link=lambda: DirectLink(bbs))
        from gui.bbs_gui.bbs_settings.guiBBS_Routing_Settings import BBSRoutingSettings
        self.tab = BBSRoutingSettings(ttk.Notebook(self.root), root_win)
        self.tab.pack()
        self.addCleanup(self.tab.destroy_win)
        self.always = get_strTab('bbs_window_always', self.tab._lang, warning=False)

    def shown(self, field):
        return self.tab._win_text[field].cget('text')

    def dialog(self, field):
        dlg = self.tab._open_window_dialog(field)
        self.addCleanup(lambda: dlg.winfo_exists() and dlg.destroy())
        return dlg

    def test_rows_show_text_and_always(self):
        self.assertEqual(set(self.tab._win_text), {'conn_window', 'pn_window', 'bl_window'})
        self.assertEqual(self.shown('bl_window'), '22:00-06:00 MO,FR')
        self.assertEqual(self.shown('pn_window'), self.always)
        self.assertEqual(self.shown('conn_window'), self.always)
        self.assertFalse(self.tab.has_changes())

    def test_dialog_ok_goes_to_form_not_config(self):
        dlg = self.dialog('conn_window')
        dlg.v_from.set('8:00')
        dlg.v_to.set('20:00')
        dlg.day_vars[5].set(True)
        dlg.ok()
        self.assertFalse(dlg.winfo_exists())
        self.assertEqual(self.shown('conn_window'), '08:00-20:00 SA')
        self.assertFalse((self.cfg['fwd_bbs_cfg']['MD2BBS'].get('conn_window') or {}).get('window_from'))
        self.assertTrue(self.tab.has_changes())
        self.tab.save_config()
        self.assertEqual(self.cfg['fwd_bbs_cfg']['MD2BBS']['conn_window'],
                         {'window_from': '08:00', 'window_to': '20:00', 'window_days': [5]})

    def test_bad_time_and_from_without_to(self):
        for start, end in (('25:00', '06:00'), ('22:00', '')):
            dlg = self.dialog('pn_window')
            dlg.v_from.set(start)
            dlg.v_to.set(end)
            win, key = dlg.check()
            self.assertEqual(key, 'bbs_err_window', (start, end))
            dlg.ok()
            self.assertTrue(dlg.winfo_exists(), 'OK must not close with an error')
            dlg.destroy()
        self.assertEqual(self.shown('pn_window'), self.always)

    def test_days_only_and_always_are_valid(self):
        dlg = self.dialog('bl_window')
        dlg.always()
        self.assertEqual(dlg.check()[1], '')
        dlg.day_vars[6].set(True)
        dlg.ok()
        self.assertEqual(self.shown('bl_window'), 'SO')

    def test_cancel_keeps_value(self):
        dlg = self.dialog('bl_window')
        dlg.always()
        dlg.destroy()
        self.assertEqual(self.shown('bl_window'), '22:00-06:00 MO,FR')
        self.assertFalse(self.tab.has_changes())

    def test_one_dialog_only(self):
        dlg = self.dialog('bl_window')
        self.assertIs(self.tab._open_window_dialog('pn_window'), dlg)

    def test_partner_switch_keeps_window_input(self):
        dlg = self.dialog('pn_window')
        dlg.day_vars[2].set(True)
        dlg.ok()
        self.tab._select('MD4BBS')
        self.assertEqual(self.shown('pn_window'), self.always)
        self.tab._select('MD2BBS')
        self.assertEqual(self.shown('pn_window'), 'MI')

    def test_greyed_with_switch(self):
        self.tab._select('MD4BBS')                                          # pn_fwd off
        self.assertTrue(self.tab._widgets['pn_window'].instate(['disabled']))
        self.assertFalse(self.tab._widgets['bl_window'].instate(['disabled']))
        self.assertFalse(self.tab._widgets['conn_window'].instate(['disabled']))

    def test_state_waiting_for_window(self):
        self.tab.refresh_window_state()
        self.assertEqual(self.tab._win_state.cget('text'), '')
        opens = time.mktime(time.localtime()[:3] + (23, 0, 0, 0, 0, -1))
        self.states['MD2BBS'] = {'state': 'idle', 'window_wait': time.time() - 60,
                                 'window': {'conn_window': None, 'pn_window': None, 'bl_window': opens}}
        self.tab._link.on_bbs_changed('status')        # S3.4b point 4: kept until the event (or its age)
        self.tab.refresh_window_state()
        self.assertIn('23:00', self.tab._win_state.cget('text'))

    def test_state_window_old(self):
        """ U10 (Lücken-Audit R42): a wait over 24 h shows 'bbs_window_old' here, not only in the BBS log;
            the sentence wraps in every language """
        self.tab._call = 'MD2BBS'
        self.states['MD2BBS'] = {'state': 'idle', 'window_wait': time.time() - 25 * 3600,
                                 'window': {'conn_window': None, 'pn_window': None, 'bl_window': None}}
        self.tab._link.on_bbs_changed('status')        # S3.4b point 4: kept until the event (or its age)
        self.tab.refresh_window_state()
        want = get_strTab('bbs_window_old', self.tab._lang, warning=False).format('MD2BBS')
        self.assertIn(want, self.tab._win_state.cget('text'))
        from gui.bbs_gui.bbs_settings.guiBBS_Routing_Settings import STATE_WRAP
        for lang in range(11):
            self.tab._win_state.configure(text=get_strTab('bbs_window_old', lang, warning=False).format('MD2BBS'))
            self.root.update_idletasks()
            self.assertLessEqual(self.tab._win_state.winfo_reqwidth(), STATE_WRAP + 10, lang)

    def test_labels_and_tab(self):
        from gui.bbs_gui.bbs_settings import bbs_settings_save as bss
        for field in ('conn_window', 'pn_window', 'bl_window'):
            self.assertEqual(bss.tab_of(f'MD2BBS.{field}'), 'routing_settings')
            self.assertEqual(bss.LABEL_KEY[field], f'bbs_lbl_{field}')
        for lang in range(11):
            self.assertNotIn(get_strTab('gtab_win_change', lang, warning=False), ('', 'gtab_win_change'))


if __name__ == '__main__':
    unittest.main()
