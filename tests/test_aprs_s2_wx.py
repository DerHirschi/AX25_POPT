"""Fern-GUI S2 order 5 (SKIZZE_FERN_GUI §6), WX window part 1 (KOORDINATION>APRS-47): deleting the stored WX
packets goes over admin commands of ax25aprs/aprs_ui_port.py (the core's worker thread), the retention over
cfg.set, the window's own settings over the GUI's config (gui_cfg_merge). Table and graphs (stats.cached of
DEV-Statistik) follow in part 2. Nothing is sent; calls MD<n>xxx only."""
import cli  # noqa: F401  (test convention: import cli first)
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from aprs_ui_client import AprsUiClient, aprs_core, aprs_gui


class _DB:
    def __init__(self):
        self.calls = []

    def aprsWX_delete_call(self, call):
        self.calls.append(('call', call))
        return 1

    def aprsWX_delete_data(self):
        self.calls.append(('all',))


class TestWxCommands(unittest.TestCase):
    def setUp(self):
        from core.ui_port import COMMANDS
        self.db = _DB()
        self.core = aprs_core(None)
        self.core.get_database = lambda: self.db
        self.cmds = COMMANDS

    def test_admin_slow_local(self):
        for name in ('aprs.wx_delete_call', 'aprs.wx_delete_all'):
            cmd = self.cmds[name]
            with self.subTest(name):
                self.assertEqual((cmd.role, cmd.slow, cmd.local_only), ('admin', True, True))

    def test_delete(self):
        self.cmds['aprs.wx_delete_call'].fnc(self.core, call=' MD3WX-5 ')
        self.cmds['aprs.wx_delete_all'].fnc(self.core)
        self.assertEqual(self.db.calls, [('call', 'MD3WX-5'), ('all',)])

    def test_refused(self):
        from core.ui_port.jobs import JobFailed
        for call in ('', ' ', 'MD3WX-5' * 4):
            with self.subTest(call=call), self.assertRaises(ValueError):
                self.cmds['aprs.wx_delete_call'].fnc(self.core, call=call)
        self.core.get_database = lambda: None
        with self.assertRaises(JobFailed):
            self.cmds['aprs.wx_delete_all'].fnc(self.core)
        self.assertEqual(self.db.calls, [])


class TestWxWindow(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.db = _DB()
        core = aprs_core(None)
        core.get_database = lambda: self.db
        self.cfg_sets = []
        self.client = AprsUiClient(core, on_cfg_set=lambda area, value: self.cfg_sets.append((area, value)))
        stats_core = SimpleNamespace()          # no statistics hub: table and graphs stay empty (part 2)
        self.gui = aprs_gui(self.client, main_win=self.root, get_PH_mainGUI=lambda: stats_core)
        self.gui.toplevel_manager.wx_window = None
        self.set_gui = mock.patch.object(self.gui.cfg_mirror, 'set_gui').start()
        self.addCleanup(mock.patch.stopall)
        from gui.aprs.guiAPRS_wx_win import WXWin
        self.win = WXWin(self.gui)
        self.addCleanup(self._close)

    def _close(self):
        try:
            self.win.destroy_win()
        except tk.TclError:
            pass

    def test_delete_station_over_the_core(self):
        with mock.patch('gui.aprs.guiAPRS_wx_win.messagebox.askokcancel', return_value=True), \
                mock.patch.object(self.win, 'refresh_list') as refresh:
            self.win._delete_station('MD3WXA')
            self.assertEqual(self.client.calls, [('aprs.wx_delete_call', {'call': 'MD3WXA'})])
            self.assertEqual(self.db.calls, [('call', 'MD3WXA')])
            refresh.assert_not_called()                     # not before the core has done it
            self.client.deliver(self.gui)
            refresh.assert_called_once_with(force=True)

    def test_delete_all_and_cancel(self):
        with mock.patch('gui.aprs.guiAPRS_wx_win.messagebox.askokcancel', return_value=False):
            self.win._delete_all()
        self.assertEqual(self.client.calls, [])
        with mock.patch('gui.aprs.guiAPRS_wx_win.messagebox.askokcancel', return_value=True):
            self.win._delete_all()
        self.assertEqual([c for c, _a in self.client.calls], ['aprs.wx_delete_all'])
        self.assertEqual(self.db.calls, [('all',)])

    def test_failed_delete_is_logged(self):
        self.db.aprsWX_delete_call = mock.Mock(side_effect=OSError('disk'))
        with mock.patch('gui.aprs.guiAPRS_wx_win.messagebox.askokcancel', return_value=True):
            self.win._delete_station('MD3WXA')
        with self.assertLogs('PoPT', level='ERROR') as logs:
            self.client.deliver(self.gui)
        self.assertIn('aprs.wx_delete_call failed', '\n'.join(logs.output))

    def test_keep_days_over_cfg_set(self):
        mirror_copy = self.gui.cfg_mirror.get_CFG_aprs_ais()
        before = mirror_copy.get('aprs_wx_keep_days')
        with mock.patch('gui.aprs.guiAPRS_wx_win.ask_integer', return_value=14):
            self.win._ask_keep_days()
        self.assertEqual(len(self.cfg_sets), 1)
        area, value = self.cfg_sets[0]
        self.assertEqual((area, value['aprs_wx_keep_days']), ('aprs_ais', 14))
        self.assertEqual(self.gui.cfg_mirror.get_CFG_aprs_ais().get('aprs_wx_keep_days'), before)  # copy only

    def test_window_settings_stay_in_the_gui(self):
        self.win._save_cfg()
        self.set_gui.assert_called()
        area, value = self.set_gui.call_args[0]
        self.assertEqual(area, 'gui_main_parm')
        self.assertIn('gui_aprs_wx', value)
        self.assertEqual(self.cfg_sets, [])

    def test_no_config_writes_or_database_in_the_window(self):
        from test_ui_port_arch_s2 import scan_source
        with open('gui/aprs/guiAPRS_wx_win.py', encoding='utf-8') as f:
            src = f.read()
        found = scan_source(src)
        self.assertNotIn('POPT_CFG_write', found)
        for name in ('get_database', 'aprsWX_', 'set_guiPARM_main', 'set_CFG_'):
            self.assertFalse(name in src, name)


if __name__ == '__main__':
    unittest.main()
