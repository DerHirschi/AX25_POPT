"""Statistics window, audit area "events" (PRIO 71 A1) under xvfb: list, filters, tiles and chart with
stand-in providers (invented links MD<n>xxx); the open security notices come from a patched counter."""
import time
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from core.statistics import audit
from core.statistics.hub import StatisticsHub
from core.statistics.provider import StatProvider
from core.statistics.types import Event
from stats_facade_fake import stats_facade

NOW = time.time()


class _Prov(StatProvider):
    def __init__(self, pid, title_key, events):
        self.id = pid
        self.title_key = title_key
        self._events = events

    def events(self, start, end, kinds=None):
        return [ev for ev in self._events if start <= ev.ts <= end]


ROUTING = [Event(NOW - 7200, 'link_down', 'stat_e_routing_link_down', {'link': 'MD1AAA', 'text': ''},
                 'MD1AAA', 'alarm'),
           Event(NOW - 3600, 'link_up', 'stat_e_routing_link_up', {'link': 'MD1AAA', 'text': ''},
                 'MD1AAA', 'info'),
           Event(NOW - 900, 'rtt_timeout', 'stat_e_routing_rtt_timeout', {'link': 'MD2BBB', 'text': ''},
                 'MD2BBB', 'warn')]
SECURITY = [Event(NOW - 1800, 'ban', 'stat_e_sec_ban', {'host': 'h#1a2b', 'rule': 'r1', 'service': 'telnet'},
                  'telnet', 'alarm')]


