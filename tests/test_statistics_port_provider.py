"""Statistics provider 'ports' (core/statistics/port_provider.py, S3) with a fake MH."""
import json
import unittest
from datetime import datetime
from unittest.mock import MagicMock

from core.statistics.hub import StatisticsHub
from core.statistics.port_provider import PortStatProvider, make
from core.statistics.types import Query

from stat_fake import row

T = datetime(2026, 12, 19, 10, 0, 0).timestamp()


def _port(name):
    port = MagicMock()
    port.portname = name
    return port


class FakeMH:
    def __init__(self):
        self.rows = {0: [], 1: []}
        self.calls = []
        self.port_statistic = MagicMock()
        self.port_statistic._db = object()

    def PortStat_get_data_by_port_range(self, port_id, since, to=None):
        self.calls.append((port_id, since, to))
        return [r for r in self.rows.get(port_id, [])
                if since <= datetime.strptime(r[1], '%Y-%m-%d %H:%M:%S') < to]

    def get_port_byte_counters(self):
        return {0: (1000, 400, 10, 4)}

    def get_bandwidth(self, port_id, baud=1200):
        return [50.0] + [0.0] * 59 if port_id == 0 else [0.0] * 60


class TestPortProvider(unittest.TestCase):

    def setUp(self):
        self.mh = FakeMH()
        self.mh.rows[0] = [
            row('2026-12-19 10:05:00', 0, N_pack=10, n_I=6, I=600, n_REJ=3, n_UI=4, UI=200,
                DATA_W_HEADER=800, DATA=500),
            row('2026-12-19 10:06:00', 0, N_pack=2, n_RR=2, RR=32, DATA_W_HEADER=32),
            row('2026-12-19 11:30:00', 0, N_pack=1, n_I=1, I=100, DATA_W_HEADER=100, DATA=80),
        ]
        self.mh.rows[1] = [row('2026-12-19 10:10:00', 1, N_pack=5, n_UI=5, UI=150, DATA_W_HEADER=150)]
        self.prov = PortStatProvider(lambda: self.mh, lambda: {0: _port('DW'), 1: _port('AXIP')},
                                     get_port_cfgs=lambda: {0: {'parm_baud': 1200}, 1: {'parm_baud': 9600}},
                                     clock=lambda: T)

    def test_describe_json_ready(self):
        desc = self.prov.describe()
        json.dumps(desc)
        ids = {m['id'] for m in desc['metrics']}
        self.assertTrue({'frames', 'bytes', 'payload', 'busy_pct', 'rej_ratio', 'n_UI', 'bytes_UA'} <= ids)
        self.assertTrue(all(len(m['cli_label']) <= 12 for m in desc['metrics']))

    def test_entities(self):
        self.assertEqual([(e.id, e.label) for e in self.prov.entities('port')], [('0', '0 DW'), ('1', '1 AXIP')])
        self.assertEqual(self.prov.entities('link'), [])

    def test_available(self):
        self.assertEqual(self.prov.available(), (True, ''))
        self.mh.port_statistic._db = None
        self.assertEqual(self.prov.available(), (False, 'stat_no_db'))
        self.assertEqual(PortStatProvider(lambda: None, dict).available(), (False, 'stat_no_mh'))

    def test_series_hourly_sums(self):
        q = Query(['frames', 'n_I', 'busy_pct', 'rej_ratio'], T, T + 3 * 3600, 'hour', ['0'])
        res = self.prov.series(q)
        self.assertEqual(len(res.buckets), 3)
        by = {s.metric_id: s.values for s in res.series}
        self.assertEqual(by['frames'], [12.0, 1.0, None])
        self.assertEqual(by['n_I'], [6.0, 1.0, None])
        self.assertEqual(by['rej_ratio'], [50.0, 0.0, None])
        self.assertAlmostEqual(by['busy_pct'][0], 832 / (150 * 3600) * 100, places=3)
        self.assertEqual(by['busy_pct'][2], 0.0)       # active port, hour without frames: idle (review STATISTIK-24)
        self.assertEqual(res.coverage, [round(2 / 60, 4), round(1 / 60, 4), 0.0])
        # one DB range query per port, not per metric
        self.assertEqual(len(self.mh.calls), 1)

    def test_series_all_ports(self):
        res = self.prov.series(Query(['frames'], T, T + 3600, 'hour'))
        self.assertEqual([(s.entity_id, s.values) for s in res.series], [('0', [12.0]), ('1', [5.0])])

    def test_busy_of_a_port_without_any_data_stays_unknown(self):
        res = self.prov.series(Query(['busy_pct'], T + 30 * 86400, T + 30 * 86400 + 3600, 'hour', ['0']))
        self.assertEqual(res.series[0].values, [None])

    def test_types_table(self):
        tab = self.prov.table('types', T, T + 3 * 3600)
        by_type = {r[0]: r for r in tab.rows}
        self.assertEqual([r[0] for r in tab.rows[:2]], ['UI', 'I'])          # sorted by count
        self.assertEqual(by_type['I'][1:3], [7, 700])
        self.assertEqual(by_type['UI'][1:3], [9, 350])
        self.assertEqual(by_type['I'][4], 100.0)                           # average size
        # WEB-76: labelled, the sums of the columns (the fixture's type counters add up to 21, N_pack to 18)
        self.assertEqual(tab.total[:3], ['Total', 21, sum(r[2] for r in tab.rows)])

    def test_ports_table_header_is_not_tx(self):
        tab = self.prov.table('ports', T, T + 3 * 3600)
        p0 = tab.rows[0]
        self.assertEqual(p0[:7], ['0 DW', 13, 7, 4, 580, 352, 3])
        self.assertEqual(tab.total[1], 18)

    def test_kpis(self):
        self.assertEqual([(k.id, k.value) for k in self.prov.kpis(T, T + 3 * 3600)],
                         [('frames', 18.0), ('bytes', 1082.0), ('active_ports', 2.0)])

    def test_snapshot(self):
        snap = self.prov.snapshot()
        json.dumps(snap.to_dict())
        p0 = snap.state['ports']['0']
        self.assertEqual((p0['rx_bytes'], p0['tx_bytes'], p0['baud']), (1000, 400, 1200))
        self.assertAlmostEqual(p0['busy_pct_10min'], 50 / 60, places=2)
        self.assertEqual(p0['busy_pct_peak_10s'], 50.0)
        self.assertEqual(snap.state['ports']['1']['rx_bytes'], 0)

    def test_via_hub_and_make(self):
        hub = StatisticsHub(factories=[])
        hub.register(self.prov)
        self.assertEqual(hub.providers()[0]['id'], 'ports')
        self.assertEqual(hub.series('ports', Query(['frames'], T, T + 3600)).resolution, 'minute')
        self.assertIsNone(make(None))
        core = MagicMock()
        core.get_MH = self.mh
        core.port_manager.ax25_ports = {0: _port('DW')}
        self.assertEqual([e.id for e in make(core).entities('port')], ['0'])



