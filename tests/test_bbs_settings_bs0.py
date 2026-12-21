"""PRIO 68 BS0: the BBS settings window must not lose data silently (findings F1-F5, F7-F9 of
DEV-Multicast/berichte/SKIZZE_PRIO68_BBS_EINSTELLUNGEN.md). Each test is red without its fix.
Calls MD<n>xxx only. Most tests run without a display (objects built with __new__, fake Tk variables);
the FWD tab test needs one (xvfb) and is skipped without."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from unittest import mock
from tkinter import ttk
from types import SimpleNamespace

from cfg.default_config import getNew_AUTOMAIL_task, getNew_BBS_FWD_cfg, getNew_BBS_REJ_cfg


class Var:
    """ stands for a tk.Variable """
    def __init__(self, value=''):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class Text:
    """ stands for a tk.Text """
    def __init__(self, text=''):
        self.text = text

    def get(self, *_args):
        return self.text + '\n'


def _tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as ex:   # no display
        raise unittest.SkipTest(f'no display: {ex}')
    root.withdraw()
    return root


class TestF1RoutingDelete(unittest.TestCase):
    """ Deleting the rule '#HH' must not delete the rule 'HH' (the first char was cut off every entry). """
    def test_rule_from_tag_only(self):
        from gui.bbs_gui.bbs_settings.guiBBS_Routing_Settings import rules_of_items
        items = [{'values': ['#HH'], 'tags': ['dummy', '_#HH']},
                 {'values': [815], 'tags': ['dummy', '_0815']},          # Tk gives '0815' as int 815
                 {'values': ['x'], 'tags': []}]
        self.assertEqual(rules_of_items(items), ['#HH', '0815'])

    def test_delete_takes_the_selected_rule_only(self):
        from gui.bbs_gui.bbs_settings import guiBBS_Routing_Settings as rs
        win = rs.BBSRoutingSettings.__new__(rs.BBSRoutingSettings)
        partner = dict(getNew_BBS_FWD_cfg(), pn_fwd_h_out=['#HH', 'HH', 'DEU'])
        win._pms_cfg = {'fwd_bbs_cfg': {'MD2BBS': partner}}
        win._update_all_trees = lambda: None
        selected = rs.rules_of_items([{'values': ['#HH'], 'tags': ['dummy', '_#HH']}])
        win._del_rule = ('pn_fwd_h_out', 'MD2BBS', selected)
        win._del_btn()
        self.assertEqual(partner['pn_fwd_h_out'], ['HH', 'DEU'])


class TestF2AutoMail(unittest.TestCase):
    """ A task without GUI variables did not count on: all tasks after it were dropped. """
    @staticmethod
    def _vars(sender, subject):
        return {'from_var': Var(sender), 'to_var': Var('MD3CCC@MD2BBS'), 'subject_var': Var(subject),
                'msg_typ_var': Var('P'), 'text_ent': Text('Text'), 'conf_enc_var': Var('UTF-8'),
                'env_vars_var': Var(False), 'scheduler_cfg_var': {}}

    def test_tasks_after_a_missing_one_stay(self):
        from gui.bbs_gui.bbs_settings import guiBBS_AutoMail_Settings as am
        win = am.BBSAutoMailSettings.__new__(am.BBSAutoMailSettings)
        win._logTag = 'test: '
        win._pms_cfg = {'user': 'MD1BBS', 'regio': '#TST.DEU.EU'}
        tasks = [getNew_AUTOMAIL_task() for _ in range(3)]
        tasks[0]['marker'] = 'kept as it was'
        win._autoMail_tasks = tasks
        win._gui_vars = {1: self._vars('MD1AAA', 'one'), 2: self._vars('MD2AAA', 'two')}     # no vars for 0
        with self.assertLogs('PoPT', 'ERROR'):
            win._save_cfg()
        self.assertEqual(len(win._autoMail_tasks), 3)
        self.assertEqual(win._autoMail_tasks[0]['marker'], 'kept as it was')
        self.assertEqual(win._autoMail_tasks[1]['msg_conf']['subject'], 'one')
        self.assertEqual(win._autoMail_tasks[2]['msg_conf']['sender'], 'MD2AAA')


class TestF7F8General(unittest.TestCase):
    def _win(self, user, bbs_obj=None):
        from gui.bbs_gui.bbs_settings import guiBBS_General_Settings as gs
        win = gs.BBSGeneralSettings.__new__(gs.BBSGeneralSettings)
        win._getTabStr = lambda key: key
        win._bbs_obj = bbs_obj
        win._pms_cfg = {'user': 'MD1BBS', 'regio': '', 'local_dist': []}
        win._own_call_var = Var(user)
        win._own_regio_var = Var('#tst.deu.eu')
        win._sysop_call_var = Var('MD2XYZ')
        win._singleConn_var = Var(True)
        win._autoConn_var = Var(True)
        win._bin_mode_var = Var(True)
        win._bbs_mode_var = Var(False)
        win._pnAutoPath_var = Var('2')
        win._localDistr_var = Var('LOCAL HOME')
        win._localTheme_var = Var('')
        win._blockBBS_var = Var('')
        win._blockCALL_var = Var('MD9SPM')
        win._bid_var = Var()
        win._bid_ent_var = Var()
        return win

    def test_invalid_call_keeps_the_other_fields(self):
        win = self._win('MD1BBS-99')
        self.assertFalse(win.save_config())
        self.assertIn('MD1BBS-99', win.save_note)                 # said, not silent
        self.assertEqual(win._pms_cfg['user'], 'MD1BBS')          # old call kept
        self.assertEqual(win._pms_cfg['regio'], '#TST.DEU.EU')    # the rest is saved
        self.assertEqual(win._pms_cfg['local_dist'], ['LOCAL', 'HOME'])
        self.assertEqual(win._pms_cfg['block_call'], ['MD9SPM'])
        self.assertEqual(win._pms_cfg['pn_auto_path'], 2)

    def test_valid_call(self):
        win = self._win('md4bbs')
        self.assertTrue(win.save_config())
        self.assertEqual(win.save_note, '')
        self.assertEqual(win._pms_cfg['user'], 'MD4BBS')

    def test_no_bbs_running(self):
        win = self._win('MD1BBS', bbs_obj=None)
        win._get_BID()                                            # no AttributeError
        self.assertEqual(win._bid_var.get(), 'MID: -')
        win._bid_ent_var.set('12')
        win._set_MID()


class TestF9RejectDelete(unittest.TestCase):
    """ Delete went by the shown values; Tk gives '0815' as int, the rule was then 'not found'. """
    def test_delete_by_row_id(self):
        from gui.bbs_gui.bbs_settings import guiBBS_Reject_Settings as rj
        win = rj.BBSRejectSettings.__new__(rj.BBSRejectSettings)
        win._logTag = 'test: '
        rule_a = dict(getNew_BBS_REJ_cfg(), from_call='MD5AAA', bid='0815')
        rule_b = dict(getNew_BBS_REJ_cfg(), from_call='MD6BBB')
        win._rej_tab = [rule_a, rule_b]
        win._pms_cfg = {'reject_tab': win._rej_tab}
        win.update_win = lambda: None
        win._selected_items = ['0']                               # tree row id = index in reject_tab
        win._del_btn()
        self.assertEqual(win._rej_tab, [rule_b])

    def test_delete_rows(self):
        from gui.bbs_gui.bbs_settings.guiBBS_Reject_Settings import delete_rows
        tab = ['a', 'b', 'c']
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertEqual(delete_rows(tab, ['2', '0', '7', 'x']), 2)
        self.assertEqual(tab, ['b'])
        self.assertEqual(delete_rows(None, ['0']), 0)


class TestF5Dialogs(unittest.TestCase):
    def test_conn_script_delete_selected_and_save(self):
        from gui.bbs_gui.bbs_settings.guiBBS_ConnScript_add import save_script, without_rows
        script = [{'cmd': 'c md2nod', 'dest_call': 'MD2NOD', 'wait': 0},
                  {'cmd': 'm', 'dest_call': 'MD2BBS', 'wait': 0}]
        self.assertEqual(without_rows(script, ['0']), script[1:])         # the selected line, not the last
        self.assertEqual(without_rows(script, []), script)
        pms_cfg = {'fwd_bbs_cfg': {'MD2BBS': getNew_BBS_FWD_cfg()}}
        self.assertTrue(save_script(pms_cfg, 'MD2BBS', script))
        self.assertEqual(pms_cfg['fwd_bbs_cfg']['MD2BBS']['conn_script'], script)
        self.assertFalse(save_script(pms_cfg, 'NOCALL', script))          # no throw-away dict
        self.assertNotIn('NOCALL', pms_cfg['fwd_bbs_cfg'])

    def _rule_win(self, pms_cfg, call, text):
        from gui.bbs_gui.bbs_settings import guiBBS_R_Settings_add_rule as ra
        win = ra.BBS_addRuleWin.__new__(ra.BBS_addRuleWin)
        win._logTag = 'test: '
        win._getTabStr = lambda key: key
        win._pms_cfg = pms_cfg
        win._dest_call = call
        win._rule_opt = 0
        win._opt_var = Var('H')
        win._ent_var = Var(text)
        notes = []
        win._root_win = SimpleNamespace(update_tabs=lambda: None, sysMsg_to_monitor=notes.append)
        win.destroy_win = lambda: notes.append('closed')
        return win, notes

    def test_routing_rule_goes_into_the_partner(self):
        pms_cfg = {'fwd_bbs_cfg': {'MD2BBS': getNew_BBS_FWD_cfg()}}
        win, _notes = self._rule_win(pms_cfg, 'MD2BBS', '#hh')
        win._save_btn()
        win._save_btn()                                                   # no double entry
        self.assertEqual(pms_cfg['fwd_bbs_cfg']['MD2BBS']['pn_fwd_h_out'], ['#HH'])

    def test_routing_rule_unknown_partner_is_said(self):
        pms_cfg = {'fwd_bbs_cfg': {}}
        win, notes = self._rule_win(pms_cfg, 'MD7NEW', '#HH')
        with self.assertLogs('PoPT', 'WARNING'):
            win._save_btn()
        self.assertTrue(any('MD7NEW' in str(n) for n in notes))
        self.assertEqual(pms_cfg['fwd_bbs_cfg'], {})

    def test_empty_rule_not_added(self):
        pms_cfg = {'fwd_bbs_cfg': {'MD2BBS': getNew_BBS_FWD_cfg()}}
        win, notes = self._rule_win(pms_cfg, 'MD2BBS', '  ')
        win._save_btn()
        self.assertEqual(pms_cfg['fwd_bbs_cfg']['MD2BBS']['pn_fwd_h_out'], [])
        self.assertNotIn('closed', notes)                                 # dialog stays open


class TestF4SaveOrder(unittest.TestCase):
    """ A changed partner list rebuilt the routing tab during the save, before its values were read. """
    def test_routing_tab_saved_before_rebuild(self):
        from gui.bbs_gui.bbs_settings import guiBBS_Settings_Main as sm
        win = sm.BBSSettingsMain.__new__(sm.BBSSettingsMain)
        events = []
        win._getTabStr = lambda key: key
        win._root_win = SimpleNamespace(sysMsg_to_monitor=lambda msg: None)
        win._bbs_obj = None
        win._pms_cfg = {'fwd_bbs_cfg': {'MD2BBS': getNew_BBS_FWD_cfg()}}

        class Fwd:
            def save_config(tab_self):
                win.set_fwdBBS_cfg('MD3BBS', getNew_BBS_FWD_cfg())       # new partner -> rebuild
                events.append('fwd saved')
                return True

        class Routing:
            def save_config(tab_self):
                events.append('routing saved')
                return True

            def destroy_win(tab_self):
                events.append('routing rebuilt')

            def winfo_children(tab_self):
                return []

            def destroy(tab_self):
                pass

        win._tab_list = {'fwd_settings': Fwd(), 'routing_settings': Routing()}
        win._win_tab = {'routing_settings': lambda *_a: Routing()}
        win._tabControl = SimpleNamespace(index=lambda *_a: 0, insert=lambda *_a, **_k: None,
                                          select=lambda *_a: None)
        with mock.patch.object(sm, 'POPT_CFG') as cfg:
            cfg.get_BBS_cfg.return_value = {}
            win._save_cfg()
        self.assertEqual(events, ['fwd saved', 'routing saved', 'routing rebuilt'])
        self.assertIn('MD3BBS', win._pms_cfg['fwd_bbs_cfg'])


class TestF3FwdTab(unittest.TestCase):
    """ Renaming a partner lost it (saved under the old key, then deleted); an invalid field skipped it silently;
        a new partner (tab NOCALL) was only taken by the tab's own button. Needs a display (xvfb). """
    def setUp(self):
        from gui.bbs_gui.bbs_settings.guiBBS_FWD_Settings import BBS_FWD_Settings
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        cfg = dict(getNew_BBS_FWD_cfg(), dest_call='MD7BOX', port_id=0, pn_fwd_h_out=['#HH'])
        self.pms_cfg = {'fwd_bbs_cfg': {'MD7BOX': cfg}}
        fwd = self.pms_cfg['fwd_bbs_cfg']
        root_win = SimpleNamespace(style=None, add_win=None,
                                   get_popt_handler=lambda: SimpleNamespace(get_all_ports=lambda: {0: None}),
                                   get_root_pms_cfg=lambda: self.pms_cfg,
                                   set_fwdBBS_cfg=lambda k, c: fwd.__setitem__(k, dict(c)),
                                   del_fwdBBS_cfg=lambda k: fwd.pop(k, None),
                                   sysMsg_to_monitor=lambda msg: None)
        self.win = BBS_FWD_Settings(ttk.Notebook(self.root), root_win)

    def test_rename_keeps_the_partner(self):
        self.win._bbs_vars['MD7BOX']['dest_call_var'].set('md8box')
        self.assertTrue(self.win.save_config())
        fwd = self.pms_cfg['fwd_bbs_cfg']
        self.assertEqual(list(fwd), ['MD8BOX'])
        self.assertEqual(fwd['MD8BOX']['dest_call'], 'MD8BOX')
        self.assertEqual(fwd['MD8BOX']['pn_fwd_h_out'], ['#HH'])          # its routing stays with it
        texts = [self.win._tabctl.tab(t, 'text') for t in self.win._tabctl.tabs()]
        self.assertIn('MD8BOX', texts)

    def test_invalid_port_is_said(self):
        self.win._bbs_vars['MD7BOX']['port_id_var'].set('x')
        self.win._bbs_vars['MD7BOX']['regio_var'].set('#NEW')
        self.assertFalse(self.win.save_config())
        self.assertIn('MD7BOX', self.win.save_note)
        self.assertEqual(self.pms_cfg['fwd_bbs_cfg']['MD7BOX']['regio'], '')      # old values kept

    def test_empty_axip_port_is_zero(self):
        self.win._bbs_vars['MD7BOX']['axip_port_var'].set('')
        self.win._bbs_vars['MD7BOX']['regio_var'].set('#tst')
        self.assertTrue(self.win.save_config())
        self.assertEqual(self.pms_cfg['fwd_bbs_cfg']['MD7BOX']['regio'], '#TST')

    def test_new_partner_by_main_save(self):
        self.win._add_new_homeBBS_tab()
        self.win._bbs_vars['NOCALL']['dest_call_var'].set('MD9NEW')
        self.assertTrue(self.win.save_config())
        self.assertIn('MD9NEW', self.pms_cfg['fwd_bbs_cfg'])
        self.assertIn('MD7BOX', self.pms_cfg['fwd_bbs_cfg'])
        self.assertNotIn('NOCALL', self.pms_cfg['fwd_bbs_cfg'])         # never a partner 'NOCALL' (BBS>MULTICAST-2)

    def test_new_partner_without_valid_call_is_said_not_saved(self):
        self.win._add_new_homeBBS_tab()
        self.win._bbs_vars['NOCALL']['regio_var'].set('#TST')
        self.assertFalse(self.win.save_config())                          # call still NOCALL
        self.assertIn('NOCALL', self.win.save_note)
        self.win._bbs_vars['NOCALL']['dest_call_var'].set('MD1-99')
        self.assertFalse(self.win.save_config())
        self.assertIn('MD1-99', self.win.save_note)
        self.assertEqual(list(self.pms_cfg['fwd_bbs_cfg']), ['MD7BOX'])

    def test_rename_onto_an_existing_partner_is_refused(self):
        self.win._add_new_homeBBS_tab()
        self.win._bbs_vars['NOCALL']['dest_call_var'].set('MD7BOX')
        self.assertFalse(self.win.save_config())
        self.assertEqual(list(self.pms_cfg['fwd_bbs_cfg']), ['MD7BOX'])


if __name__ == '__main__':
    unittest.main()
