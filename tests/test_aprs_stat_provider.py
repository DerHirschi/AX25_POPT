import cli  # noqa: F401  (import order: avoids circular imports)
"""
Statistics provider 'aprs' (PRIO 23 G1): APRS weather stations from the APRSwx table.
FakeDB only, no SQL server; times local like the statistics hub.
"""
import threading
import unittest
from collections import deque
from datetime import datetime, timedelta
from unittest import mock

from ax25aprs.aprs_stat_provider import APRSStatProvider, WX_METRICS, aggregate, make
from ax25aprs.aprs_station import AIS_EVENT_KINDS, AIS_EVENTS_MAX, APRSmain
from cfg.string_tab import STR_TABLE
from core.statistics.hub import DEFAULT_PROVIDERS, StatisticsHub
from core.statistics.types import Query

T0 = datetime(2026, 6, 1, 12, 0, 0)
START = T0.timestamp()
END = (T0 + timedelta(hours=3)).timestamp()


def wx_row(call, minutes, temp='', press='', hum='', wind='', gust='', wdir='', rain1h='', lum=''):
    """ row of the plot/series query: 0 press, 1 hum, 2 rain1h, 3 rain24h, 4 rainday, 5 temp,
    6 wdir, 7 gust, 8 wind, 9 lum, 10 call, 11 comment, 12 loc, 13 lat, 14 lon, 15 rx_time """
    t = (T0 + timedelta(minutes=minutes)).strftime('%Y-%m-%d %H:%M:%S')
    return (press, hum, rain1h, '', '', temp, wdir, gust, wind, lum, call, 'c', 'JO31AA', '51.5', '7.5', t,
            '4.2', '1')


def tree_row(call, minutes, temp='5.0', wind='2.0'):
    """ row of the station list query (wxTree layout) """
    t = (T0 + timedelta(minutes=minutes)).strftime('%Y-%m-%d %H:%M:%S')
    return (t, call, '1', 'JO31AA', '4.2', '1013.0', '80', '', '', '0.5', temp, '270', '', wind, '', 'Garten')


class FakeDB:
    """ only the old queries (fallback path) """

    def __init__(self, rows=(), tree=()):
        self.rows, self.tree, self.calls = list(rows), list(tree), []

    def aprsWX_get_data_f_call(self, call):
        self.calls.append(('call', call))
        return [r for r in self.rows if r[10] == call]

    def aprsWX_get_data_f_wxTree(self, last_rx_days=0):
        self.calls.append(('tree', last_rx_days))
        return list(self.tree)


class FakeDBNew(FakeDB):
    """ with the new time-bounded queries (DEV-DB) """

    def aprsWX_get_series(self, call, since, until=None):
        self.calls.append(('series', call, since, until))
        return [r for r in self.rows if r[10] == call]

    def aprsWX_get_stations(self, since):
        self.calls.append(('stations', since))
        return list(self.tree)


def provider(db):
    return APRSStatProvider(get_db=lambda: db, clock=lambda: END)


