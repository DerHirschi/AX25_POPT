"""PRIO 87 R7 (user decision N146, KOORDINATION R66): a route audit suggestion ('apply' of core/route_audit/rules.py)
as a draft in the BBS settings window - draft_model (Tk-free), BBSSettingsMain.take_draft and
settings_draft.open_bbs_settings_draft. Nothing is saved before the sysop's Save; Cancel drops it. Calls MD<n>xxx."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import copy
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from cfg.default_config import getNew_BBS_FWD_cfg
from gui.bbs_gui.bbs_settings import draft_model as dm

PAUSE = {'owner': 'bbs', 'action': 'pause_partner', 'args': {'partner': 'MD2BBS'}, 'undo_hint_key': 'ra_s_b_undo'}
ROUTE = {'owner': 'bbs', 'action': 'route_rule', 'args': {'dest': 'MD5BBS', 'region': '#TST.DEU.EU',
                                                          'partner': 'MD3BBS'}, 'undo_hint_key': 'ra_s_b_undo'}


def partners():
    return {call: dict(getNew_BBS_FWD_cfg(), dest_call=call, port_id=0, regio='#TST.DEU.EU')
            for call in ('MD2BBS', 'MD3BBS')}


def with_args(apply, **args):
    return dict(apply, args=dict(apply['args'], **args))


class TestDraftModel(unittest.TestCase):
    def setUp(self):
        self.cfg = {'fwd_bbs_cfg': partners()}

    def test_the_two_drafts(self):
        self.assertEqual(dm.check(PAUSE, self.cfg), ({'action': dm.PAUSE, 'tab': 'fwd_settings',
                                                      'partner': 'MD2BBS', 'dest': '', 'region': ''}, ''))
        self.assertEqual(dm.check(ROUTE, self.cfg), ({'action': dm.ROUTE, 'tab': 'routing_settings',
                                                      'partner': 'MD3BBS', 'dest': 'MD5BBS',
                                                      'region': '#TST.DEU.EU'}, ''))
        self.assertEqual(dm.check(with_args(PAUSE, partner='md2bbs-1'), self.cfg)[0]['partner'], 'MD2BBS')

    def test_refused(self):
        cases = [(None, dm.BAD), ('x', dm.BAD), (dict(PAUSE, owner='netrom'), dm.BAD),
                 (dict(PAUSE, action='new_partner'), dm.BAD), (dict(PAUSE, args=None), dm.BAD),
                 (with_args(ROUTE, partner=''), dm.NO_PARTNER),
                 (with_args(PAUSE, partner='MD9BBS'), dm.UNKNOWN), (with_args(PAUSE, partner='NOCALL'), dm.UNKNOWN),
                 (with_args(ROUTE, dest='not a call'), dm.BAD_DEST), (with_args(ROUTE, dest=''), dm.BAD_DEST),
                 (with_args(ROUTE, dest='MD3BBS'), dm.BAD_DEST)]
        for apply, reason in cases:
            self.assertEqual(dm.check(apply, self.cfg), (None, reason), apply)
        self.assertEqual(dm.check(PAUSE, {}), (None, dm.UNKNOWN))
        for key in dm.REASONS + ('bbs_draft_form_errors', 'bbs_draft_other_window', 'bbs_draft_already'):
            from fnc.str_fnc import get_strTab
            for lang in range(11):
                self.assertNotEqual(get_strTab(key, lang, warning=False), key, (key, lang))

    def test_pause_form(self):
        self.assertEqual(dm.pause_form({'noConnect': False, 'bin_mode': True}),
                         ({'noConnect': True, 'bin_mode': True}, True))
        self.assertEqual(dm.pause_form({'noConnect': True}), ({'noConnect': True}, False))

    def test_route_form(self):
        form = {'pn_fwd_bbs_out': 'MD7BBS', 'pn_fwd_not_bbs_out': 'MD5BBS, MD6BBS', 'pn_fwd': False, 'bl_fwd': True}
        new, changed = dm.route_form(form, 'md5bbs')
        self.assertTrue(changed)
        self.assertEqual(new, {'pn_fwd_bbs_out': 'MD7BBS\nMD5BBS', 'pn_fwd_not_bbs_out': 'MD6BBS', 'pn_fwd': True,
                               'bl_fwd': True})
        self.assertEqual(dm.route_form(new, 'MD5BBS'), (new, False))
        self.assertEqual(form['pn_fwd_bbs_out'], 'MD7BBS')                  # the given form is not changed


class TestWindowDraft(unittest.TestCase):
    def setUp(self):
        from test_bbs_settings_bs2 import _cfg, _tk_root
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        from cfg.popt_config import POPT_CFG
        old = POPT_CFG.get_BBS_cfg()
        self.addCleanup(POPT_CFG.set_BBS_cfg, old)
        POPT_CFG.set_BBS_cfg(_cfg(fwd_bbs_cfg=partners()))
        self.saved_cfg = copy.deepcopy(POPT_CFG.get_BBS_cfg())
        save = mock.patch.object(POPT_CFG, 'request_save', create=True)
        save.start()
        self.addCleanup(save.stop)
        ports = mock.patch.object(POPT_CFG, 'get_port_CFGs',
                                  return_value={0: {'parm_PortTyp': 'KISSTCP', 'parm_PortName': 'TST2m'}})
        ports.start()
        self.addCleanup(ports.stop)
        self.bbs = mock.Mock()
        self.bbs.apply_cfg.return_value = (True, [], False)
        self.bbs.get_bid.return_value = 7
        self.bbs.get_partner_states.return_value = {}
        self.manager = SimpleNamespace(settings_win=None, opened=[])
        self.manager.open_settings_window = self._open
        self.root_win = SimpleNamespace(main_win=self.root, style=ttk.Style(self.root), style_name='default',
                                        toplevel_manager=self.manager, sysMsg_to_monitor=lambda _t: None)

    def _open(self, key):
        from bbs_settings_link import open_settings_main
        from gui.bbs_gui.bbs_settings.guiBBS_Settings_Main import BBSSettingsMain
        self.manager.opened.append(key)
        win = open_settings_main(BBSSettingsMain, self.root_win, self.bbs)
        self.addCleanup(lambda: win.winfo_exists() and win.destroy())

    def open(self, apply):
        from gui.bbs_gui.bbs_settings.settings_draft import open_bbs_settings_draft
        res = open_bbs_settings_draft(self.root_win, apply)
        self.root.update()
        return res, self.manager.settings_win

    def shown(self, win):
        return win.nametowidget(win._tabControl.select())

    def test_pause_draft_fills_the_partner_and_saves_only_on_save(self):
        res, win = self.open(PAUSE)
        self.assertEqual(res, (True, ''))
        self.assertEqual(self.manager.opened, ['pms_all_sett'])
        tab = win._tab_list['fwd_settings']
        self.assertIs(self.shown(win), tab)
        self.assertEqual(tab._call, 'MD2BBS')
        self.assertTrue(tab._vars['noConnect'].get())
        self.assertIn('MD2BBS', win._msg_label.cget('text'))
        self.assertTrue(win.has_changes())
        from cfg.popt_config import POPT_CFG
        self.assertEqual(POPT_CFG.get_BBS_cfg(), self.saved_cfg)            # nothing saved yet
        self.assertFalse(win._pms_cfg['fwd_bbs_cfg']['MD2BBS']['noConnect'])  # only the form
        self.bbs.apply_cfg.assert_not_called()
        win._save_btn()
        self.root.update()
        sent = self.bbs.apply_cfg.call_args[0][0]['fwd_bbs_cfg']
        self.assertTrue(sent['MD2BBS']['noConnect'])
        self.assertFalse(sent['MD3BBS']['noConnect'])

    def test_route_draft_fills_the_routing_form(self):
        res, win = self.open(ROUTE)
        self.assertEqual(res, (True, ''))
        tab = win._tab_list['routing_settings']
        self.assertIs(self.shown(win), tab)
        self.assertEqual(tab._call, 'MD3BBS')
        self.assertEqual(tab.form_now()['pn_fwd_bbs_out'], 'MD5BBS')
        self.assertTrue(win.has_changes())
        self.assertIn('MD5BBS', win._msg_label.cget('text'))
        win._save_btn()
        self.root.update()
        sent = self.bbs.apply_cfg.call_args[0][0]['fwd_bbs_cfg']
        self.assertEqual(sent['MD3BBS']['pn_fwd_bbs_out'], ['MD5BBS'])
        self.assertEqual(sent['MD2BBS']['pn_fwd_bbs_out'], [])

    def test_cancel_drops_the_draft(self):
        _res, win = self.open(PAUSE)
        with mock.patch('gui.bbs_gui.bbs_settings.guiBBS_Settings_Main.messagebox.askyesno',
                        return_value=True) as ask:
            win._abort_btn()
        ask.assert_called_once()                                            # a change: Cancel asks
        self.assertFalse(win.winfo_exists())
        self.bbs.apply_cfg.assert_not_called()
        from cfg.popt_config import POPT_CFG
        self.assertEqual(POPT_CFG.get_BBS_cfg(), self.saved_cfg)

    def test_open_window_keeps_its_input(self):
        self._open('pms_all_sett')
        win = self.manager.settings_win
        win._tab_list['general_settings']._vars['regio'].set('#HH.DEU.EU')
        res, same = self.open(PAUSE)
        self.assertEqual(res, (True, ''))
        self.assertIs(same, win)
        self.assertEqual(self.manager.opened, ['pms_all_sett'])             # not opened twice
        self.assertEqual(win._tab_list['general_settings']._vars['regio'].get(), '#HH.DEU.EU')

    def test_already_set_is_said(self):
        from cfg.popt_config import POPT_CFG
        cfg = POPT_CFG.get_BBS_cfg()
        cfg['fwd_bbs_cfg']['MD2BBS']['noConnect'] = True
        POPT_CFG.set_BBS_cfg(cfg)
        res, win = self.open(PAUSE)
        self.assertEqual(res, (True, 'bbs_draft_already'))
        self.assertFalse(win.has_changes())

    def test_refused_opens_nothing(self):
        for apply, reason in ((with_args(PAUSE, partner='MD9BBS'), dm.UNKNOWN), ({'owner': 'aprs'}, dm.BAD),
                              (with_args(ROUTE, partner=''), dm.NO_PARTNER)):
            self.assertEqual(self.open(apply), ((False, reason), None))
        self.assertEqual(self.manager.opened, [])

    def test_other_settings_window_open(self):
        import tkinter as tk
        other = tk.Toplevel(self.root)
        self.addCleanup(other.destroy)
        self.manager.settings_win = other
        res, _win = self.open(PAUSE)
        self.assertEqual(res, (False, 'bbs_draft_other_window'))
        self.assertEqual(self.manager.opened, [])

    def test_editor_errors_stay(self):
        self._open('pms_all_sett')
        win = self.manager.settings_win
        tab = win._tab_list['fwd_settings']
        tab._select('MD3BBS')
        tab._vars['t_o_dead_conn'].set('x')                               # an input error in the shown partner
        res, _same = self.open(PAUSE)
        self.assertEqual(res, (False, 'bbs_draft_form_errors'))
        self.assertEqual(tab._call, 'MD3BBS')
        self.assertIn(win._getTabStr('bbs_draft_form_errors'), win._msg_label.cget('text'))


    def test_routing_editor_errors_stay(self):
        """ Security-364 KANN: the routing tab refuses like the partner tab when the shown partner has errors;
            counter: the same draft for the shown partner itself is taken """
        self._open('pms_all_sett')
        win = self.manager.settings_win
        tab = win._tab_list['routing_settings']
        tab._select('MD2BBS')
        text = tab._texts['pn_fwd_bbs_out']
        text.insert('end', 'MD!!X')                                         # an input error in the shown partner
        res, _same = self.open(ROUTE)
        self.assertEqual(res, (False, 'bbs_draft_form_errors'))
        self.assertEqual(tab._call, 'MD2BBS')
        self.assertIn('MD!!X', text.get('1.0', 'end-1c'))                   # the input stays
        self.assertIn(win._getTabStr('bbs_draft_form_errors'), win._msg_label.cget('text'))
        res, _same = self.open(with_args(ROUTE, partner='MD2BBS'))
        self.assertEqual(res[0], True)

if __name__ == '__main__':
    unittest.main()
