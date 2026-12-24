"""Statistics provider 'portgroup' (D3: who is heard on which member of a port group) with fake groups
(the snapshot()/station_rows() contract of ax25/ax25_ports/port_group.PortGroup), and its views in the
statistics window."""
import time
import tkinter as tk
import unittest
from types import SimpleNamespace

from core.statistics.hub import StatisticsHub
from core.statistics.portgroup_provider import PortGroupStatProvider, make
from stats_facade_fake import stats_facade

NOW = 1_800_000_000.0


class FakeGroup:
    """ snapshot()/station_rows() as PortGroup returns them """

    def __init__(self, primary, members, stations, name='', last_s=True, history=None):
        self.primary = primary
        if history is not None:
            self.history = lambda: [dict(h, ports={p: dict(c) for p, c in h['ports'].items()}) for h in history]
        self._members = members
        self._stations = stations
        self._name = name
        self._last_s = last_s

    def snapshot(self):
        return dict(primary=self.primary, cfg_primary=self.primary, name=self._name, tx_mode='last_rx',
                    on_air=None, stations=len(self._stations), warn=[],
                    members=[dict(port=p, rx_only=p == 9, **c) for p, c in self._members.items()])

    def station_rows(self):
        rows = []
        for call, ports, last_port, age in self._stations:
            row = dict(call=call, ports=dict(ports), first={p: n // 2 for p, n in ports.items()},
                       only_here={p: 1 for p in ports if p == last_port}, first_port=last_port,
                       last_port=last_port, tx_port=last_port, tx_reason='last_rx', dist_km=None, age_s=age)
            if self._last_s:
                row['last_s'] = {p: age + 10.0 * i for i, p in enumerate(sorted(ports, key=lambda p: p != last_port))}
            rows.append(row)
        return sorted(rows, key=lambda r: r['age_s'])


def counters(rx, first, dup, echo, only, tx):
    return dict(rx=rx, first=first, dup=dup, echo=echo, only_here=only, tx=tx, tx_wait=0)


def groups(last_s=True):
    return {
        1: FakeGroup(1, {1: counters(120, 90, 30, 4, 20, 40), 3: counters(80, 30, 50, 2, 6, 10)},
                     [('MD1AAA', {1: 40, 3: 12}, 1, 5.0), ('MD2BBB', {3: 9}, 3, 70.0),
                      ('MD3CCC', {1: 3, 3: 3}, 3, 300.0)], name='2m Nord+Süd', last_s=last_s),
        4: FakeGroup(4, {4: counters(10, 10, 0, 0, 10, 2), 9: counters(0, 0, 0, 0, 0, 0)},
                     [('MD1AAA', {4: 2}, 4, 30.0)], last_s=last_s),
    }


def provider(gs=None, clock=NOW):
    ports = {1: SimpleNamespace(portname='2m-N'), 3: SimpleNamespace(portname='2m-S'),
             4: SimpleNamespace(portname='70cm'), 9: SimpleNamespace(portname='70cm-RX')}
    return PortGroupStatProvider(get_groups=lambda: groups() if gs is None else gs, get_ports=lambda: ports,
                                 clock=lambda: clock)


class TestPortGroupProvider(unittest.TestCase):
    def test_not_available_without_groups(self):
        self.assertEqual(provider({}).available(), (False, 'stat_no_portgroup'))
        self.assertTrue(provider().available()[0])

        def broken():
            raise RuntimeError('port manager gone')
        self.assertFalse(PortGroupStatProvider(get_groups=broken).available()[0])

    def test_entities_groups_and_stations_once(self):
        prov = provider()
        self.assertEqual([(e.id, e.label) for e in prov.entities('group')], [('1', '2m Nord+Süd'), ('4', '4 70cm')])
        self.assertEqual([e.id for e in prov.entities('station')], ['MD1AAA', 'MD2BBB', 'MD3CCC'])

    def test_members_table_counters_primary_and_rx_only(self):
        table = provider().table('members', NOW - 3600, NOW)
        self.assertEqual(table.rows[0], ['1 2m-N *', 120, 90, 30, 4, 20, 40])
        self.assertEqual(table.rows[3][0], '9 70cm-RX (RX)')
        self.assertEqual(table.total, ['Total', 210, 130, 80, 6, 36, 52])
        only_first = provider().table('members', NOW - 3600, NOW, entity_ids=['4'])
        self.assertEqual([r[0] for r in only_first.rows], ['4 70cm *', '9 70cm-RX (RX)'])

    def test_stations_per_port_last_heard_and_tx(self):
        rows = provider().table('stations', NOW - 3600, NOW, entity_ids=['MD1AAA']).rows
        self.assertEqual(rows, [
            ['MD1AAA', '1 2m-N ◀', 40, 20, 1, 5.0, 'stat_pg_tx_last_rx'],
            ['MD1AAA', '3 2m-S', 12, 6, 0, 15.0, ''],
            ['MD1AAA', '4 70cm ◀', 2, 1, 1, 30.0, 'stat_pg_tx_last_rx'],      # heard by the second group too
        ])

    def test_without_last_s_only_last_port_has_a_time(self):
        rows = provider(groups(last_s=False)).table('stations', NOW - 3600, NOW, entity_ids=['MD1AAA']).rows
        self.assertEqual([r[5] for r in rows], [5.0, None, 30.0])

    def test_histogram_rows(self):
        table = provider().table('station_ports', NOW - 3600, NOW, entity_ids=['MD3CCC'])
        self.assertEqual(table.rows, [['MD3CCC / 1', 3, 1, 0], ['MD3CCC / 3', 3, 1, 1]])

    def test_past_period_has_no_data(self):
        prov = provider()
        self.assertIsNone(prov.table('members', NOW - 7 * 86400, NOW - 86400))
        self.assertEqual(prov.kpis(NOW - 7 * 86400, NOW - 86400), [])

    def test_kpis_and_snapshot(self):
        kpis = {k.id: k.value for k in provider().kpis(NOW - 3600, NOW)}
        self.assertEqual(kpis, {'groups': 2.0, 'stations': 3.0, 'only_here_pct': round(100 * 36 / 130, 1)})
        snap = provider().snapshot()
        self.assertEqual(snap.state['portgroup']['1']['members']['3']['dup'], 50)
        self.assertEqual(snap.state['portgroup']['4']['stations'], 1)
        self.assertIsNone(provider({}).snapshot())

    def test_a_broken_group_is_skipped(self):
        class Broken:
            def snapshot(self):
                raise RuntimeError('lock')

            def station_rows(self):
                raise RuntimeError('lock')
        gs = groups()
        gs[7] = Broken()
        prov = provider(gs)
        self.assertEqual([e.id for e in prov.entities('group')], ['1', '4'])
        self.assertEqual(len(prov.table('stations', NOW - 60, NOW).rows), 6)

    def test_make_needs_port_groups(self):
        self.assertIsNone(make(None))
        self.assertIsNone(make(SimpleNamespace(port_manager=SimpleNamespace())))
        pm = SimpleNamespace(get_port_groups=lambda: groups(), ax25_ports={})
        prov = make(SimpleNamespace(port_manager=pm))
        self.assertTrue(prov.available()[0])

    def test_hub_describes_views(self):
        hub = StatisticsHub(None, factories=())
        hub.register(provider())
        desc = hub.describe('portgroup')
        self.assertEqual([v['id'] for v in desc['views']], ['members', 'history', 'stations'])
        hub.stop(1.0)




def hist_groups():
    from core.statistics.hourly import hour_start
    h0 = hour_start(NOW) - 3 * 3600
    hist = [dict(hour_ts=h0, ports={1: dict(rx=10, first=8, dup=2, only_here=3), 3: dict(rx=5, first=2, dup=3,
                                                                                         only_here=0)}),
            # h0 + 1 h: no frames (missing in history)
            dict(hour_ts=h0 + 2 * 3600, ports={1: dict(rx=4, first=4, dup=0, only_here=1)})]
    gs = groups()
    gs[1] = FakeGroup(1, {1: counters(120, 90, 30, 4, 20, 40), 3: counters(80, 30, 50, 2, 6, 10)}, [],
                      history=hist)
    return gs, h0


class TestPortGroupHistory(unittest.TestCase):
    def test_series_per_member_hour_gaps_are_zero(self):
        from core.statistics.types import Query
        gs, h0 = hist_groups()
        prov = provider(gs)
        self.assertEqual([e.id for e in prov.entities('member')], ['1', '3', '4', '9'])
        self.assertEqual(prov.coverage()['hour'], h0)
        res = prov.series(Query(['first', 'only_here'], h0 - 3600, h0 + 4 * 3600, resolution='hour'))
        by = {(s.metric_id, s.entity_id): s.values for s in res.series}
        self.assertEqual(by[('first', '1')], [None, 8.0, 0.0, 4.0, 0.0])    # before the ring: no data
        self.assertEqual(by[('first', '3')], [None, 2.0, 0.0, 0.0, 0.0])
        self.assertEqual(by[('only_here', '1')], [None, 3.0, 0.0, 1.0, 0.0])
        self.assertEqual(by[('first', '4')], [None, 0.0, 0.0, 0.0, 0.0])      # group without history: 0
        only = prov.series(Query(['rx'], h0, h0 + 3 * 3600, resolution='hour', entity_ids=['3']))
        self.assertEqual([(s.entity_id, s.values) for s in only.series], [('3', [5.0, 0.0, 0.0])])
        day = prov.series(Query(['rx'], h0, h0 + 3 * 3600, resolution='day', entity_ids=['1']))
        self.assertEqual(sum(v or 0 for v in day.series[0].values), 14.0)

    def test_without_history_no_series(self):
        from core.statistics.types import Query
        prov = provider()
        self.assertIsNone(prov.series(Query(['rx'], NOW - 3600, NOW, resolution='hour')))
        self.assertEqual(prov.coverage(), {})

    def test_broken_history_is_ignored(self):
        from core.statistics.types import Query
        gs, h0 = hist_groups()
        gs[4].history = lambda: 1 / 0
        prov = provider(gs)
        self.assertIsNotNone(prov.series(Query(['rx'], h0, h0 + 3600, resolution='hour')))


class TestRealPortGroup(unittest.TestCase):
    """ the contract against ax25/ax25_ports/port_group.PortGroup itself (virtual clock) """

    def test_real_group_rows(self):
        from ax25.ax25_ports.port_group import PortGroup
        now = [1000.0]
        group = PortGroup(dict(primary=1, members=[1, 2, 3], name='Test'), clock=lambda: now[0])
        for i in range(5):
            group.rx_in(b'frame%d' % i, 2, 'MD1AAA')
            now[0] += 0.1
            group.rx_in(b'frame%d' % i, 1, 'MD1AAA')       # copy
            now[0] += 5.0
        group.rx_in(b'only3', 3, 'MD2BBB')
        now[0] += 10.0
        prov = PortGroupStatProvider(get_groups=lambda: {1: group}, clock=lambda: NOW)
        self.assertEqual([e.id for e in prov.entities('group')], ['1'])
        rows = prov.table('stations', NOW - 60, NOW).rows
        calls = {(r[0], r[1].split()[0]) for r in rows}
        self.assertIn(('MD1AAA', '2'), calls)
        self.assertIn(('MD2BBB', '3'), calls)
        aaa = [r for r in rows if r[0] == 'MD1AAA' and r[1].startswith('2')][0]
        self.assertEqual(aaa[2], 5)                                     # 5 frames heard on member 2
        members = prov.table('members', NOW - 60, NOW)
        self.assertEqual(len(members.rows), 3)
        self.assertEqual(members.rows[1][0], '2')                       # no port names: the id
        self.assertGreater(members.total[1], 0)


class TestPortGroupWindow(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(provider(clock=time.time()))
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
        for view in ('members', 'history', 'stations'):
            self.assertTrue(self.win.model.select('portgroup', view))
            self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._entity_list))
            self.assertTrue(self.pump(lambda: self.win._pending == 0))
        self.assertEqual(sorted([e.id for e in self.win._entity_list]), ['MD1AAA', 'MD2BBB', 'MD3CCC'])
        widgets = self.win._widgets
        self.assertTrue(widgets[0].fig.axes[0].patches)                 # histogram bars
        tree = widgets[1].tree.tree
        cells = [tree.item(i, 'values') for i in tree.get_children()]
        self.assertIn(self.win._getTabStr('stat_pg_tx_last_rx'), [c[6] for c in cells])   # key translated
        self.assertNotIn('stat_pg_tx_last_rx', [c[6] for c in cells])

    def test_total_row_label_translated(self):
        self.assertTrue(self.win.model.select('portgroup', 'members'))
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._entity_list))
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        tree = self.win._widgets[2].tree.tree
        last = tree.item(tree.get_children()[-1], 'values')
        self.assertEqual(last[0], self.win._getTabStr('stat_win_total'))


if __name__ == '__main__':
    unittest.main()