class TestAggregate(unittest.TestCase):

    def test_gap_is_none_and_gauge_has_band(self):
        rows = [wx_row('MD3WXA', 5, temp='4.0'), wx_row('MD3WXA', 25, temp='6.0'),
                wx_row('MD3WXA', 125, temp='8.0')]
        buckets, data = aggregate(rows, ['wx_temp'], START, END, 'hour')
        self.assertEqual(len(buckets), 3)
        values, vmin, vmax = data['wx_temp']
        self.assertEqual(values, [5.0, None, 8.0])          # hour 2 has no packet: gap, not 0
        self.assertEqual(vmin, [4.0, None, 8.0])
        self.assertEqual(vmax, [6.0, None, 8.0])

    def test_missing_value_in_packet_is_gap(self):
        rows = [wx_row('MD3WXA', 5, temp='4.0', rain1h=''), wx_row('MD3WXA', 65, temp='5.0', rain1h='1.2')]
        _, data = aggregate(rows, ['wx_rain_1h'], START, END, 'hour')
        self.assertEqual(data['wx_rain_1h'][0], [None, 1.2, None])

    def test_peak_and_wind_in_kmh(self):
        rows = [wx_row('MD3WXA', 5, wind='1.0', gust='2.0'), wx_row('MD3WXA', 10, wind='3.0', gust='5.0')]
        _, data = aggregate(rows, ['wx_wind', 'wx_gust'], START, END, 'hour')
        self.assertAlmostEqual(data['wx_wind'][0][0], 2.0 * 3.6)
        self.assertAlmostEqual(data['wx_gust'][0][0], 5.0 * 3.6)
        self.assertIsNone(data['wx_gust'][1])               # peak: no band

    def test_wind_direction_circular_mean(self):
        rows = [wx_row('MD3WXA', 5, wdir='350'), wx_row('MD3WXA', 10, wdir='10')]
        _, data = aggregate(rows, ['wx_wind_dir'], START, END, 'hour')
        self.assertIn(data['wx_wind_dir'][0][0], (0.0, 360.0))   # not 180

    def test_outside_period_and_bad_rows_ignored(self):
        rows = [wx_row('MD3WXA', -5, temp='99'), wx_row('MD3WXA', 200, temp='99'),
                ('short',), None, wx_row('MD3WXA', 5, temp='x')]
        _, data = aggregate(rows, ['wx_temp'], START, END, 'hour')
        self.assertEqual(data['wx_temp'][0], [None, None, None])


class TestProvider(unittest.TestCase):

    def setUp(self):
        self.rows = [wx_row('MD3WXA', 65, temp='6.0'), wx_row('MD3WXA', 5, temp='4.0'),
                     wx_row('MD1WXB', 5, temp='9.0')]
        self.tree = [tree_row('MD1WXB', 10), tree_row('MD3WXA', 70, wind='1.0'), tree_row('MD9OLD', -600)]

    def test_series_per_station_fallback_db(self):
        db = FakeDB(self.rows, self.tree)
        res = provider(db).series(Query(['wx_temp', 'nope'], START, END, 'hour', ['MD3WXA']))
        self.assertEqual(res.resolution, 'hour')
        self.assertEqual(len(res.series), 1)
        self.assertEqual(res.series[0].entity_id, 'MD3WXA')
        self.assertEqual(res.series[0].values, [4.0, 6.0, None])

    def test_series_without_selection_means_all_stations(self):
        res = provider(FakeDB(self.rows, self.tree)).series(Query(['wx_temp'], START, END, 'hour', None))
        self.assertEqual([s.entity_id for s in res.series], ['MD3WXA', 'MD1WXB'])
        self.assertEqual(res.series[1].values, [9.0, None, None])

    def test_series_uses_new_query_with_time_bounds(self):
        db = FakeDBNew(self.rows, self.tree)
        provider(db).series(Query(['wx_temp'], START, END, 'hour', ['MD3WXA']))
        self.assertEqual(db.calls[0][:2], ('series', 'MD3WXA'))
        self.assertEqual(db.calls[0][2], '2026-06-01 12:00:00')

    def test_table_and_entities(self):
        prov = provider(FakeDB(self.rows, self.tree))
        table = prov.table('wx_stations', START, END)
        self.assertEqual([r[0] for r in table.rows], ['MD3WXA', 'MD1WXB'])     # newest first, old one out
        row = table.rows[0]
        self.assertAlmostEqual(row[8], 3.6)                  # wind km/h
        self.assertIsNone(row[9])                            # gust missing: None
        self.assertIsInstance(row[1], float)                 # epoch seconds
        self.assertEqual(row[-1], 'Garten')
        self.assertEqual([e.id for e in prov.entities('station', START, END)], ['MD3WXA', 'MD1WXB'])
        self.assertEqual(prov.entities('port', START, END), [])
        self.assertEqual(len(prov.table('wx_stations', START, END, entity_ids=['MD1WXB']).rows), 1)
        self.assertEqual(len(prov.table('wx_stations', START, END, limit=1).rows), 1)
        # user 20.12.: no weather in the statistics window - no view, no weather KPI
        self.assertEqual(prov.views(), [])
        self.assertEqual(prov.kpis(START, END), [])

    def test_without_db(self):
        prov = provider(None)
        self.assertEqual(prov.available(), (False, 'stat_aprs_no_db'))
        self.assertEqual(prov.table('wx_stations', START, END).rows, [])
        self.assertEqual(make(None), None)

    def test_texts_exist(self):
        prov = provider(FakeDB())
        keys = [prov.title_key, 'stat_aprs_no_db'] + [m.title_key for m in prov.metrics()]
        for t in prov.tables():
            keys += [t.title_key] + [c.title_key for c in t.columns]
        keys.append('stat_k_aprs_rx_10m')
        for key in keys:
            self.assertIn(key, STR_TABLE, key)
            self.assertEqual(len(STR_TABLE[key]), 11, key)
        self.assertEqual(set(m.id for m in prov.metrics()), set(WX_METRICS))
        for m in prov.metrics():
            self.assertLessEqual(len(m.cli_label), 12)

    def test_registered_and_through_hub(self):
        self.assertIn('ax25aprs.aprs_stat_provider:make', DEFAULT_PROVIDERS)
        hub = StatisticsHub(None, factories=())
        hub.register(provider(FakeDB(self.rows, self.tree)))
        res = hub.series('aprs', Query(['wx_temp'], START, END, 'auto', ['MD3WXA']))
        self.assertEqual(res.resolution, 'hour')             # auto: hours for 3 h (no minute data)
        self.assertEqual(res.series[0].values, [4.0, 6.0, None])