class TestAuditArea(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        patcher = mock.patch.object(StatisticsHub, 'notice_counts', staticmethod(lambda: (2, 0)))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(_Prov('routing', 'stat_area_routing', ROUTING))
        self.hub.register(_Prov('security', 'stat_area_security', SECURITY))
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        self.root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(),
                                        get_PH_mainGUI=lambda: core,
                                        get_ui_client=lambda: stats_facade(core))
        from gui.plots.statistic.window import StatWindow
        self.win = StatWindow(self.root_win)
        from gui.plots.statistic.model import AUDIT
        self.assertTrue(self.win._nav.exists(AUDIT))
        self.assertTrue(self.win.model.select(AUDIT))
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._audit_data is not None))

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

    def rows(self):
        tree = self.win._audit_list.tree.tree
        return [tuple(str(v) for v in tree.item(iid, 'values')) for iid in tree.get_children()]

    def test_default_list_warn_and_alarm_newest_first(self):
        rows = self.rows()
        self.assertEqual([r[4] for r in rows], ['MD2BBB', 'telnet', 'MD1AAA'])
        s = self.win._getTabStr
        self.assertEqual(rows[0][1], s('stat_audit_sev_warn'))
        self.assertEqual(rows[1][2], s('stat_area_security'))
        self.assertEqual(rows[1][3], audit.event_text(SECURITY[0], s))
        self.assertNotIn('{', ''.join(r[3] for r in rows))           # args filled in
        self.assertEqual(self.win._audit_list.hint.cget('text'), s('stat_audit_count').format(3, 4))

    def test_info_switch_and_search(self):
        self.win._sev_vars['info'].set(True)
        self.win._audit_sev_toggled()
        self.root.update()
        self.assertEqual(len(self.rows()), 4)
        self.win._search_var.set('md1aaa')
        self.root.update()
        self.assertEqual({r[4] for r in self.rows()}, {'MD1AAA'})
        self.assertEqual(len(self.rows()), 2)
        self.assertEqual(self.win._pending, 0)                          # filters ask the hub nothing

    def test_area_menu_filter(self):
        self.assertEqual(list(self.win._area_vars), ['routing', 'security'])
        self.win._area_vars['routing'].set(False)
        self.win._audit_area_toggled()
        self.root.update()
        self.assertEqual({r[4] for r in self.rows()}, {'telnet'})
        self.assertEqual(self.win.model.ev_areas, {'security'})
        self.win._area_vars['security'].set(False)                      # none chosen: all again
        self.win._audit_area_toggled()
        self.root.update()
        self.assertIsNone(self.win.model.ev_areas)
        self.assertEqual(len(self.rows()), 3)

    def test_tiles_and_chart(self):
        tiles = self.win._audit_tiles.tiles
        self.assertEqual(tiles[('', 'alarms')], '2')
        self.assertEqual(tiles[('', 'warnings')], '1')
        self.assertEqual(tiles[('', 'links_down')], '1')
        self.assertEqual(tiles[('security', 'notices_open')], '2')
        chart = self.win._audit_chart
        self.assertIsNotNone(chart.result)
        self.assertEqual({s.metric_id: sum(s.values) for s in chart.result.series}, {'alarm': 2, 'warn': 1})

    def test_period_change_keeps_filters(self):
        self.win._search_var.set('telnet')
        self.root.update()
        self.win.model.set_period('7d')
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        self.assertEqual([r[4] for r in self.rows()], ['telnet'])
        self.assertEqual(self.win._search_var.get(), 'telnet')

    def test_more_than_list_max(self):
        many = [('routing', Event(NOW - i, 'rtt_timeout', 'stat_e_routing_rtt_timeout', {'link': 'MD3CCC'},
                                  'MD3CCC', 'warn')) for i in range(audit.LIST_MAX + 5)]
        self.win._audit_data = {'events': list(reversed(many)), 'notices': None}
        self.win._show_audit()
        self.assertEqual(self.win._audit_list.shown, audit.LIST_MAX)
        self.assertEqual(self.win._audit_list.hint.cget('text'),
                         self.win._getTabStr('stat_audit_more').format(5))
        self.assertNotIn(('security', 'notices_open'), self.win._audit_tiles.tiles)


    # ---------------------------------------------------------------- A5
    def test_kind_filter(self):
        self.assertEqual(self.win._kind_ids, ['', 'ban', 'link_down', 'link_up', 'rtt_timeout'])
        self.win._kind_box.current(1)
        self.win._audit_kind_chosen()
        self.root.update()
        self.assertEqual([r[4] for r in self.rows()], ['telnet'])
        self.win._area_vars['security'].set(False)                      # kind stays chosen without events
        self.win._audit_area_toggled()
        self.root.update()
        self.assertEqual(self.rows(), [])
        self.assertEqual(self.win._kind_box.get(), 'ban')

    def test_open_jumps(self):
        calls = []
        manager = self.root_win.toplevel_manager
        manager.open_security_win = lambda tab='': calls.append(('security', tab))
        manager.open_RoutingTab_win = lambda *a: calls.append(('routing',))
        self.win._audit_list._open('0')                                 # rtt timeout (routing)
        self.win._audit_list._open('1')                                 # ban (security)
        self.win._audit_list._open('99')                                # no such row
        self.assertEqual(calls, [('routing',), ('security', 'bans')])
        del manager.open_RoutingTab_win
        self.win._audit_list._open('0')                                 # no window, area without views
        from gui.plots.statistic.model import AUDIT
        self.assertEqual(self.win.model.area, AUDIT)

    def test_export_csv(self):
        import os
        import tempfile
        path = os.path.join(tempfile.mkdtemp(), 'events.csv')
        with mock.patch('gui.plots.statistic.window.filedialog.asksaveasfilename', return_value=path):
            self.win._audit_export()
        self.assertTrue(self.pump(lambda: os.path.exists(path) and os.path.getsize(path) > 0, timeout=5))
        time.sleep(0.2)
        with open(path, encoding='utf-8') as file:
            lines = file.read().splitlines()
        s = self.win._getTabStr
        self.assertEqual(lines[0].split(',')[0], s('stat_win_ev_time'))
        self.assertEqual(len(lines), 4)
        self.assertIn('MD2BBB', lines[1])
        self.assertNotIn('{', ''.join(lines))


if __name__ == '__main__':
    unittest.main()
