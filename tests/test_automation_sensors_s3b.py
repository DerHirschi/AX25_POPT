import cli  # noqa: F401  (import order: avoids circular imports)
"""
DEV-Automation S3b: sensor history and statistics provider 'sensors'.

Gauges as min/max/sum+count per bucket (spec rule 3), minute/hour/day in local time,
coverage, entities, current table, KPIs, JSON file (atomic, broken file ignored), feeding by
the SensorManager, registration at the statistics hub.
"""
import json
import os
import tempfile
import unittest
from datetime import datetime

from automation import sensors as se
from automation.sensor_history import SensorHistory
from automation.stat_provider import METRICS, SensorStatProvider, entity_label, make
from cfg.string_tab_automation import STR_TABLE_AUTOMATION
from core.statistics.types import KINDS, PANEL_TYPES, UNITS, Query

T0 = datetime(2026, 12, 20, 10, 0, 0).timestamp()        # local time, a full hour


class HistoryTest(unittest.TestCase):
    def setUp(self):
        self.h = SensorHistory(clock=lambda: T0 + 7200)

    def test_minute_and_hour_buckets(self):
        for i, val in enumerate((10.0, 12.0, 11.0)):
            self.h.add('cpuTemp', se.TEMPERATURE, val, T0 + i * 20)          # same minute
        self.h.add('cpuTemp', se.TEMPERATURE, 20.0, T0 + 61)                 # next minute
        mins = self.h.buckets('cpuTemp', T0, T0 + 3600, 'minute')
        self.assertEqual(mins[T0][:4], [10.0, 12.0, 33.0, 3])
        self.assertEqual(mins[T0 + 60][:4], [20.0, 20.0, 20.0, 1])
        hour = self.h.buckets('cpuTemp', T0, T0 + 3600, 'hour')[T0]
        self.assertEqual(hour, [10.0, 20.0, 53.0, 4, 2])                     # 2 minutes with data

    def test_day_from_hours(self):
        self.h.add('x', se.LOAD, 1.0, T0)
        self.h.add('x', se.LOAD, 3.0, T0 + 3600)
        day = datetime(2026, 12, 20).timestamp()
        self.assertEqual(self.h.buckets('x', day, day + 86400, 'day')[day], [1.0, 3.0, 4.0, 2, 2])

    def test_ignores_non_numbers(self):
        for bad in (None, 'n/a', float('nan'), float('inf')):
            self.h.add('x', se.LOAD, bad, T0)
        self.assertEqual(self.h.names(), [])
        self.h.add('gpio23', se.LEVEL, True, T0)
        self.assertEqual(self.h.buckets('gpio23', T0, T0 + 60, 'minute')[T0][:4], [1.0, 1.0, 1.0, 1])

    def test_prune(self):
        h = SensorHistory(minute_keep=3600, hour_keep=86400, clock=lambda: T0 + 2 * 86400)
        h.add('x', se.LOAD, 1.0, T0)
        h.add('y', se.LOAD, 1.0, T0 + 2 * 86400 - 10)
        h.prune()
        self.assertEqual(h.names(), ['y'])
        self.assertIn('minute', h.oldest())

    def test_save_load_and_broken_file(self):
        self.h.add('sens.bme280.temp', se.TEMPERATURE, 8.0, T0)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, 'automation', 'sensor_history.json')
        self.assertTrue(self.h.save(path))
        self.assertFalse(os.path.exists(path + '.tmp'))
        h2 = SensorHistory(clock=lambda: T0 + 7200)
        self.assertTrue(h2.load(path))
        self.assertEqual(h2.names(), ['sens.bme280.temp'])
        self.assertEqual(h2.buckets('sens.bme280.temp', T0, T0 + 60, 'minute')[T0][:4], [8.0, 8.0, 8.0, 1])
        with open(path, 'w') as f:
            f.write('{broken')
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertFalse(SensorHistory().load(path))
        with open(path, 'w') as f:
            json.dump({'version': 99}, f)
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertFalse(SensorHistory().load(path))
        self.assertFalse(SensorHistory().load(os.path.join(tmp.name, 'missing.json')))