class TestConnAndHeardKpis(unittest.TestCase):
    """ public KPIs connects_in/out (connection history) and stations_heard (MH, only up to now) """

    def setUp(self):
        from datetime import timedelta
        self.mh = FakeMH()
        t0 = datetime.fromtimestamp(T)
        e = lambda m, inc, disco=False, inter=False: dict(time=t0 + timedelta(minutes=m), conn_incoming=inc,
                                                         disco=disco, inter_connect=inter)
        hist = [e(1, True), e(2, True, disco=True), e(3, False), e(4, True, inter=True), e(5, True)]
        self.mh.get_conn_hist_range = MagicMock(side_effect=lambda a, b: [h for h in hist if a <= h['time'] < b])
        self.mh.heard_calls_since = MagicMock(return_value={'MD1AAA', 'MD1AAA-2', 'MD2BBB'})
        self.now = T + 3600
        self.prov = PortStatProvider(lambda: self.mh, lambda: {0: _port('DW')},
                                     get_port_cfgs=lambda: {0: {'parm_baud': 1200}}, clock=lambda: self.now)

    def kpis(self, start, end):
        return {k.id: k.value for k in self.prov.kpis(start, end)}

    def test_connects_and_heard_up_to_now(self):
        k = self.kpis(T, self.now)
        self.assertEqual((k['connects_in'], k['connects_out'], k['stations_heard']), (2.0, 1.0, 3.0))
        self.mh.heard_calls_since.assert_called_once_with(datetime.fromtimestamp(T))

    def test_past_range_has_connects_but_no_heard(self):
        k = self.kpis(T, T + 150)                   # ends 57.5 min before now: MH cannot answer
        self.assertEqual((k['connects_in'], k['connects_out']), (1.0, 0.0))
        self.assertNotIn('stations_heard', k)

    def test_old_mh_without_methods_keeps_the_three_kpis(self):
        del self.mh.get_conn_hist_range, self.mh.heard_calls_since
        self.assertEqual(set(self.kpis(T, self.now)), {'frames', 'bytes', 'active_ports'})

    def test_mh_error_leaves_the_kpi_out(self):
        self.mh.get_conn_hist_range.side_effect = RuntimeError('db')
        self.assertNotIn('connects_in', self.kpis(T, self.now))

    def test_kpis_are_public_through_the_hub(self):
        hub = StatisticsHub(factories=[])
        hub.register(self.prov)
        ids = {k.id for _pid, k in hub.kpis(T, self.now, public_only=True)}
        self.assertTrue({'connects_in', 'connects_out', 'stations_heard'} <= ids)


