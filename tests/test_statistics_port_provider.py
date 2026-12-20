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
        self.assertEqual(tab.total[1], 18)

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


if __name__ == '__main__':
    unittest.main()
