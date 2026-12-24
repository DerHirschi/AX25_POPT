import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""Fern-GUI S2 Auftrag 3 (DEV-GUI-2): the port group (dual-port) monitor reads the core only through the facade -
query 'port_groups' for the tabs, stream query 'dualport_monitor'(port_id, since) for the frame pairs, command
'portgroup.monitor_clear' for 'Delete'. A closed and opened monitor reads the ring from the start again (what the
window history did before). Fake facade (tests/fake_ui_client), no core."""
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from gui import guiDualPortMon as dp
from gui.guiMain import guiMain_ToplevelManager as tlm
from tests.fake_ui_client import FakeUiClient

GROUPS = {3: {'primary': 3, 'secondary': 4}, 1: {'primary': 1, 'secondary': 2}}


class TestMonitorWindow(unittest.TestCase):
    def setUp(self):
        try:
            self.tk_root = tk.Tk()
        except tk.TclError as ex:
            raise unittest.SkipTest(f'no display: {ex}')
        self.tk_root.withdraw()
        self.addCleanup(self.tk_root.destroy)
        self.ring = {1: [], 3: []}
        self.ui = FakeUiClient(queries={'port_groups': GROUPS, 'dualport_monitor': self._stream})
        self.root = SimpleNamespace(main_win=self.tk_root, style=None, text_size=10, get_ui_client=lambda: self.ui,
                                    get_PH_mainGUI=lambda: None)        # ToplevelManager (DEV-GUI) only
        self.tm = tlm.ToplevelManager(self.root)
        self.root.toplevel_manager = self.tm
        for name, value in (('monitor_frame_inp', lambda frame, conf: f"{conf['port_name']} {frame['n']}"),
                            ('decode_side', lambda side: {'n': side['raw']})):
            p = mock.patch.object(dp, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(dp.POPT_CFG, 'get_port_CFG_fm_id',
                              lambda pid: {'parm_PortName': f'P{pid}'})
        p.start()
        self.addCleanup(p.stop)

    def _stream(self, port_id, since):
        ring = self.ring[port_id]
        return {'seq': len(ring), 'dropped': 0, 'more': False, 'entries': tuple(ring[since:])}

    def open(self):
        self.tm.open_window('dualPort_monitor')
        return self.tm.dualPortMon_win

    def test_tabs_from_the_port_groups_sorted(self):
        win = self.open()
        self.assertEqual([t.port_id for t in win.tab_list.values()], [1, 3])
        self.assertEqual([win._tabControl_prim_ports.tab(i, 'text') for i in range(2)], ['Port 1', 'Port 3'])
        win.destroy_win()

    def test_pairs_drawn_on_both_sides_and_reopen_reads_the_ring_again(self):
        side = lambda raw, tx=False: {'tx': tx, 'raw': raw, 'time': None, 'mod': 8}      # compact form
        self.ring[1] += [(side('1'), side('1')), (side('2', tx=True), None)]
        win = self.open()
        self.assertTrue(win.dB_mon_tasker())
        tab = win.tab_list[0]
        prim = tab._primPort_text.get('1.0', 'end-1c')
        sec = tab._secPort_text.get('1.0', 'end-1c')
        self.assertIn('P1 1', prim)
        self.assertIn('P2 1', sec)
        self.assertIn('P1 2', prim)
        self.assertEqual(tab._since, 2)
        win.destroy_win()
        win = self.open()                               # opened again: the core's ring is read from the start
        win.dB_mon_tasker()
        self.assertIn('P1 2', win.tab_list[0]._primPort_text.get('1.0', 'end-1c'))
        win.destroy_win()

    def test_delete_sends_the_command_for_every_group(self):
        win = self.open()
        win._del_monitor_buf()
        self.assertEqual(self.ui.calls_named('portgroup.monitor_clear'), [{'port_id': 1}, {'port_id': 3}])
        win.destroy_win()

    def test_no_groups_when_the_core_says_no(self):
        self.ui.queries.pop('port_groups')
        win = self.open()
        self.assertEqual(win.tab_list, {})
        self.assertFalse(win.dB_mon_tasker())
        win.destroy_win()


if __name__ == '__main__':
    unittest.main()