class TestPortKinds(unittest.TestCase):
    """ table port_kinds: sums of radio and IP ports, total over all (monthly report §3, B-0322) """

    def setUp(self):
        from datetime import timedelta
        self.mh = FakeMH()
        self.mh.rows[0] = [row('2026-12-19 10:05:00', 0, N_pack=10, DATA_W_HEADER=800)]
        self.mh.rows[1] = [row('2026-12-19 10:10:00', 1, N_pack=5, DATA_W_HEADER=150)]
        t0 = datetime.fromtimestamp(T)
        e = lambda m, port, inc, disco=False: dict(time=t0 + timedelta(minutes=m), port_id=port,
                                                   conn_incoming=inc, disco=disco, inter_connect=False)
        hist = [e(1, 0, True), e(2, 0, False), e(3, 1, True), e(4, 1, True, disco=True), e(5, None, True),
                e(6, 7, False)]                                  # port 7: not configured -> IP side
        self.mh.get_conn_hist_range = MagicMock(side_effect=lambda a, b: [h for h in hist if a <= h['time'] < b])
        self.mh.heard_calls_by_port = MagicMock(return_value={0: {'MD1AAA', 'MD2BBB'}, 1: {'MD2BBB', 'MD3CCC'}})
        self.now = T + 3600
        self.cfgs = {0: {'parm_baud': 1200, 'parm_PortTyp': 'KISSSER'}, 1: {'parm_baud': 9600, 'parm_PortTyp': 'AXIP'},
                     2: {'parm_PortTyp': 'NEWTYPE'}}
        self.prov = PortStatProvider(lambda: self.mh, lambda: {0: _port('DW'), 1: _port('AXIP'), 2: _port('X')},
                                     get_port_cfgs=lambda: self.cfgs, clock=lambda: self.now)

    def test_radio_ip_and_total(self):
        tab = self.prov.table('port_kinds', T, self.now)
        self.assertEqual(tab.rows, [['stat_kind_radio', 1, 10, 1, 1, 2],
                                    ['stat_kind_ip', 2, 5, 2, 1, 2]])
        self.assertEqual(tab.total, ['Total', 3, 15, 3, 2, 3])       # MD2BBB on both sides counts once

    def test_kind_of_port_types(self):
        for typ in ('KISSSER', 'kisstcp', '6PACK', 'AX25KERNEL', 'AGWPE-TCP', 'MESHTASTIC', 'MESHCORE'):
            self.cfgs[0]['parm_PortTyp'] = typ
            self.assertEqual(self.prov.port_kind(0), 'radio', typ)
        for typ in ('AXIP', 'TELNET', 'TNC2-EMU', 'TNC-EMU-TCP-SRV', 'TNC-EMU-TCP-CL', 'INTERN', '', 'NEWTYPE'):
            self.cfgs[0]['parm_PortTyp'] = typ
            self.assertEqual(self.prov.port_kind(0), 'ip', typ)
        self.assertEqual(self.prov.port_kind(9), 'ip')                 # unknown port: safe side

    def test_kind_port_switch_wins(self):
        # PRIO 43 (cfg/port_kind.py): parm_port_kind 'radio'/'ip' wins over the type, 'auto' follows the type
        self.cfgs[0]['parm_PortTyp'] = 'KISSTCP'
        self.cfgs[0]['parm_port_kind'] = 'ip'
        self.assertEqual(self.prov.port_kind(0), 'ip')
        self.cfgs[0]['parm_port_kind'] = 'auto'
        self.assertEqual(self.prov.port_kind(0), 'radio')
        self.cfgs[0]['parm_PortTyp'] = 'AXIP'
        self.cfgs[0]['parm_port_kind'] = 'radio'
        self.assertEqual(self.prov.port_kind(0), 'radio')

    def test_past_range_without_heard(self):
        tab = self.prov.table('port_kinds', T, T + 600)
        self.assertEqual([r[5] for r in tab.rows] + [tab.total[5]], [None, None, None])
        self.assertEqual([r[3] for r in tab.rows], [1, 2])

    def test_without_mh_methods(self):
        del self.mh.get_conn_hist_range, self.mh.heard_calls_by_port
        tab = self.prov.table('port_kinds', T, self.now)
        self.assertEqual(tab.rows[0][3:], [None, None, None])
        self.assertEqual(tab.total, ['Total', 3, 15, None, None, None])

    def test_public_and_in_ports_view(self):
        tables = {t.id: t for t in self.prov.tables()}
        self.assertTrue(tables['port_kinds'].public)
        views = {v.id: v for v in self.prov.views()}
        self.assertIn(['port_kinds'], [p.refs for p in views['ports'].panels])


