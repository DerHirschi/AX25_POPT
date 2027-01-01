"""Statistics provider 'aprs_traffic' (core/statistics/aprs_provider.py): APRS packets, stations, messages,
IGate and digi from the APRS monitor counters. Invented calls (MD<n>xxx) only."""
import unittest
from datetime import datetime
from types import SimpleNamespace

from core.statistics.aprs_provider import APRSTrafficProvider
from core.statistics.hourly import HourlyCounters
from core.statistics.types import Query

H0 = datetime(2026, 6, 1, 10, 0, 0).timestamp()     # local clock hour
NOW = H0 + 3 * 3600 + 600


class _Stats:
    """ APRSmonStats stand-in: hourly ring with a settable clock, snapshot since start """
    def __init__(self, with_ring=True):
        self.t = H0
        self.started = H0
        self.hourly = HourlyCounters(clock=lambda: self.t) if with_ring else None
        self.snap = {'rf': 0, 'is': 0, 'dupes': 0, 'types': {}, 'stations': [], 'digis': [], 'igate': {},
                     'digi': {}}

    def snapshot(self, window='10m'):
        assert window == 'start'
        return dict(self.snap)

    def at(self, hour, *names):
        self.t = H0 + hour * 3600 + 60
        for name in names:
            self.hourly.add(name)


def _filled():
    st = _Stats()
    st.at(0, 'rx_rf', 'type:pos', 'st:MD1AAA', 'rx_rf', 'type:msg', 'st:MD2BBB', 'dg:MD9DIG', 'dec:digi_ok',
          'dec:ig_is_ok', 'rx_is', 'type:pos')
    st.at(1, 'rx_rf', 'type:pos', 'st:MD1AAA', 'dec:ig_is_ok', 'rx_is', 'type:msg', 'dec:ig_rf_ok',
          'dec:ig_dupe', 'dupes')
    st.at(3, 'rx_rf', 'type:wx', 'st:MD3CCC', 'dg:MD9DIG', 'dg:MD8DIG',
          'msg:tx', 'msg:tx', 'msg:ack', 'msg:rx', 'bcn:tx', 'bcn:tx', 'bcn:tx')      # DEV-APRS 85510f84
    return st


