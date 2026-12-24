"""KOORDINATION>BBS-116: the forward path plot (gui/plots/guiBBS_fwdPath_Plot.py) without direct core access - the
paths come from bbs.fwd_paths (slow query, job_done), the places of the nodes from userdb.locations. The window
opens empty, fills its node list and draws when the answer comes; a failed answer leaves it empty without an
error. Needs a display (xvfb). Calls invented (MD<n>xxx)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import tkinter as tk
import unittest
from types import SimpleNamespace as NS
from unittest import mock

import bbs.bbs_ui_port_paths  # noqa: F401  (registers bbs.fwd_paths)
import UserDB.userdb_ui_port  # noqa: F401  (registers userdb.locations)
from bbs_facade_world import FacadeWorld
from log_assert import assert_no_logs
from test_bbs_ui_port_paths import FakeDb, bbs_mock


class FakeUserDb:
    def __init__(self):
        self.asked = []

    def get_location(self, call):
        self.asked.append(call)
        return (48.1, 11.6, 'JN58AA') if call == 'MD3BBS' else (0, 0, '')


@unittest.skipUnless(os.environ.get('DISPLAY'), 'needs a display (xvfb-run)')
class TestFwdPathPlotS2(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def open(self, bbs):
        from gui.guiMain.ui_events_tk import TkUiCollector
        self.world = FacadeWorld(self, bbs, role='operator')
        self.udb = FakeUserDb()
        self.world.core.get_userDB = lambda: self.udb
        self.col = TkUiCollector(NS(), self.world.core.ui_events)
        self.addCleanup(self.col.close)
        root_win = mock.MagicMock(main_win=self.root, ui_client=self.world.client, ui_collector=self.col)
        root_win.get_PH_mainGUI.side_effect = AssertionError('the plot reached for the core handler')
        from gui.plots.guiBBS_fwdPath_Plot import FwdGraph
        win = FwdGraph(root_win)
        self.addCleanup(lambda: win.winfo_exists() and win._destroy_plot())
        return win

    def answer(self):
        for _ in range(3):
            self.world.pump()
            self.col.drain()

    def test_paths_and_places_through_the_facade(self):
        win = self.open(bbs_mock())
        self.assertEqual(win._path_data, {})                    # empty until the answer
        self.answer()
        self.assertEqual(sorted(win._path_data), ['MD3BBS', 'MD4BBS'])
        self.assertEqual(win._path_data['MD3BBS']['path'], ['MD1BBS', 'MD2BBS', 'MD3BBS'])
        self.assertEqual(win._path_data['MD3BBS']['hops'], 2)
        self.assertEqual(self.udb.asked, ['MD3BBS'])            # the nodes of fwdNodes, at once
        self.assertEqual(win._call_info_vars, {'MD3BBS': (48.1, 11.6, 'JN58AA')})
        menu = win._node_optionmen['menu']
        self.assertEqual([menu.entrycget(i, 'label') for i in range(menu.index('end') + 1)], ['', 'MD3BBS'])

    def test_newest_path_of_a_bbs_kept(self):
        old = ('MD9BBS>MD3BBS', 'MD3BBS', 'MD9BBS', 5, '', '', '', '', '', '', '2026-01-01 00:00:00')
        win = self.open(bbs_mock(FakeDb(paths=[old, FakeDb().paths[0]])))
        self.answer()
        self.assertEqual(win._path_data['MD3BBS']['hops'], 2)   # 2026-12-20, not the one of January

    def test_bbs_off_leaves_the_plot_empty(self):
        win = self.open(bbs_mock())
        self.world.bbs = None
        with self.assertLogs('PoPT', level='WARNING') as logs:
            self.answer()
        self.assertTrue(any('forward paths not read: BBS is off' in m for m in logs.output), logs.output)
        self.assertEqual(win._path_data, {})

    def test_closed_before_the_answer(self):
        win = self.open(bbs_mock())
        win._destroy_plot()
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            self.answer()


if __name__ == '__main__':
    unittest.main()
