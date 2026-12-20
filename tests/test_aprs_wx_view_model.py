import cli  # noqa: F401  (import order: avoids circular imports)
"""APRS weather window model (PRIO 23 G2), Tk-free: settings, list rows with units and filters,
plot lines with gaps, dew point, resolution."""
import math
import unittest
from datetime import datetime

from core.statistics.types import Series, SeriesSet, Table
from gui.aprs.wx_view_model import GRAPH_IDS, WXViewModel, dew_point, getNew_wx_gui_cfg, normalize_wx_gui_cfg, \
    resolution_for

METRIC = {'unit_system': 'metric', 'wind_unit': ''}
IMPERIAL = {'unit_system': 'imperial', 'wind_unit': ''}
T0 = datetime(2026, 6, 1, 12, 0, 0).timestamp()


def station(call, port='1', temp=5.0, wind=18.0, dist=4.2):
    # STATION_COLUMNS: call, last, port, locator, distance, temp, humidity, pressure, wind, gust, wind_dir,
    #                  rain_1h, rain_24h, rain_day, lum, comment
    return [call, T0, port, 'JO31AA', dist, temp, 80.0, 1013.2, wind, None, 225.0, 0.5, None, None, None, 'Garten']


class TestCfg(unittest.TestCase):
    def test_defaults_and_normalize(self):
        cfg = getNew_wx_gui_cfg()
        self.assertEqual(cfg['graphs'], ['temp', 'pressure', 'wind', 'rain', 'humidity'])   # F6
        self.assertEqual(normalize_wx_gui_cfg(None), cfg)
        bad = normalize_wx_gui_cfg({'list_period': 'x', 'graphs': ['lum', 'nope'], 'sash': 7, 'source': 'is'})
        self.assertEqual(bad['list_period'], '24h')
        self.assertEqual(bad['graphs'], ['lum'])
        self.assertEqual(bad['sash'], 0.9)
        self.assertEqual(bad['source'], 'is')
        model = WXViewModel({'graphs': ['temp']})
        model.set_graph('lum', True)
        model.set_graph('nope', True)
        self.assertEqual(model.to_cfg()['graphs'], ['temp', 'lum'])
        self.assertEqual(model.visible_panels(), ['temp', 'lum'])
        self.assertEqual(set(GRAPH_IDS), {'temp', 'dewpoint', 'pressure', 'wind', 'rain', 'humidity', 'lum'})


class TestList(unittest.TestCase):
    def setUp(self):
        self.table = Table('wx_stations', [station('MD3WXA'), station('MD1WXB', port='I-NET', dist=-1)])

    def test_rows_metric(self):
        rows = WXViewModel(unit_cfg=METRIC).list_rows(self.table)
        self.assertEqual([r[0] for r in rows], ['MD3WXA', 'MD1WXB'])
        values = rows[0][1]
        self.assertEqual(values[1], 'MD3WXA')
        self.assertEqual(values[3], '4.2')            # km
        self.assertEqual(values[4], '5.0')            # °C
        self.assertEqual(values[7], '18.0')           # km/h
        self.assertEqual(values[8], '—')              # gust missing
        self.assertEqual(values[9], '225 SW')
        self.assertEqual(rows[1][1][3], '—')          # no distance (-1)

    def test_rows_imperial_and_headers(self):
        model = WXViewModel(unit_cfg=IMPERIAL)
        values = model.list_rows(self.table)[0][1]
        self.assertEqual(values[4], '41.0')           # °F
        self.assertEqual(values[7], '11.2')           # mph
        self.assertEqual(model.header('temperature'), '°F')
        self.assertEqual(model.header('wind'), 'mph')
        self.assertEqual(WXViewModel(unit_cfg={'unit_system': 'metric', 'wind_unit': 'm/s'}).header('wind'), 'm/s')

    def test_filters(self):
        model = WXViewModel(unit_cfg=METRIC)
        model.source = 'rf'
        self.assertEqual([r[0] for r in model.list_rows(self.table)], ['MD3WXA'])
        model.source = 'is'
        self.assertEqual([r[0] for r in model.list_rows(self.table)], ['MD1WXB'])
        model.source, model.search = 'all', '3wx'
        self.assertEqual([r[0] for r in model.list_rows(self.table)], ['MD3WXA'])
        self.assertEqual(model.list_rows(None), [])

    def test_station_info(self):
        model = WXViewModel(unit_cfg=METRIC)
        info = model.station_info(model.station_row(self.table, 'MD3WXA'), T0 + 300)
        self.assertEqual((info['call'], info['locator'], info['comment'], info['age_min']),
                         ('MD3WXA', 'JO31AA', 'Garten', 5))
        self.assertIsNone(model.station_row(self.table, 'MD9XXX'))
        self.assertEqual(model.station_info(None, T0), {})


