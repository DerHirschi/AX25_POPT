"""User report (KOORDINATION): a newly made port could not be deleted - "Port 5 konnte nicht gelöscht werden",
the tab stayed. A new port has no config until it is saved; deleting it now only removes its tab. The port
id comes from the shown tab object instead of being parsed out of its text.

PortSettingsWin._del_port_btn_cmd on a bare instance (real notebook, stand-in tabs and core), POPT_CFG
patched. Counter-check: the old code fails the unsaved-port tests ("konnte nicht gelöscht werden").
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import os
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch


@unittest.skipUnless(os.environ.get('DISPLAY'), 'no display (use xvfb-run)')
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
        cfgs = {pid: {'parm_PortNr': pid, 'parm_PortTyp': 'KISSTCP'} for pid in saved_ids}
        for p in (patch.dict(POPT_CFG._config, {'port_cfgs': cfgs, 'portGroup_cfg': {}}),
                  patch.object(gps, 'AskMsg', lambda **k: True),
                  patch.object(gps, 'del_port_data', MagicMock()),
                  patch.object(gps.messagebox, 'showinfo', MagicMock())):
            p.start()
            self.addCleanup(p.stop)
        win = gps.PortSettingsWin.__new__(gps.PortSettingsWin)
        win._lang = 0
        win._need_GUI_reinit = False
        win._popt_handler = MagicMock()
        win._tabControl = ttk.Notebook(self.root)
        self.addCleanup(win._tabControl.destroy)
        win._tab_list = {}
        for pid in tab_ids:
            tab = SimpleNamespace(tab=ttk.Frame(win._tabControl))
            win._tabControl.add(tab.tab, text=f'Port {pid}' + ('' if pid in saved_ids else ''))
            win._tab_list[pid] = tab
        self.cfgs = cfgs
        return win

    def delete(self, win, pid):
        win._tabControl.select(win._tab_list[pid].tab)
        with self.assertNoLogs('PoPT', level='ERROR') if hasattr(self, 'assertNoLogs') else _nothing():
            win._del_port_btn_cmd()

    def test_new_unsaved_port_goes(self):
        win = self.make(saved_ids=[0, 1], tab_ids=[0, 1, 2])
        self.delete(win, 2)
        self.assertEqual(list(win._tab_list), [0, 1])
        self.assertEqual(win._tabControl.index('end'), 2)
        win._popt_handler.port_manager.close_port.assert_not_called()   # nothing running to close
        self.assertEqual(sorted(self.cfgs), [0, 1])

    def test_saved_port_goes_with_config(self):
        win = self.make(saved_ids=[0, 1, 2], tab_ids=[0, 1, 2])
        self.delete(win, 1)
        self.assertEqual(list(win._tab_list), [0, 2])
        self.assertEqual(sorted(self.cfgs), [0, 2])
        win._popt_handler.port_manager.close_port.assert_called_once_with(1)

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