class _Src(se.SensorSource):
    id = 'iio'
    interval = 1.0

    def read(self):
        return [('sens.bme280.temp', 8.0, se.TEMPERATURE), ('uptimeSys', 99.0, se.DURATION),
                ('sens.bme280.hum', None, se.HUMIDITY)]


class ManagerFeedTest(unittest.TestCase):
    def test_feeds_history_without_duration_and_none(self):
        h = SensorHistory()
        mgr = se.SensorManager([_Src()], store=se.SensorStore(), history=h)
        mgr.poll(force=True)
        self.assertEqual(h.names(), ['sens.bme280.temp'])

    def test_load_at_start_save_at_stop(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, 'h.json')
        h = SensorHistory()
        mgr = se.SensorManager([_Src()], store=se.SensorStore(), history=h, history_path=path)
        mgr.poll(force=True)
        mgr.start()
        mgr.stop()
        self.assertTrue(os.path.isfile(path))
        h2 = SensorHistory()
        se.SensorManager([], store=se.SensorStore(), history=h2, history_path=path).start()
        self.assertEqual(h2.names(), ['sens.bme280.temp'])

    def test_save_in_autosave_interval(self):
        """ DEV-Statistik: not only at the end (crash/power loss), in the sensor thread """
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, 'h.json')
        now = [0.0]
        mgr = se.SensorManager([_Src()], store=se.SensorStore(), history=SensorHistory(), clock=lambda: now[0],
                               history_path=path, save_every=lambda: 600.0)
        mgr.poll(force=True)
        mgr._save_due()                                  # first call only sets the time
        now[0] = 599.0
        mgr._save_due()
        self.assertFalse(os.path.exists(path))
        now[0] = 600.0
        mgr._save_due()
        self.assertTrue(os.path.isfile(path))

    def test_autosave_seconds_minimum(self):
        from unittest.mock import patch
        with patch('cfg.popt_config.POPT_CFG.load_guiPARM_main', return_value={'param_autosave': 0.1}):
            self.assertEqual(se._autosave_seconds(), 60.0)
        with patch('cfg.popt_config.POPT_CFG.load_guiPARM_main', return_value={'param_autosave': 30}):
            self.assertEqual(se._autosave_seconds(), 1800.0)

    def test_own_log_throttle(self):
        """ hint DEV-Core: an own Throttle, not the global one of cfg/log_helpers """
        mgr = se.SensorManager([], store=se.SensorStore())
        self.assertIsNot(mgr._throttle, None)