class TestWithRing(unittest.TestCase):
    def setUp(self):
        self.st = _filled()
        self.prov = APRSTrafficProvider(lambda: self.st, clock=lambda: NOW, get_open_msgs=lambda: 4)

    def test_kpis_for_the_range(self):
        kpis = {k.id: k.value for k in self.prov.kpis(H0, NOW)}
        self.assertEqual(kpis, {'rx': 6.0, 'stations': 3.0, 'msg': 2.0, 'igate_rf_is': 2.0, 'igate_is_rf': 1.0,
                                'digi': 1.0, 'msg_tx': 2.0, 'msg_rx': 1.0, 'bcn_tx': 3.0, 'msg_ack_rate': 50.0,
                                'msg_open': 4.0})
        kpis = {k.id: k.value for k in self.prov.kpis(H0 + 3600, H0 + 2 * 3600)}     # past hour only
        self.assertEqual((kpis['rx'], kpis['stations'], kpis['igate_rf_is']), (2.0, 1.0, 1.0))

    def test_series_per_hour_and_distinct_stations_per_day(self):
        q = Query(['rx_rf', 'rx_is', 'stations', 'digi'], H0, H0 + 4 * 3600, 'hour')
        res = {s.metric_id: s.values for s in self.prov.series(q).series}
        self.assertEqual(res['rx_rf'], [2.0, 1.0, None, 1.0])
        self.assertEqual(res['rx_is'], [1.0, 1.0, None, 0.0])
        self.assertEqual(res['stations'], [2.0, 1.0, None, 1.0])
        q = Query(['stations', 'rx_rf'], H0, H0 + 4 * 3600, 'day')
        res = {s.metric_id: s.values for s in self.prov.series(q).series}
        self.assertEqual(res['stations'], [3.0])         # MD1AAA in two hours counts once for the day
        self.assertEqual(res['rx_rf'], [4.0])

    def test_tables(self):
        types = self.prov.table('types', H0, NOW)
        self.assertEqual([r[:2] for r in types.rows], [['pos', 3], ['msg', 2], ['wx', 1]])
        self.assertIsNone(types.total)          # WEB-76: KPI rx shows the sum (6)
        dec = self.prov.table('decisions', H0, NOW)
        self.assertEqual(dec.rows[0], ['stat_aprs_part_igate', 'aprs_dec_ig_is_ok', 2])
        self.assertIn(['stat_aprs_part_digi', 'aprs_dec_digi_ok', 1], dec.rows)
        self.assertIsNone(dec.total)            # WEB-76: a sum of decision codes means nothing
        self.assertEqual(self.prov.table('stations', H0, NOW).rows, [['MD1AAA', 2], ['MD2BBB', 1], ['MD3CCC', 1]])
        self.assertEqual(self.prov.table('digis', H0, NOW).rows, [['MD9DIG', 2], ['MD8DIG', 1]])

    def test_unsent_messages(self):
        # APRS>STATISTIK-19 (b2d5025b): 'msg:unsent' = a message that never went out
        self.st.at(3, 'msg:unsent', 'msg:unsent')
        res = {s.metric_id: s.values
               for s in self.prov.series(Query(['msg_unsent'], H0, H0 + 4 * 3600, 'hour')).series}
        self.assertEqual(res['msg_unsent'], [0.0, 0.0, None, 2.0])
        self.assertIn('msg_unsent', {m.id for m in self.prov.metrics()})
        bars = [p.refs for v in self.prov.views() for p in v.panels if p.type == 'bar']
        self.assertTrue(any('msg_unsent' in refs for refs in bars))

    def test_tables_with_calls_are_sysop_only(self):
        public = {t.id: t.public for t in self.prov.tables()}
        self.assertEqual(public, {'types': True, 'decisions': True, 'stations': False, 'digis': False})
        self.assertTrue(self.prov.public)

    def test_messages_and_beacons(self):
        q = Query(['msg_tx', 'msg_ack', 'bcn_tx'], H0, H0 + 4 * 3600, 'hour')
        res = {s.metric_id: s.values for s in self.prov.series(q).series}
        self.assertEqual(res['msg_tx'], [0.0, 0.0, None, 2.0])
        self.assertEqual(res['bcn_tx'], [0.0, 0.0, None, 3.0])
        kpis = {k.id: k for k in self.prov.kpis(H0, H0 + 2 * 3600)}          # past range: no tx, no open count
        self.assertNotIn('msg_ack_rate', kpis)
        self.assertNotIn('msg_open', kpis)

        def broken():
            raise RuntimeError('pool')
        prov = APRSTrafficProvider(lambda: self.st, clock=lambda: NOW, get_open_msgs=broken)
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertNotIn('msg_open', {k.id for k in prov.kpis(H0, NOW)})

    def test_views_refer_to_known_ids(self):
        metrics = {m.id for m in self.prov.metrics()}
        tables = {t.id for t in self.prov.tables()}
        kpis = {k.id for k in self.prov.kpis(H0, NOW)}
        for view in self.prov.views():
            for panel in view.panels:
                known = {'kpi': kpis, 'table': tables, 'pie': tables}.get(panel.type, metrics)
                for ref in panel.refs:
                    self.assertIn(ref, known, (view.id, panel.type, ref))

    def test_no_weather(self):
        ids = {m.id for m in self.prov.metrics()} | {t.id for t in self.prov.tables()}
        self.assertFalse([i for i in ids if i.startswith('wx')])

    def test_coverage_from_the_ring(self):
        self.assertEqual(self.prov.coverage()['hour'], H0)


class TestWithoutRing(unittest.TestCase):
    def setUp(self):
        self.st = _Stats(with_ring=False)
        self.st.snap.update(rf=5, is_=0, types={'pos': 4, 'msg': 1}, stations=[('MD1AAA', 3), ('MD2BBB', 2)],
                            digis=[('MD9DIG', 1)], igate={'ig_is_ok': 2}, digi={'digi_ok': 1})
        self.st.snap['is'] = 2
        self.prov = APRSTrafficProvider(lambda: self.st, clock=lambda: NOW)

    def test_range_covering_the_start_uses_the_counters_since_start(self):
        kpis = {k.id: k.value for k in self.prov.kpis(H0 - 3600, NOW)}
        self.assertEqual(kpis['rx'], 7.0)
        self.assertEqual(kpis['igate_rf_is'], 2.0)
        self.assertNotIn('stations', kpis)              # top 10 only: no distinct count
        self.assertEqual(self.prov.table('stations', H0, NOW).rows, [['MD1AAA', 3], ['MD2BBB', 2]])

    def test_other_ranges_show_nothing(self):
        self.assertEqual(self.prov.kpis(H0 + 3600, NOW), [])          # starts after the program start
        self.assertEqual(self.prov.kpis(H0 - 3600, H0 + 3600), [])    # does not end now
        self.assertIsNone(self.prov.table('types', H0 + 3600, NOW))
        self.assertIsNone(self.prov.series(Query(['rx_rf'], H0, NOW, 'hour')))
        self.assertEqual(self.prov.coverage(), {})


