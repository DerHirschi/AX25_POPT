"""PRIO 46: DAMA diagnosis window (gui/dama/window.py) with Tk, a fake port manager (one slave port, one master port,
one port without DAMA) and real DamaSlave / DamaMaster snapshots. Calls are free inventions (MD<n>xxx)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.popt_config import POPT_CFG
from dama_facade_fake import dama_facade
from gui.dama import window as w
from tests.test_gui_dama_model import Clock, master_snapshot, slave_snapshot


def _tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as ex:   # no display
        raise unittest.SkipTest(f'no display: {ex}')
    root.withdraw()
    return root


class Port:
    def __init__(self, name, slave=None, master=None):
        self.portname, self.slave, self.master = name, slave, master

    def dama_snapshot(self):
        return self.slave

    def dama_master_snapshot(self):
        return self.master


class TestDamaWindow(unittest.TestCase):

    def setUp(self):
        self.tk_root = _tk_root()
        clock = Clock()
        self.ports = {0: Port('VHF', slave=slave_snapshot(clock)), 1: Port('HF'),
                      2: Port('NODE', master=master_snapshot(clock))}
        self.mh = SimpleNamespace(MH_db={}, proto_flags=lambda ent: dict(dama_master=True))
        self.ui = dama_facade(lambda: self.ports, lambda: self.mh)
        self.manager = SimpleNamespace(dama_diag_win=None)
        self.root_win = SimpleNamespace(main_win=self.tk_root, toplevel_manager=self.manager,
                                        get_ui_client=lambda: self.ui,
                                        get_PH_mainGUI=mock.Mock(side_effect=AssertionError('core access')))
        patch = mock.patch.object(POPT_CFG, 'get_guiCFG_language', lambda: 1)
        patch.start()
        self.addCleanup(patch.stop)
        self.win = w.DamaDiagWin(self.root_win)
        self.tk_root.update_idletasks()

    def tearDown(self):
        try:
            self.win.destroy_win()
        except tk.TclError:
            pass
        self.tk_root.destroy()

    def test_port_list_and_slave_tab(self):
        self.assertEqual(self.manager.dama_diag_win, self.win)
        self.assertEqual(list(self.win.port_list.get(0, tk.END)),
                         ['0 VHF: Slave: master MD9DIG active', '2 NODE: Master: 2 users, cycle 0.0 s'])
        self.assertEqual(self.win.port_id, 0)
        self.assertEqual(self.win.slave_tab.head_text()['Active master'], 'MD9DIG')
        calls = [self.win.slave_tab.tree.item(i, 'values')[0] for i in self.win.slave_tab.tree.get_children()]
        self.assertEqual(sorted(calls), ['MD8OTH', 'MD9DIG'])

    def test_master_tab_and_events(self):
        self.win.port_list.selection_clear(0, tk.END)
        self.win.port_list.selection_set(1)
        self.win._on_select()
        self.assertEqual(self.win.port_id, 2)
        self.win.tabs.select(self.win.master_tab)
        self.win.refresh()
        rows = [self.win.master_tab.tree.item(i, 'values') for i in self.win.master_tab.tree.get_children()]
        self.assertEqual([(r[0], r[1]) for r in rows], [('MD2BBB', 'polled'), ('MD3CCC-1', 'waiting')])
        self.win.tabs.select(self.win.slave_tab)
        self.win.refresh()
        self.assertFalse(self.win.slave_tab.tree.winfo_ismapped())     # slave off on the master port
        self.win.tabs.select(self.win.event_tab)
        self.win.refresh()
        self.assertTrue(self.win.event_tree.get_children())

    def test_heard_master_on_port_without_dama_and_live_update(self):
        self.mh.MH_db = {1: {'MD9DIG': object()}}
        self.ports[2].master = None                                      # master switched off meanwhile
        self.win.refresh()
        self.assertEqual(list(self.win.port_list.get(0, tk.END)),
                         ['0 VHF: Slave: master MD9DIG active', '1 HF: Master heard (MD9DIG), slave off'])

    def test_no_ports(self):
        self.ports.clear()
        self.win.refresh()
        self.assertEqual(self.win.port_list.size(), 0)
        self.assertIsNone(self.win.port_id)
        self.assertTrue(self.win.none_label.winfo_manager())

    def test_tasker_only_every_tick_and_when_visible(self):
        with mock.patch.object(self.win, 'winfo_viewable', lambda: True), \
                mock.patch.object(self.win, 'refresh') as refresh:
            self.assertTrue(self.win.tasker())
            self.assertFalse(self.win.tasker())
            self.assertEqual(refresh.call_count, 1)
        self.win._next = 0.0
        with mock.patch.object(self.win, 'winfo_viewable', lambda: False):
            self.assertFalse(self.win.tasker())

    def test_broken_port_manager(self):
        self.root_win.get_ui_client = lambda: None                      # no facade: empty, no crash
        win2 = w.DamaDiagWin(self.root_win)
        try:
            self.assertEqual(win2.port_list.size(), 0)
        finally:
            win2.destroy()

    def test_queries_refused_show_the_empty_state(self):
        """ viewer: dama.ports (operator) refused - no port rows, the empty state; the refusal logged once """
        del self.ui.queries['dama.ports']
        self.mh.MH_db = {1: {'MD9DIG': object()}}
        with self.assertLogs('PoPT', 'WARNING') as logs:
            self.win.refresh()
            self.win.refresh()
        self.assertEqual(len([r for r in logs.output if 'dama.ports' in r]), 1)
        self.assertEqual(self.win.port_list.size(), 0)
        self.assertTrue(self.win.none_label.winfo_manager())
        self.ui.queries['dama.ports'] = []                              # answers again: no new warning
        self.win.refresh()
        self.assertNotIn('dama.ports', self.win._failed)

    def test_only_the_facade(self):
        asked = {name for name, _args in self.ui.asked}
        self.assertEqual(asked, {'dama.ports', 'mh.dama_masters'})
        with open(w.__file__, encoding='utf-8') as file:
            source = file.read()
        for word in ('get_PH_mainGUI', 'port_manager', 'MH_db', 'popt_handler'):
            self.assertNotIn(word, source)


if __name__ == '__main__':
    unittest.main()
