"""Hourly counters in memory (core/statistics/hourly.py) and the statistics provider 'meshtastic'
(core/statistics/mesh_provider.py) with fake mesh ports (mesh_status()/mesh_nodes() of MeshPortBase)."""
import threading
import time
import tkinter as tk
import unittest
from types import SimpleNamespace

from core.statistics.hourly import HourlyCounters, hour_start
from core.statistics.hub import StatisticsHub
from core.statistics.mesh_provider import MeshStatProvider, make
from core.statistics.types import Query
from stats_facade_fake import stats_facade

H0 = hour_start(1_800_000_000.0)


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


class TestHourlyCounters(unittest.TestCase):
    def test_add_and_seen_per_hour(self):
        clock = Clock(H0 + 10)
        ring = HourlyCounters(clock=clock)
        ring.add('rx_text')
        ring.add('rx_text', 2)
        ring.seen('nodes', 'MD1AAA')
        ring.seen('nodes', 'MD1AAA')              # same node, same hour: once
        ring.seen('nodes', 'MD2BBB')
        clock.now = H0 + 3600 + 5
        ring.seen('nodes', 'MD1AAA')              # next hour: counted again
        self.assertEqual(ring.hours(), [(H0, {'rx_text': 3, 'nodes': 2}), (H0 + 3600, {'nodes': 1})])
        self.assertEqual(ring.total('nodes'), 3)
        self.assertEqual(ring.hours(H0 + 3600), [(H0 + 3600, {'nodes': 1})])
        self.assertEqual(ring.hours(0, H0 + 3600), [(H0, {'rx_text': 3, 'nodes': 2})])

    def test_keeps_only_the_newest_hours(self):
        clock = Clock(H0)
        ring = HourlyCounters(hours=3, clock=clock)
        for i in range(5):
            clock.now = H0 + i * 3600
            ring.add('x')
        self.assertEqual([h for h, _c in ring.hours()], [H0 + 2 * 3600, H0 + 3 * 3600, H0 + 4 * 3600])

    def test_threads_lose_nothing(self):
        ring = HourlyCounters(clock=lambda: H0 + 1)
        workers = [threading.Thread(target=lambda: [ring.add('n') for _ in range(2000)]) for _ in range(4)]
        for w in workers:
            w.start()
        for w in workers:
            w.join()
        self.assertEqual(ring.total('n'), 8000)


class FakeMeshPort:
    def __init__(self, name, status, nodes, ring=None):
        self.portname = name
        self._status = status
        self._nodes = nodes
        if ring is not None:
            self.mesh_hourly = ring

    def mesh_status(self):
        return dict(self._status)

    def mesh_nodes(self):
        return list(self._nodes)


def status(**kw):
    base = dict(state='connected', backend='meshtastic', nodes=0, rx_ax25=0, rx_text=0, rx_foreign=0, rx_unknown=0,
                rx_other_channel=0, tx_ax25=0, tx_dropped=0, tx_refused_conn=0, tx_too_long=0, tx_blocked_pid=0,
                tx_refused_digi=0)
    base.update(kw)
    return base


def ports(now, with_ring=True):
    ring = None
    if with_ring:
        clock = Clock(H0 + 100)
        ring = HourlyCounters(clock=clock)
        for _ in range(4):
            ring.add('rx_text')
        ring.seen('nodes', 'MD1AAA')
        ring.seen('nodes', 'MD2BBB')
        clock.now = H0 + 3600 + 100
        ring.add('rx_text')
        ring.add('tx_ax25', 3)
        ring.seen('nodes', 'MD1AAA')
    return {
        2: SimpleNamespace(portname='VHF'),                                      # no mesh port
        5: FakeMeshPort('Mesh-LoRa', status(nodes=2, rx_text=5, rx_ax25=7, tx_ax25=3, tx_too_long=1, tx_refused_digi=1),
                        [dict(call='MD1AAA', node='!a1b2c3d4', hops=1, seen=now - 30),
                         dict(call='MD2BBB', node='!0badf00d', hops=3, seen=now - 4000)], ring),
        6: FakeMeshPort('MeshCore', status(backend='meshcore', state='connecting'), []),
    }