class TestMHAccessors(unittest.TestCase):
    """ ax25MHList.heard_calls_since and ax25Statistics.MH.get_conn_hist_range (memory, no database) """

    def test_heard_calls_since(self):
        from types import SimpleNamespace
        from ax25.ax25_util.ax25MHList import MHList
        mh = MHList.__new__(MHList)
        t0 = datetime(2026, 12, 19, 10, 0, 0)
        mh._MH_db = {0: {'MD1AAA': SimpleNamespace(last_seen=t0), 'MD2BBB': SimpleNamespace(last_seen=None)},
                     1: {'MD1AAA': SimpleNamespace(last_seen=t0), 'MD3CCC-1': SimpleNamespace(last_seen=t0.replace(hour=9))}}
        self.assertEqual(mh.heard_calls_since(t0), {'MD1AAA'})
        self.assertEqual(mh.heard_calls_since(t0.replace(hour=8)), {'MD1AAA', 'MD3CCC-1'})

    def test_heard_calls_by_port(self):
        from types import SimpleNamespace
        from ax25.ax25_util.ax25MHList import MHList
        mh = MHList.__new__(MHList)
        t0 = datetime(2026, 12, 19, 10, 0, 0)
        mh._MH_db = {0: {'MD1AAA': SimpleNamespace(last_seen=t0), 'MD2BBB': SimpleNamespace(last_seen=None)},
                     1: {'MD1AAA': SimpleNamespace(last_seen=t0.replace(hour=9))}}
        self.assertEqual(mh.heard_calls_by_port(t0), {0: {'MD1AAA'}})

    def test_conn_hist_range_without_database(self):
        from datetime import timedelta
        from ax25.ax25_util.ax25Statistics import MH
        t0 = datetime(2026, 12, 19, 10, 0, 0)
        mh = MH.__new__(MH)
        mh._init_conn_hist_state([{'time': t0 + timedelta(minutes=m), 'from_call': 'MD1AAA'} for m in range(5)])
        got = mh.get_conn_hist_range(t0 + timedelta(minutes=1), t0 + timedelta(minutes=3))
        self.assertEqual([e['time'].minute for e in got], [1, 2])


if __name__ == '__main__':
    unittest.main()