class ProviderTest(unittest.TestCase):
    def setUp(self):
        self.now = T0 + 3 * 3600
        self.store = se.SensorStore(clock=lambda: self.now)
        self.h = SensorHistory(clock=lambda: self.now)
        self.p = SensorStatProvider(store=self.store, history=self.h, clock=lambda: self.now)

    def _fill(self):
        for m in range(0, 120):
            ts = T0 + m * 60
            self.h.add('cpuTemp', se.TEMPERATURE, 40.0 + (m % 2), ts)
            self.h.add('sens.bme280.temp', se.TEMPERATURE, 8.0, ts)
            self.h.add('sens.bme280.press', se.PRESSURE, 997.0, ts)
            self.h.add('diskFree', se.PERCENT, 60.0, ts)
            self.h.add('gpio23', se.LEVEL, m % 4 == 0, ts)

    def test_describe_valid(self):
        desc = self.p.describe()
        self.assertEqual(desc['id'], 'sensors')
        for m in self.p.metrics():
            self.assertIn(m.unit, UNITS + ('number',))      # 'number' new in feature/statistik a0084fb8
            self.assertIn(m.kind, KINDS)
            self.assertEqual(m.kind, 'gauge')
            self.assertIn(m.entity_type, ('sensor', 'host_sensor'))
            self.assertLessEqual(len(m.cli_label), 12)
            m.cli_label.encode('ascii')
        for v in self.p.views():
            for panel in v.panels:
                self.assertIn(panel.type, PANEL_TYPES)
        keys = [self.p.title_key] + [m.title_key for m in self.p.metrics()] + \
               [v.title_key for v in self.p.views()] + [t.title_key for t in self.p.tables()] + \
               [c.title_key for t in self.p.tables() for c in t.columns] + \
               [k.title_key for k in self.p.kpis(T0, self.now)] + ['stat_sensors_none']
        for key in keys:
            self.assertIn(key, STR_TABLE_AUTOMATION, key)

    def test_available(self):
        self.assertEqual(self.p.available(), (False, 'stat_sensors_none'))
        self.store.set('cpuTemp', 40.0, se.TEMPERATURE, 'cpu')
        self.assertEqual(self.p.available(), (True, ''))

    def test_series_minute_band_and_coverage(self):
        self._fill()
        res = self.p.series(Query(['temperature'], T0, T0 + 600, 'minute'))
        self.assertEqual(res.resolution, 'minute')
        self.assertEqual(len(res.buckets), 10)
        by = {s.entity_id: s for s in res.series}
        self.assertEqual(set(by), {'cpuTemp', 'sens.bme280.temp'})
        self.assertEqual(by['cpuTemp'].values[:2], [40.0, 41.0])
        self.assertEqual(res.coverage, [1.0] * 10)

    def test_series_hour_with_entity_filter_and_level_percent(self):
        self._fill()
        res = self.p.series(Query(['temperature', 'level'], T0, T0 + 4 * 3600, 'hour',
                                  entity_ids=['cpuTemp', 'gpio23']))
        by = {(s.metric_id, s.entity_id): s for s in res.series}
        self.assertEqual(set(by), {('temperature', 'cpuTemp'), ('level', 'gpio23')})
        cpu = by[('temperature', 'cpuTemp')]
        self.assertEqual(cpu.values[:3], [40.5, 40.5, None])
        self.assertEqual((cpu.vmin[0], cpu.vmax[0]), (40.0, 41.0))
        self.assertEqual(by[('level', 'gpio23')].values[0], 25.0)        # on 1 of 4 minutes
        self.assertEqual(res.coverage[:3], [1.0, 1.0, 0.0])

    def test_coverage_keys_only_with_data(self):
        self.assertEqual(self.p.coverage(), {})
        self._fill()
        self.assertEqual(set(self.p.coverage()), {'minute', 'hour', 'day'})
        self.assertEqual(self.p.coverage()['minute'], T0)

    def test_selection_of_other_type_does_not_empty_view(self):
        self._fill()
        res = self.p.series(Query(['percent', 'level'], T0, T0 + 3600, 'hour', entity_ids=['cpuTemp']))
        self.assertEqual({s.entity_id for s in res.series}, {'diskFree', 'gpio23'})
        res = self.p.series(Query(['temperature'], T0, T0 + 3600, 'hour', entity_ids=['cpuTemp', 'diskFree']))
        self.assertEqual([s.entity_id for s in res.series], ['cpuTemp'])

    def test_series_day_and_unknown_metric(self):
        self._fill()
        day = datetime(2026, 12, 20).timestamp()
        res = self.p.series(Query(['pressure', 'nothing'], day, day + 86400, 'day'))
        self.assertEqual(len(res.series), 1)
        self.assertEqual(res.series[0].values, [997.0])
        self.assertAlmostEqual(res.coverage[0], 120 / 1440, places=4)

    def test_entities_by_type_with_data_in_period(self):
        self._fill()
        self.h.add('1wire-3', se.TEMPERATURE, 5.0, T0 - 5 * 86400)        # no data in the period
        self.store.set('memFree', 50.0, se.PERCENT, 'system')
        self.store.set('uptimeSys', 9.0, se.DURATION, 'system')            # no curve
        env = self.p.entities('sensor', T0, self.now)
        self.assertEqual([e.id for e in env], ['cpuTemp', 'sens.bme280.temp', 'sens.bme280.press'])
        host = [e.id for e in self.p.entities('host_sensor', T0, self.now)]
        self.assertEqual(host, ['diskFree', 'gpio23'])                     # memFree: no history in period
        self.assertIn('memFree', [e.id for e in self.p.entities('host_sensor')])   # without period: known
        self.assertIn('1wire-3', [e.id for e in self.p.entities('sensor')])
        self.assertEqual(self.p.entities('port'), [])

    def test_entity_labels(self):
        tr = {'stat_k_sensors_cpu_temp': 'CPU-Temperatur', 'stat_m_sensors_temperature': 'Temperatur',
              'stat_e_sensors_mem_free': 'Speicher frei'}.get
        self.assertEqual(entity_label('cpuTemp', se.TEMPERATURE, tr), 'CPU-Temperatur')
        self.assertEqual(entity_label('sens.bme280.temp', se.TEMPERATURE, tr), 'BME280 Temperatur')
        self.assertEqual(entity_label('memFree', se.PERCENT, tr), 'Speicher frei')
        self.assertEqual(entity_label('1wire-3', se.TEMPERATURE, tr), '1-Wire 3')
        self.assertEqual(entity_label('gpio23', se.LEVEL, tr), 'GPIO 23')
        self.assertEqual(entity_label('odd', None, tr), 'odd')

    def test_current_table_and_snapshot(self):
        self.store.set('cpuTemp', 40.0, se.TEMPERATURE, 'cpu', max_age=30)
        self.store.set('sens.bme280.hum', None, se.HUMIDITY, 'iio', max_age=90)
        self.now += 40                                                     # cpuTemp now too old
        rows = {r[0]: r for r in self.p.table('current', T0, self.now).rows}
        self.assertEqual(rows['cpuTemp'], ['cpuTemp', None, 'temperature', 40.0, 'stale'])
        self.assertEqual(rows['sens.bme280.hum'][4], 'n/a')
        self.assertIsNone(self.p.table('current', T0, self.now - 3600))   # past period: no 'now'
        self.assertIsNone(self.p.table('other'))
        snap = self.p.snapshot()
        self.assertEqual(snap.state['sensors']['cpuTemp'], None)
        json.dumps(snap.to_dict())

    def test_kpis(self):
        self._fill()
        kpis = {k.id: k for k in self.p.kpis(T0, T0 + 7200)}
        self.assertEqual(list(kpis), ['cpu_temp', 'env_temp', 'disk_free'])
        self.assertEqual(kpis['cpu_temp'].value, 40.5)
        self.assertEqual(kpis['env_temp'].value, 8.0)
        self.assertEqual(kpis['disk_free'].value, 60.0)
        self.assertEqual(kpis['cpu_temp'].trend, [40.5, 40.5])
        self.assertTrue(all(not k.public for k in kpis.values()))
        empty = SensorStatProvider(store=se.SensorStore(), history=SensorHistory()).kpis(T0, T0 + 60)
        self.assertEqual([k.value for k in empty], [None, None, None])

    def test_metric_table_matches_kinds(self):
        self.assertEqual({m[0] for m in METRICS.values()} - set(se.HISTORY_KINDS), set())
        self.assertEqual(METRICS['load'][1], 'number')                    # DEV-Statistik: no int display
        self.assertEqual(METRICS['level'][1:4:2], ('percent', 100.0))


class HubTest(unittest.TestCase):
    def test_registered_and_loadable(self):
        from core.statistics.hub import DEFAULT_PROVIDERS, StatisticsHub
        self.assertIn('automation.stat_provider:make', DEFAULT_PROVIDERS)
        hub = StatisticsHub(None)
        ids = [p['id'] for p in hub.providers()]
        self.assertIn('sensors', ids)
        self.assertIsInstance(make(None), SensorStatProvider)


if __name__ == '__main__':
    unittest.main()
