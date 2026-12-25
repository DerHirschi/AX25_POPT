"""BBS-hunt R65 (KOORDINATION, find 1): the mail footer switch of the tab General is written only after the window's
bbs.cfg_apply went through (BBSSettingsMain._save_own -> BBSGeneralSettings.save_own). A tab error or a refused apply
writes nothing of it; OK closes the window only when cfg.set answered; a failed cfg.set (StaleVersion) is said and
the window stays open. Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import copy
import time
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from bbs_settings_link import open_settings_main
from test_bbs_settings_bs2 import _TabBase, _cfg

ON = {'on': True, 'full_version': True, 'machine': True, 'bl': False, 'auto': True, 'extra': ''}


class TestFooterSavedAfterApply(_TabBase):
    def setUp(self):
        super().setUp()
        from cfg.popt_config import POPT_CFG
        from gui.bbs_gui.bbs_settings.guiBBS_Settings_Main import BBSSettingsMain
        self.cfg = POPT_CFG
        old = POPT_CFG.get_BBS_cfg()
        self.addCleanup(POPT_CFG.set_BBS_cfg, old)
        POPT_CFG.set_BBS_cfg(_cfg())
        patch = mock.patch.dict(POPT_CFG._config, {'pms_footer': copy.deepcopy(ON)})
        patch.start()
        self.addCleanup(patch.stop)
        save = mock.patch.object(POPT_CFG, 'request_save', create=True)
        save.start()
        self.addCleanup(save.stop)
        self.bbs = mock.Mock()
        self.bbs.apply_cfg.return_value = (True, [], False)
        self.bbs.get_bid.return_value = 7
        self.notes = []
        self.manager = SimpleNamespace(settings_win=None)
        root_win = SimpleNamespace(main_win=self.root, style=ttk.Style(self.root), style_name='default',
                                   toplevel_manager=self.manager, sysMsg_to_monitor=self.notes.append)
        self.win = open_settings_main(BBSSettingsMain, root_win, self.bbs)
        self.addCleanup(lambda: self.win.winfo_exists() and self.win.destroy())
        self.link = self.win.get_bbs_link()
        self.spin()
        self.gen = self.win._tab_list['general_settings']
        self.assertIsNotNone(self.gen._footer_base)          # the area was read

    def spin(self):
        for _ in range(6):
            self.root.update()

    def asked_set(self):
        return [a for n, a in self.link.asked if n == 'cfg.set']

    def test_ok_writes_the_switch_after_the_apply(self):
        self.gen._footer_on.set(False)
        self.win._ok_btn()
        self.pump(lambda: not self.win.winfo_exists())
        names = [n for n, _a in self.link.asked if n in ('bbs.cfg_apply', 'cfg.set')]
        self.assertEqual(names, ['bbs.cfg_apply', 'cfg.set'])
        self.assertEqual(self.cfg.get_CFG_by_key('pms_footer'), dict(ON, on=False))
        self.assertFalse(self.win.winfo_exists())

    def test_error_in_another_tab_writes_nothing(self):
        self.gen._footer_on.set(False)
        tab = self.win._tab_list['fwd_port_settings']
        with mock.patch.object(tab, 'save_config', side_effect=lambda: setattr(
                tab, 'errors', [('send_limit', 'bbs_err_number', '')])), \
                mock.patch.object(tab, 'error_lines', create=True, return_value=['send_limit']):
            self.win._ok_btn()
        self.spin()
        self.bbs.apply_cfg.assert_not_called()
        self.assertEqual(self.asked_set(), [])
        self.assertEqual(self.cfg.get_CFG_by_key('pms_footer'), ON)
        self.assertTrue(self.win.winfo_exists())
        self.assertTrue(self.gen.has_changes())             # still a change: Cancel asks

    def test_refused_apply_writes_nothing(self):
        self.bbs.apply_cfg.return_value = (False, [('regio', 'bbs_err_regio', '')], False)
        self.gen._footer_on.set(False)
        self.win._ok_btn()
        self.spin()
        self.assertEqual(self.asked_set(), [])
        self.assertEqual(self.cfg.get_CFG_by_key('pms_footer'), ON)
        self.assertTrue(self.win.winfo_exists())

    def pump(self, until, timeout=3.0):
        end = time.time() + timeout
        while time.time() < end and not until():
            self.root.update()
            time.sleep(0.01)

    def test_ok_waits_for_cfg_set(self):
        self.gen._footer_on.set(False)
        self.link.hold = True                                # the core has not answered yet
        self.win._ok_btn()
        self.spin()
        self.link.release()                                  # bbs.cfg_apply answers ...
        self.link.hold = True                                # ... cfg.set will wait
        self.pump(lambda: any(n == 'cfg.set' for n, _a, _r in self.link.held))
        self.assertEqual([n for n, _a, _r in self.link.held], ['cfg.set'])
        self.spin()
        self.assertTrue(self.win.winfo_exists())             # cfg.set not answered: OK waits
        self.link.release()
        self.pump(lambda: not self.win.winfo_exists())
        self.assertFalse(self.win.winfo_exists())
        self.assertEqual(self.cfg.get_CFG_by_key('pms_footer'), dict(ON, on=False))

    def test_stale_version_is_said_window_stays(self):
        from core.ui_port import COMMANDS
        self.gen._footer_on.set(False)
        version = self.gen._footer_area.version
        COMMANDS['cfg.set'].fnc(self.link.core, area='pms_footer', value=dict(ON, extra='73 de MD2BBS'),
                                base_version=version)  # another window saved meanwhile
        self.win._ok_btn()
        self.pump(lambda: not self.win._busy)
        self.assertTrue(self.win.winfo_exists())
        from fnc.str_fnc import get_strTab
        head = get_strTab('bbs_footer_not_saved', self.win._lang).split('{')[0].strip()
        self.assertIn(head, self.win._msg_label.cget('text'))
        self.assertTrue(any(head in str(n) for n in self.notes))
        self.assertEqual(self.cfg.get_CFG_by_key('pms_footer'), dict(ON, extra='73 de MD2BBS'))
        self.assertTrue(self.gen.has_changes())
        self.assertFalse(self.win._busy)                     # buttons back: the sysop can try again


if __name__ == '__main__':
    unittest.main()