class TestAisEvents(unittest.TestCase):
    """ PRIO 71 A4: APRS-IS connection history in the statistics timeline """
    def test_events_filter_and_severity(self):
        from ax25aprs.aprs_stat_provider import AIS_EVENT_SEVERITY
        history = [(100.0, 'ais_up'), (200.0, 'ais_lost'), (300.0, 'ais_watchdog'), (400.0, 'unknown'),
                   (500.0, 'ais_login_fail')]
        prov = APRSStatProvider(get_db=lambda: None, get_ais_events=lambda: history)
        evs = prov.events(150, 600)
        self.assertEqual([(e.ts, e.kind, e.severity) for e in evs],
                         [(200.0, 'ais_lost', 'warn'), (300.0, 'ais_watchdog', 'warn'),
                          (500.0, 'ais_login_fail', 'warn')])
        self.assertEqual([e.kind for e in prov.events(0, 600, kinds=['ais_up'])], ['ais_up'])
        self.assertTrue(all(e.args == {} and e.entity_id is None for e in evs))   # no host, no call
        self.assertEqual(set(AIS_EVENT_SEVERITY), set(AIS_EVENT_KINDS))

    def test_no_source(self):
        self.assertEqual(APRSStatProvider(get_db=lambda: None).events(0, 1e12), [])
        self.assertEqual(APRSStatProvider(get_db=lambda: None, get_ais_events=lambda: None).events(0, 1e12), [])

    def test_texts_exist(self):
        for kind in AIS_EVENT_KINDS:
            self.assertIn(f'stat_e_aprs_{kind}', STR_TABLE)

    def test_history_bounded_copy(self):
        main = APRSmain.__new__(APRSmain)
        main._ais_events = deque(maxlen=AIS_EVENTS_MAX)
        main._ais_events_lock = threading.Lock()
        for _ in range(AIS_EVENTS_MAX + 5):
            main._ais_event('ais_up')
        hist = main.ais_events()
        self.assertEqual(len(hist), AIS_EVENTS_MAX)
        hist.clear()
        self.assertEqual(len(main.ais_events()), AIS_EVENTS_MAX)

    def test_make_wires_history(self):
        ais = mock.Mock(spec=['mon_stats', 'ais_events'])
        ais.ais_events.return_value = [(10.0, 'ais_up')]
        core = mock.Mock(spec=['get_database', 'get_aprs_ais'])
        core.get_aprs_ais.return_value = ais
        self.assertEqual([e.kind for e in make(core).events(0, 100)], ['ais_up'])


if __name__ == '__main__':
    unittest.main()
