"""PRIO 68 BS0: the BBS settings window must not lose data silently (findings F1-F5, F7-F9 of
DEV-Multicast/berichte/SKIZZE_PRIO68_BBS_EINSTELLUNGEN.md). Each test is red without its fix.
Calls MD<n>xxx only. Most tests run without a display (objects built with __new__, fake Tk variables);
the FWD tab test needs one (xvfb) and is skipped without."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from unittest import mock

from bbs_settings_link import DirectLink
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


# F1 (deleting '#HH' deleted 'HH') and the 'add rule' window: since BS4 the routing tab edits the lists as text on
# routing_model, no tree tags and no rule window any more - see tests/test_bbs_settings_bs4.py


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


# F7/F8 (tab General): since BS2 the tab is a view of general_model, see tests/test_bbs_settings_bs2.py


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


class TestF4SaveOrder(unittest.TestCase):
    """ A changed partner list rebuilt the routing tab during the save, before its values were read. """
    def test_routing_tab_saved_before_rebuild(self):
        from gui.bbs_gui.bbs_settings import guiBBS_Settings_Main as sm
        win = sm.BBSSettingsMain.__new__(sm.BBSSettingsMain)
        events = []
        win._getTabStr = lambda key: key
        win._root_win = SimpleNamespace(sysMsg_to_monitor=lambda msg: None)

        win._pms_cfg = {'fwd_bbs_cfg': {'MD2BBS': getNew_BBS_FWD_cfg()}}

        class Fwd:
            def save_config(tab_self):
                win._pms_cfg['fwd_bbs_cfg']['MD3BBS'] = getNew_BBS_FWD_cfg()     # new partner -> rebuild
                win.partners_changed()
                events.append('fwd saved')
                return True

        class Routing:
            def save_config(tab_self):
                events.append('routing saved')
                return True

            def partners_changed(tab_self):                         # BS4: follows, no rebuild
                events.append('routing follows')

        win._tab_list = {'fwd_settings': Fwd(), 'routing_settings': Routing()}
        win._tabControl = SimpleNamespace(index=lambda *_a: 0, insert=lambda *_a, **_k: None,
                                          select=lambda *_a: None)
        win._msg_label = SimpleNamespace(configure=lambda **_k: None)
        win._lang = 1
        win._current_tab = lambda: ''
        win.title = lambda *_a: 'BBS'
        bbs = mock.Mock()
        bbs.apply_cfg.return_value = (True, [], False)
        win._bbs_link = DirectLink(bbs)                             # BS2: one apply (bbs.cfg_apply, BBS-116)
        win.winfo_exists = lambda: True
        with mock.patch.object(sm, 'POPT_CFG'):
            self.assertTrue(win._save_cfg())
        bbs.apply_cfg.assert_called_once()
        self.assertEqual(events, ['fwd saved', 'routing saved', 'routing follows'])
        self.assertIn('MD3BBS', win._pms_cfg['fwd_bbs_cfg'])


# F3 (tab Forward: rename, NOCALL, invalid fields): since BS3 the partner list + editor on partner_model,
# see tests/test_bbs_settings_bs3.py and tests/test_bbs_partner_model.py (DEV-BBS)


if __name__ == '__main__':
    unittest.main()
