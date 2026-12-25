"""User find 24.12. (route audit, tab NET/ROM): after the window refreshed itself the route table, the tiles and
the event list were empty. Two causes, both covered here:
- the NET/ROM provider read the routing snapshot right after asking for its nodes; the worker builds them only
  while somebody asked within 3 s, the window asks every 60 s - so it read a snapshot without nodes ('no routes');
- the window emptied its views on every refresh and drew a missing answer (None) as empty.
Invented calls only."""
import time
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from core.route_audit import rules as rl
from core.route_audit.engine import RouteAuditEngine
from core.routing import route_stat_provider as R
from core.statistics.hub import StatisticsHub
from tests.test_route_audit import FakeMH, provider
from tests.stats_facade_fake import stats_facade

NODES = [dict(call='MD4FAR', alias='FAR', best_peer='MD2NBR', routes=[
    dict(peer='MD2NBR', port_id=2, typ='I', route_quality=150, quality=153, lt=3, updated=99000.0)])]


class SnapEngine:
    """ routing engine stand-in: publishes a snapshot with the nodes only after `ready_after` requests """

    def __init__(self, ready_after):
        self.ready_after = ready_after
        self.wants = 0
        self.history = SimpleNamespace(path='')
        self.check = SimpleNamespace(paths={})
        self.best = SimpleNamespace(counts=lambda since: {})

    def want_snapshot(self, *parts):
        self.wants += 1

    def latest_snapshot(self):
        if self.wants >= self.ready_after:
            return {'nodes': NODES, 'check': {'pairs': []}, 'peers': [], 'parts': frozenset({'nodes', 'check'})}
        return {'nodes': [], 'peers': [], 'parts': frozenset({'peers', 'status'})}  # nodes not asked for


class TestNetRomSnapshot(unittest.TestCase):
    def prov(self, eng):
        return R.NetRomRoutesProvider(get_engine=lambda: eng, get_ports=lambda: {})

    def test_waits_for_the_nodes(self):
        eng = SnapEngine(ready_after=4)
        prov = self.prov(eng)
        with mock.patch.object(R, 'SNAP_POLL_S', 0.001):
            table = prov.routes(0, 1)
            kpis = prov.kpis(0, 1)
        self.assertEqual([r[1] for r in table.rows], ['MD4FAR'])
        self.assertEqual(kpis[0].value, 1.0)                             # NET/ROM destinations

    def test_no_snapshot_in_time_is_no_answer(self):
        prov = self.prov(SnapEngine(ready_after=10 ** 9))
        with mock.patch.object(R, 'SNAP_WAIT_S', 0.05), mock.patch.object(R, 'SNAP_POLL_S', 0.005):
            self.assertIsNone(prov.routes(0, 1))                         # not an empty table
            self.assertIsNone(prov.kpis(0, 1))
            self.assertIsNone(prov.facts())
            self.assertIsNone(prov.route_detail('MD4FAR|MD2NBR|2', 0, 1))

    def test_engine_without_marker_as_before(self):
        eng = SimpleNamespace(want_snapshot=lambda *p: None, latest_snapshot=lambda: {'nodes': NODES},
                              history=SimpleNamespace(path=''), check=SimpleNamespace(paths={}))
        self.assertEqual(len(self.prov(eng).routes(0, 1).rows), 1)


class TestEngineKeepsSuggestions(unittest.TestCase):
    def test_incomplete_kind_keeps_its_last_suggestions(self):
        sug = rl.Suggestion('N3|netrom|x', 'netrom', 'N3', 'ra_s_n3', {}, 'r', {}, 'b', 'medium')
        other = rl.Suggestion('A3|ax25|y', 'ax25', 'A3', 'ra_s_a3', {}, 'r', {}, 'b', 'low')
        answers = [{'netrom': {}, 'ax25': {}}, {'netrom': {'incomplete': True}, 'ax25': {}}]

        def rule_n(data, now, cfg):
            return [] if data['netrom'].get('incomplete') else [sug]
        clock = [1000.0]
        eng = RouteAuditEngine(None, rules=(('N3', 'netrom', rule_n), ('A3', 'ax25', lambda d, n, c: [other])),
                               clock=lambda: clock[0])
        eng.collect = lambda now: answers.pop(0)
        self.assertEqual({s.id for s in eng.suggestions()['open']}, {sug.id, other.id})
        clock[0] += 10 ** 4
        self.assertEqual({s.id for s in eng.suggestions(force=True)['open']}, {sug.id, other.id})


class TestWindowKeepsViews(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.hub = StatisticsHub(None, factories=())
        self.prov = provider(FakeMH())
        self.hub.register(self.prov)
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        self.root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(),
                                        get_ui_client=lambda: stats_facade(core))     # R64 S2: stats.*
        from gui.route_audit.window import RouteAuditWindow
        self.win = RouteAuditWindow(self.root_win)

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

    def test_refresh_without_answers_keeps_table_tiles_detail(self):
        self.win._nav.selection_set('ax25_routes')
        self.root.update()
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._rows))
        self.win._table.tree.selection_set('0')
        self.root.update()
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._detail.tree.get_children()))
        rows = len(self.win._table.tree.get_children())
        tiles = dict(self.win._tiles.tiles)
        detail = len(self.win._detail.tree.get_children())
        self.assertTrue(rows and tiles and detail)
        # the source has no answer now (snapshot not ready, provider failed): every request gives None
        for name in ('routes', 'kpis', 'route_detail'):
            setattr(self.prov, name, lambda *a, **k: None)
        time.sleep(0.01)                     # a new period end: new cache keys, the hub asks the provider again
        self.win.model.refresh()
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        self.root.update()
        self.assertEqual(len(self.win._table.tree.get_children()), rows)
        self.assertEqual(dict(self.win._tiles.tiles), tiles)
        self.assertEqual(len(self.win._detail.tree.get_children()), detail)
        self.assertEqual(len(self.win._rows), rows)

    def test_a_real_empty_answer_still_empties(self):
        self.win._nav.selection_set('ax25_routes')
        self.root.update()
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._rows))
        from core.statistics.types import Table
        self.prov.routes = lambda *a, **k: Table('routes', [])
        time.sleep(0.01)
        self.win.model.refresh()
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and not self.win._rows))
        self.assertEqual(self.win._table.tree.get_children(), ())


if __name__ == '__main__':
    unittest.main()