class TestMeshProvider(unittest.TestCase):
    def setUp(self):
        self.now = H0 + 2 * 3600 + 60
        self.ps = ports(self.now)
        self.prov = MeshStatProvider(get_ports=lambda: self.ps, clock=lambda: self.now)

    def test_only_mesh_ports(self):
        self.assertTrue(self.prov.available()[0])
        self.assertEqual([(e.id, e.label) for e in self.prov.entities('port')], [('5', '5 Mesh-LoRa'),
                                                                                  ('6', '6 MeshCore')])
        self.assertEqual(MeshStatProvider(get_ports=lambda: {2: SimpleNamespace()}).available(),
                         (False, 'stat_no_mesh'))

    def test_series_from_the_ring(self):
        query = Query(['rx_text', 'nodes', 'tx_ax25'], H0, H0 + 3 * 3600, resolution='hour')
        result = self.prov.series(query)
        self.assertEqual(result.resolution, 'hour')
        by = {(s.metric_id, s.entity_id): s.values for s in result.series}
        self.assertEqual(by[('rx_text', '5')], [4.0, 1.0, None])
        self.assertEqual(by[('nodes', '5')], [2.0, 1.0, None])
        self.assertEqual(by[('tx_ax25', '5')], [0.0, 3.0, None])
        self.assertNotIn(('rx_text', '6'), by)                              # port without ring: no series

    def test_day_sums_counters_nodes_busiest_hour(self):
        query = Query(['rx_text', 'nodes'], H0 - 86400, H0 + 86400, resolution='day')
        by = {s.metric_id: [v for v in s.values if v is not None] for s in self.prov.series(query).series}
        self.assertEqual(sum(by['rx_text']), 5.0)                           # both hours, whichever day(s)
        self.assertEqual(max(by['nodes']), 2.0)

    def test_auto_takes_hours_and_without_ring_no_series(self):
        hub = StatisticsHub(None, factories=())
        hub.register(self.prov)
        self.assertEqual(hub.resolve_resolution('meshtastic', Query(['rx_text'], self.now - 3600, self.now)), 'hour')
        hub.stop(1.0)
        bare = MeshStatProvider(get_ports=lambda: ports(self.now, with_ring=False), clock=lambda: self.now)
        self.assertIsNone(bare.series(Query(['rx_text'], H0, H0 + 3600, resolution='hour')))
        self.assertEqual(bare.coverage(), {})

    def test_ports_table_counters_since_start(self):
        table = self.prov.table('ports', self.now - 3600, self.now)
        self.assertEqual(table.rows[0], ['5 Mesh-LoRa', 'meshtastic', 'connected', 2, 5, 7, 3, 0, 2])
        self.assertEqual(table.rows[1][:3], ['6 MeshCore', 'meshcore', 'connecting'])
        self.assertIsNone(table.total)          # WEB-76: the KPIs nodes_now / rx_text show the sums
        self.assertIsNone(self.prov.table('ports', self.now - 7 * 86400, self.now - 86400))

    def test_nodes_table_newest_first(self):
        rows = self.prov.table('nodes', self.now - 3600, self.now).rows
        self.assertEqual(rows, [['MD1AAA', '!a1b2c3d4', 1, 30.0, '5 Mesh-LoRa'],
                                ['MD2BBB', '!0badf00d', 3, 4000.0, '5 Mesh-LoRa']])

    def test_kpis(self):
        kpis = {k.id: (k.value, k.title_key) for k in self.prov.kpis(H0, self.now)}
        self.assertEqual(kpis['ports'][0], 2.0)
        self.assertEqual(kpis['nodes_now'][0], 2.0)
        self.assertEqual(kpis['rx_text'], (5.0, 'stat_k_mesh_rx_text'))
        bare = MeshStatProvider(get_ports=lambda: ports(self.now, with_ring=False), clock=lambda: self.now)
        self.assertEqual({k.id: k.title_key for k in bare.kpis(H0, self.now)}['rx_text'],
                         'stat_k_mesh_rx_text_start')

    def test_snapshot_and_make(self):
        snap = self.prov.snapshot()
        self.assertEqual(snap.state['meshtastic']['5']['tx_too_long'], 1)
        self.assertIsNone(make(None))
        prov = make(SimpleNamespace(port_manager=SimpleNamespace(ax25_ports=self.ps)))
        self.assertTrue(prov.available()[0])

    def test_broken_port_is_skipped(self):
        class Broken(FakeMeshPort):
            def mesh_status(self):
                raise RuntimeError('link gone')

            def mesh_nodes(self):
                raise RuntimeError('link gone')
        self.ps[7] = Broken('X', {}, [])
        self.assertEqual(len(self.prov.table('ports', self.now - 60, self.now).rows), 3)
        self.assertEqual(len(self.prov.table('nodes', self.now - 60, self.now).rows), 2)


class TestMeshWindow(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        now = time.time()
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(MeshStatProvider(get_ports=lambda: ports(now)))
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(),
                                   get_PH_mainGUI=lambda: core,
                                   get_ui_client=lambda: stats_facade(core))
        from gui.plots.statistic.window import StatWindow
        self.win = StatWindow(root_win)

    def tearDown(self):
        if hasattr(self, 'win'):
            self.win.destroy_win()
            self.hub.stop(timeout=2.0)
            self.root.destroy()

    def pump(self, until, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.root.update()
            if until():
                return True
            time.sleep(0.02)
        return False

    def test_every_view_loads(self):
        for view in ('traffic', 'nodes'):
            self.assertTrue(self.win.model.select('meshtastic', view))
            self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._entity_list))
            self.assertTrue(self.pump(lambda: self.win._pending == 0))
        self.assertEqual(sorted([e.id for e in self.win._entity_list]), ['5', '6'])
        tree = self.win._widgets[1].tree.tree
        self.assertEqual(len(tree.get_children()), 3)                       # 2 nodes + total


if __name__ == '__main__':
    unittest.main()