class TestPlot(unittest.TestCase):
    def series(self, temps, hums=None):
        buckets = [T0 + 60 * i for i in range(len(temps))]
        ser = [Series('wx_temp', temps)]
        if hums:
            ser.append(Series('wx_humidity', hums))
        return SeriesSet('minute', buckets, ser)

    def test_connects_packets_but_breaks_long_pauses(self):
        # packets every 5 minutes; one pause of 30 minutes
        temps = [None] * 60
        for i in (0, 5, 10, 15, 45, 50):
            temps[i] = float(i)
        times, ys = WXViewModel(unit_cfg=METRIC).plot_lines(self.series(temps))['wx_temp']
        self.assertEqual(sum(math.isnan(y) for y in ys), 1)                # only the long pause
        self.assertEqual([y for y in ys if not math.isnan(y)], [0.0, 5.0, 10.0, 15.0, 45.0, 50.0])
        self.assertEqual(times, sorted(times))

    def test_packet_without_value_is_gap(self):
        temps = [1.0, None, None, None, None, None, None, None, None, None, 3.0]
        hums = [80.0, None, None, None, None, 85.0, None, None, None, None, 90.0]
        lines = WXViewModel(unit_cfg=METRIC).plot_lines(self.series(temps, hums))
        ys = lines['wx_temp'][1]
        self.assertEqual(len(ys), 3)
        self.assertTrue(math.isnan(ys[1]))                                 # packet at 5 has no temperature
        self.assertIn('dewpoint', lines)

    def test_units_and_empty(self):
        lines = WXViewModel(unit_cfg=IMPERIAL).plot_lines(self.series([0.0, 10.0]))
        self.assertEqual(lines['wx_temp'][1], [32.0, 50.0])
        self.assertEqual(WXViewModel().plot_lines(None), {})
        self.assertEqual(WXViewModel().plot_lines(self.series([None, None])), {})
        self.assertEqual(WXViewModel.stats(([0, 1, 2], [1.0, math.nan, 3.0])), (1.0, 3.0, 2.0))
        self.assertIsNone(WXViewModel.stats(([0], [math.nan])))

    def test_dew_point_and_resolution(self):
        self.assertAlmostEqual(dew_point(20.0, 50.0), 9.3, places=1)
        self.assertIsNone(dew_point(20.0, 0))
        self.assertIsNone(dew_point(None, 50.0))
        self.assertEqual(resolution_for(0, 86400), 'minute')
        self.assertEqual(resolution_for(0, 7 * 86400), 'minute')
        self.assertEqual(resolution_for(0, 7 * 86400 + 120), 'minute')      # window: +1 min, rounded
        self.assertEqual(resolution_for(0, 8 * 86400), 'hour')
        self.assertEqual(resolution_for(0, 30 * 86400), 'hour')
        self.assertEqual(resolution_for(0, 365 * 86400), 'day')

    def test_series_query(self):
        model = WXViewModel(unit_cfg=METRIC)
        self.assertIsNone(model.series_query(T0))
        model.station = 'MD3WXA'
        query = model.series_query(T0 + 17)
        self.assertEqual(query.entity_ids, ['MD3WXA'])
        self.assertEqual(query.resolution, 'minute')
        self.assertEqual(query.start % 60, 0)
        self.assertEqual(model.series_query(T0 + 30).to_dict(), query.to_dict())   # same minute: cache hit
        model.plot_period = '7d'
        self.assertEqual(model.series_query(T0).resolution, 'minute')
        model.plot_period = '1y'
        self.assertEqual(model.series_query(T0).resolution, 'day')


if __name__ == '__main__':
    unittest.main()
