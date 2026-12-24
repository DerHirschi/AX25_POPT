"""Statistics window with the REAL mcast provider (ax25/ax25_ports/mcast/stat_provider.py) under xvfb:
one window test per provider (night plan PRIO 15). The AXIP MCast server is a fake with invented calls
(B-0041) and masked hosts; the provider keeps no history, so every period shows the state NOW."""
import time
import tkinter as tk
import unittest
from types import SimpleNamespace

from ax25.ax25_ports.mcast.stat_provider import McastStatProvider
from core.statistics.hub import StatisticsHub
from stats_facade_fake import stats_facade

NOW = time.time()


class _Server:
    def __init__(self, active=True):
        self.active = active

    def is_active(self):
        return self.active

    def mcast_snapshot(self):
        return {'ts': NOW, 'members': 3, 'members_active': 2, 'learned': 1}

    def mcast_channel_rows(self):
        return [{'ch_id': 2, 'name': 'Test', 'members': 1, 'active': 0, 'private': 'ja', 'rx_feed': 'nein'},
                {'ch_id': 0, 'name': 'Allgemein', 'members': 2, 'active': 2, 'private': 'nein', 'rx_feed': 'ja'}]

    def mcast_member_rows(self):
        return [{'call': 'MD2BBB', 'ch_id': 0, 'idle_s': 12.34, 'active': 'ja', 'fixed': 'nein',
                 'host': 'host-1a2b3c'},
                {'call': 'MD1AAA', 'ch_id': 0, 'idle_s': None, 'active': 'ja', 'fixed': 'ja', 'host': 'host-4d5e6f'},
                {'call': 'MD3CCC', 'ch_id': 2, 'idle_s': 900.0, 'active': 'nein', 'fixed': 'nein',
                 'host': 'host-777777'}]


class TestMcastProviderInWindow(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.server = _Server()
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(McastStatProvider(get_server=lambda: self.server))
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        self.root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(),
                                        get_PH_mainGUI=lambda: core,
                                        get_ui_client=lambda: stats_facade(core))
        from gui.plots.statistic.window import StatWindow
        self.win = StatWindow(self.root_win)

    def tearDown(self):
        if hasattr(self, 'win'):
            self.win.destroy_win()
            self.hub.stop(timeout=2.0)
            self.root.destroy()

    def pump(self, until, timeout=8.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.root.update()
            if until():
                return True
            time.sleep(0.02)
        return False

    def open(self, view_id):
        self.assertTrue(self.win.model.select('mcast', view_id))
        self.assertTrue(self.pump(lambda: self.win._pending == 0), view_id)
        return self.win._widgets

    @staticmethod
    def rows(panel):
        tree = panel.tree.tree
        return [tuple(str(v) for v in tree.item(iid, 'values')) for iid in tree.get_children()]

    def test_overview_tiles_and_channels(self):
        from gui.plots.statistic.panels import KpiTiles, TablePanel
        widgets = self.open('overview')
        tiles, table = widgets[0], widgets[1]
        self.assertIsInstance(tiles, KpiTiles)
        self.assertEqual(tiles.tiles, {('mcast', 'members_active'): '2', ('mcast', 'members'): '3',
                                       ('mcast', 'learned'): '1'})
        self.assertIsInstance(table, TablePanel)
        rows = self.rows(table)
        self.assertEqual([r[0] for r in rows[:2]], ['0', '2'])          # default sort ch_id
        self.assertNotIn('stat_win_no_data', self.win._note)

    def test_members_table_shows_masked_hosts_only(self):
        widgets = self.open('members')
        rows = self.rows(widgets[0])
        self.assertEqual([r[0] for r in rows], ['MD1AAA', 'MD2BBB', 'MD3CCC'])
        hosts = [r[-1] for r in rows]
        self.assertTrue(all(h.startswith('host-') for h in hosts), hosts)

    def test_inactive_server_shows_hint_not_an_error(self):
        from gui.plots.statistic.window import StatWindow
        self.win.destroy_win()
        self.server.active = False                     # availability is read when the window opens
        self.win = StatWindow(self.root_win)
        nav = self.win._nav
        self.assertIn('off', nav.item('mcast', 'tags'))
        nav.selection_set('mcast')
        self.root.update()
        self.assertIn(self.win._getTabStr('stat_mcast_inactive'), self.win._status.cget('text'))

if __name__ == '__main__':
    unittest.main()