class TestAvailability(unittest.TestCase):
    def test_without_aprs_station(self):
        prov = APRSTrafficProvider(lambda: None)
        self.assertEqual(prov.available(), (False, 'stat_aprs_no_station'))
        self.assertEqual(prov.kpis(H0, NOW), [])
        self.assertIsNone(prov.table('types', H0, NOW))

    def test_broken_source_is_unavailable(self):
        def boom():
            raise RuntimeError('gone')
        self.assertFalse(APRSTrafficProvider(boom).available()[0])

    def test_make(self):
        from core.statistics.aprs_provider import make
        self.assertIsNone(make(None))
        st = _Stats()
        prov = make(SimpleNamespace(get_aprs_ais=lambda: SimpleNamespace(mon_stats=st)))
        self.assertTrue(prov.available()[0])

    def test_registered_in_the_hub(self):
        from core.statistics.hub import DEFAULT_PROVIDERS
        self.assertIn('core.statistics.aprs_provider:make', DEFAULT_PROVIDERS)

    def test_texts_in_all_languages(self):
        from cfg.string_tab_stat import STR_TABLE_STAT, _APRS_MSG, _APRS_TRAFFIC
        prov = APRSTrafficProvider(lambda: _filled(), clock=lambda: NOW, get_open_msgs=lambda: 1)
        keys = {prov.title_key, 'stat_aprs_no_station', 'stat_aprs_part_igate', 'stat_aprs_part_digi'}
        keys |= {v.title_key for v in prov.views()} | {m.title_key for m in prov.metrics()}
        keys |= {k.title_key for k in prov.kpis(H0, NOW)}
        for t in prov.tables():
            keys.add(t.title_key)
            keys |= {c.title_key for c in t.columns}
        for key in keys:
            self.assertIn(key, STR_TABLE_STAT, key)
            self.assertEqual(len(STR_TABLE_STAT[key]), 11, key)
        for key, texts in list(_APRS_TRAFFIC.items()) + list(_APRS_MSG.items()):
            self.assertTrue(all(t.strip() for t in texts), key)


class TestRealMonitorCounters(unittest.TestCase):
    """ with the real APRSmonStats; uses its hourly ring once DEV-APRS has added it """
    def test_counts_reach_the_provider(self):
        from ax25aprs.aprs_mon_stats import APRSmonStats
        t = [NOW - 600]
        stats = APRSmonStats(clock=lambda: t[0])
        pos = {'from': 'MD1AAA', 'format': 'uncompressed', 'latitude': 50.0, 'path': ['MD9DIG*', 'WIDE2-1'],
               'raw': 'MD1AAA>APRS,MD9DIG*,WIDE2-1:!5000.00N/00700.00E-', 'port_id': '1'}
        msg = {'from': 'MD2BBB', 'format': 'message', 'path': [], 'raw': 'MD2BBB>APRS::MD1AAA   :hi{1',
               'port_id': '1'}
        stats.add_packet(pos)
        stats.add_packet(msg)
        stats.add_decision('igate', 'ig_is_ok')
        stats.add_decision('digi', 'digi_ok')
        prov = APRSTrafficProvider(lambda: stats, clock=lambda: NOW)
        kpis = {k.id: k.value for k in prov.kpis(NOW - 3600, NOW)}
        self.assertEqual((kpis['rx'], kpis['msg'], kpis['igate_rf_is'], kpis['digi']), (2.0, 1.0, 1.0, 1.0))
        if getattr(stats, 'hourly', None) is not None:
            self.assertEqual(kpis['stations'], 2.0)
            self.assertEqual(prov.table('digis', NOW - 3600, NOW).rows, [['MD9DIG', 1]])


if __name__ == '__main__':
    unittest.main()
