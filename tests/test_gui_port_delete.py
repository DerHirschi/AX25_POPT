"""User report (KOORDINATION): a newly made port could not be deleted - "Port 5 konnte nicht gelöscht werden",
the tab stayed. A new port has no config until it is saved; deleting it now only removes its tab. The port
id comes from the shown tab object instead of being parsed out of its text.

PortSettingsWin._del_port_btn_cmd on a bare instance (real notebook, stand-in tabs and core), POPT_CFG
patched. Counter-check: the old code fails the unsaved-port tests ("konnte nicht gelöscht werden").
R56: a saved port is deleted by the core (port.delete over the facade, run here on a stub core by
tests/settings_fake.py); the tab goes once the core answered.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import os
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from tests.log_assert import assert_no_logs
from tests.display_ok import display_ok


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TestPortDelete(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tkinter as tk
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def make(self, saved_ids, tab_ids):
        from tkinter import ttk
        from cfg.popt_config import POPT_CFG
        import gui.settings.guiPortSettings as gps
        import core.ui_port.port_cfg_port  # noqa: F401  (registers port.*)
        from settings_fake import settings_owner
        cfgs = {pid: {'parm_PortNr': pid, 'parm_PortTyp': 'KISSTCP'} for pid in saved_ids}
        for p in (patch.dict(POPT_CFG._config, {'port_cfgs': cfgs, 'portGroup_cfg': {}}),
                  patch.object(gps, 'AskMsg', lambda **k: True),
                  patch('cfg.cfg_fnc.del_port_data', MagicMock()),
                  patch.object(POPT_CFG, 'request_save', MagicMock()),
                  patch.object(gps.messagebox, 'showinfo', MagicMock())):
            p.start()
            self.addCleanup(p.stop)
        win = gps.PortSettingsWin.__new__(gps.PortSettingsWin)
        win._lang = 0
        win._need_GUI_reinit = False
        self.pm = MagicMock(ax25_ports={})
        owner = settings_owner(port_manager=self.pm, connection_manager=MagicMock())
        win.ui_client, win.ui_collector = owner.ui_client, owner.ui_collector
        win._tabControl = ttk.Notebook(self.root)
        self.addCleanup(win._tabControl.destroy)
        win._tab_list = {}
        for pid in tab_ids:
            tab = SimpleNamespace(tab=ttk.Frame(win._tabControl))
            win._tabControl.add(tab.tab, text=f'Port {pid}' + ('' if pid in saved_ids else ''))
            win._tab_list[pid] = tab
        self.cfgs = cfgs
        return win

    def delete(self, win, pid, ok=True):
        from settings_fake import answer_jobs
        win._tabControl.select(win._tab_list[pid].tab)
        with assert_no_logs(self, 'PoPT', level='ERROR'):
            win._del_port_btn_cmd()
            if ok:
                answer_jobs(win)

    def test_new_unsaved_port_goes(self):
        win = self.make(saved_ids=[0, 1], tab_ids=[0, 1, 2])
        self.delete(win, 2)
        self.assertEqual(list(win._tab_list), [0, 1])
        self.assertEqual(win._tabControl.index('end'), 2)
        self.pm.close_port.assert_not_called()                           # nothing running to close
        self.assertEqual(win.ui_client.calls, [])
        self.assertEqual(sorted(self.cfgs), [0, 1])

    def test_saved_port_goes_with_config(self):
        win = self.make(saved_ids=[0, 1, 2], tab_ids=[0, 1, 2])
        self.delete(win, 1)
        self.assertEqual(list(win._tab_list), [0, 2])
        self.assertEqual(sorted(self.cfgs), [0, 2])
        self.assertEqual(win.ui_client.calls, [('port.delete', {'port_id': 1})])
        self.pm.close_port.assert_called_once_with(1)

    def test_tab_stays_until_the_core_answered(self):
        """ counter-check: the core refused - the tab stays (logged) """
        from settings_fake import answer_jobs
        win = self.make(saved_ids=[0, 1], tab_ids=[0, 1])
        self.delete(win, 1, ok=False)
        self.assertEqual(list(win._tab_list), [0, 1])
        with self.assertLogs('PoPT', 'ERROR'):
            answer_jobs(win, ok=False, error='port 1: config not deleted')
        self.assertEqual(list(win._tab_list), [0, 1])

    def test_ids_with_gaps(self):
        win = self.make(saved_ids=[0, 3, 7], tab_ids=[0, 3, 7, 1])     # 1: new, not saved
        self.delete(win, 7)
        self.assertEqual(sorted(self.cfgs), [0, 3])
        self.delete(win, 1)
        self.assertEqual(list(win._tab_list), [0, 3])
        self.assertEqual(win._tabControl.index('end'), 2)


class _nothing:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


if __name__ == '__main__':
    unittest.main()
