"""
Port group (Dual-Port) settings window, fix round D0: G1-G3 (DEV-AX25/berichte/ANALYSE_DUALPORT.md).
Runs under xvfb; no PoPT core, the window's methods on stub objects.
"""
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from gui.settings import guiDualPortSettings as mod


class TkCase(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.win = SimpleNamespace(tabControl=ttk.Notebook(self.root),
                                   popt_handler=SimpleNamespace(port_manager=SimpleNamespace(ax25_ports={})))


class TestG1AutoTxMode(TkCase):
    def tab(self, auto_tx, mode):
        return mod.DP_cfg_Tab(self.win, dict(primary_port_id=1, secondary_port_id=2, auto_tx=auto_tx,
                                             auto_tx_mode=mode))

    def test_last_rx_survives_open_and_save(self):
        """ G1: with auto TX on, the menu default was the bool -> 'True', saved as First-RX (0) """
        self.assertEqual(self.tab(True, 1).get_cfg_fm_vars()['auto_tx_mode'], 1)

    def test_all_combinations_round_trip(self):
        for auto_tx in (False, True):
            for mode in (0, 1):
                cfg = self.tab(auto_tx, mode).get_cfg_fm_vars()
                self.assertEqual((cfg['auto_tx'], cfg['auto_tx_mode']), (auto_tx, mode))


class TestG2DeletePortTen(unittest.TestCase):
    def test_delete_uses_whole_port_id(self):
        """ G2: 'Port 12' deleted group 1 (first digit only), or raised KeyError """
        win = object.__new__(mod.DualPortSettingsWin)
        win.tab_list = {1: 'group 1', 12: 'group 12'}
        win.tabControl = mock.MagicMock()
        win.tabControl.tab.return_value = {'text': 'Port 12'}
        win._getTabStr = lambda key: 'Neu'
        win._set_cfg_to_port = mock.MagicMock()
        win._root_win = mock.MagicMock()
        win._del_dualPort_cfg()
        self.assertEqual(win.tab_list, {1: 'group 1'})


class TestG3PortInOneGroupOnly(unittest.TestCase):
    def group(self, prim, sec):
        return dict(primary_port_id=prim, secondary_port_id=sec)

    def test_clash(self):
        accepted = {1: self.group(1, 2)}
        self.assertIsNone(mod.dualPort_port_clash(accepted, self.group(3, 4)))
        self.assertEqual(mod.dualPort_port_clash(accepted, self.group(3, 2)), 2)    # secondary used
        self.assertEqual(mod.dualPort_port_clash(accepted, self.group(2, 5)), 2)    # was secondary
        self.assertEqual(mod.dualPort_port_clash(accepted, self.group(1, 6)), 1)    # same primary

    def test_save_skips_clashing_group(self):
        win = object.__new__(mod.DualPortSettingsWin)
        tabs = {1: self.group(1, 2), 3: self.group(3, 2), 5: self.group(5, 6)}
        win.tab_list = {k: SimpleNamespace(get_cfg_fm_vars=lambda c=c: dict(c)) for k, c in tabs.items()}
        win._set_new_port_tab = lambda: None
        win._root_win = mock.MagicMock()
        win._popt_handler = mock.MagicMock()
        with mock.patch.object(mod, 'POPT_CFG') as cfg:
            win._set_cfg_to_port()
        saved = cfg.set_portGroup_CFG.call_args[0][0]          # D1: port groups, dualPort_cfg follows
        self.assertEqual(sorted(saved), [1, 5])
        self.assertEqual(saved[5]['members'], [5, 6])
        win._root_win.sysMsg_to_monitor.assert_called_once()


if __name__ == '__main__':
    unittest.main()
