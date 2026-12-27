"""PRIO 98 rest (R71, KOORDINATION; bbs_link.on_ready of DEV-BBS fc609f7a7): the BBS settings window no longer
waits for pw_check, axip_lookup and the first partner_states - the link answers "not yet" and calls on_ready(what)
in the Tk thread when the answer came. BBSSettingsMain hands it to its tabs (link_ready), the partner tab shows
then: 'pw' the password state of the shown partner, 'axip' the suggestion for an EMPTY host (a typed host stays),
'partner' the states of the list.
Counter checks: before the answer the password line says nothing (no false warning), a typed host is never
replaced, a tab that fails while closing does not stop the others. Calls MD<n>xxx, addresses 192.0.2.x only.
The GUI part needs a display (xvfb)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace

from gui.bbs_gui.bbs_settings import partner_model as pm
from log_assert import assert_no_logs

import test_bbs_settings_bs3 as _bs3
import test_gui_bbs_partner_r48 as _r48


class TestPartnerTab(_bs3._Base):
    def _tab(self, **partner):
        self.cfg['fwd_bbs_cfg']['MD2BBS'].update(partner)
        self.pw = None                                              # no answer yet
        self.lookup = dict(userdb=_r48.FakeUserDB(('', 0)), mh=_r48.FakeMH([]))
        self.root_win.get_has_bbs_pw = lambda: self.pw
        self.root_win.get_axip_lookup = lambda: self.lookup
        from gui.bbs_gui.bbs_settings.guiBBS_Partner_Settings import BBSPartnerSettings
        tab = BBSPartnerSettings(ttk.Notebook(self.root), self.root_win, popt_cfg=_bs3.FakePopt())
        self.addCleanup(tab.destroy_win)
        self.assertEqual(tab._call, 'MD2BBS')
        return tab

    def test_pw_state_when_the_answer_came(self):
        tab = self._tab()
        self.assertEqual(tab._pw_label.cget('text'), '')            # counter check: no warning before the answer
        self.pw = lambda call: call == 'MD2BBS'
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            tab.link_ready('pw')
        self.assertIn(tab._get('bbs_p_pw_present'), tab._pw_label.cget('text'))
        self.pw = lambda call: False
        tab.link_ready('pw')
        self.assertIn(tab._get('bbs_p_pw_missing'), tab._pw_label.cget('text'))

    def test_axip_suggestion_for_an_empty_host_only(self):
        tab = self._tab(port_id=3, noConnect=True, axip_add=('', 0))
        self.assertEqual(tab._vars['axip_host'].get(), '')
        self.lookup = dict(userdb=_r48.FakeUserDB(('', 0)), mh=_r48.FakeMH([_r48._mh('MD2BBS', '192.0.2.20', 10095)]))
        tab.link_ready('axip')
        self.assertEqual((tab._vars['axip_host'].get(), tab._vars['axip_port'].get()), ('192.0.2.20', '10095'))
        self.assertIn('MH', tab._axip_tip_text())

    def test_counter_check_typed_host_stays(self):
        tab = self._tab(port_id=3, noConnect=True, axip_add=('', 0))
        tab._vars['axip_host'].set('192.0.2.7')
        self.lookup = dict(userdb=_r48.FakeUserDB(('', 0)), mh=_r48.FakeMH([_r48._mh('MD2BBS', '192.0.2.20', 10095)]))
        tab.link_ready('axip')
        self.assertEqual(tab._vars['axip_host'].get(), '192.0.2.7')

    def test_partner_states_redrawn(self):
        tab = self._tab()
        new = dict(self.states, MD4BBS=dict(state='connected'))
        tab._states = lambda: new                                   # the kept entry of the link has the answer
        tab.link_ready('partner')
        row = next(r for r in pm.list_rows(self.cfg, new) if r['call'] == 'MD4BBS')
        self.assertEqual(tab._shown_state.get('MD4BBS'), tab._row_values(row))
        tab.link_ready('unknown')                                   # an unknown kind: nothing happens


class TestMainWindow(unittest.TestCase):
    def setUp(self):
        _bs3.TestWindow.setUp(self)

    def test_link_calls_the_window_and_the_tabs(self):
        self.assertEqual(self.win._bbs_link.on_ready, self.win._link_ready)
        got = []
        self.tab.link_ready = got.append
        bad = SimpleNamespace(link_ready=lambda _w: (_ for _ in ()).throw(tk.TclError('closing')))
        self.win._tab_list = dict(self.win._tab_list, bad=bad)     # counter check: a failing tab stops nothing
        order = ['bad'] + [k for k in self.win._tab_list if k != 'bad']
        self.win._tab_list = {k: self.win._tab_list[k] for k in order}
        self.win._link_ready('pw')
        self.assertEqual(got, ['pw'])


if __name__ == '__main__':
    unittest.main()
