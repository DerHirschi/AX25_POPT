"""Statistics window with the REAL sensors provider (automation/stat_provider.py) under xvfb: one window
test per provider (DEV-Statistik, pattern test_statistics_mcast_window.py). Fake data: two hours of minute
values for CPU, a BME280, a 1-Wire sensor, free disk and one GPIO input; no hardware, no file."""
import time
import tkinter as tk
import unittest
from types import SimpleNamespace

from automation import sensors as se
from automation.sensor_history import SensorHistory
from automation.stat_provider import SensorStatProvider
from core.statistics.hub import StatisticsHub
from stats_facade_fake import stats_facade



def _fill(history, store, base):
    for m in range(120):
        ts = base + m * 60
        history.add('cpuTemp', se.TEMPERATURE, 40.0 + (m % 3), ts)
        history.add('sens.bme280.temp', se.TEMPERATURE, 8.0, ts)
        history.add('sens.bme280.press', se.PRESSURE, 997.0, ts)
        history.add('sens.bme280.hum', se.HUMIDITY, 71.0, ts)
        history.add('1wire-1', se.TEMPERATURE, 20.0, ts)
        history.add('diskFree', se.PERCENT, 57.4, ts)
        history.add('load', se.LOAD, 0.25, ts)
        history.add('gpio23', se.LEVEL, m % 2 == 0, ts)
    store.set('cpuTemp', 41.0, se.TEMPERATURE, 'cpu', max_age=30)
    store.set('sens.bme280.temp', 8.0, se.TEMPERATURE, 'iio', max_age=90)
    store.set('load', 0.25, se.LOAD, 'system', max_age=30)


class TestSensorsProviderInWindow(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        # per test, not at import: in the full suite the import is minutes earlier, and the table
        # 'current' rightly has no data for a period that ended more than 2 minutes ago
        self.now = time.time()
        self.base = self.now - 2 * 3600
        self.history = SensorHistory()
        self.store = se.SensorStore()
        _fill(self.history, self.store, self.base)
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(SensorStatProvider(store=self.store, history=self.history))
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        self.root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(),
                                        get_PH_mainGUI=lambda: core,
                                        get_ui_client=lambda: stats_facade(core))
        from gui.plots.statistic.window import StatWindow
        self.win = StatWindow(self.root_win)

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

    def open(self, view_id, entities=True):
        self.assertTrue(self.win.model.select('sensors', view_id))
        self.win.model.set_range(self.base, time.time())
        if entities:
            self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._entity_list), view_id)
        self.assertTrue(self.pump(lambda: self.win._pending == 0), view_id)
        return self.win._widgets

    @staticmethod
    def rows(panel):
        tree = panel.tree.tree
        return [tuple(str(v) for v in tree.item(iid, 'values')) for iid in tree.get_children()]

    def test_environment_selection_bar_only_environment_sensors(self):
        from gui.plots.statistic.panels import KpiTiles
        widgets = self.open('environment')
        ids = [e.id for e in self.win._entity_list]
        self.assertEqual(ids, ['1wire-1', 'cpuTemp', 'sens.bme280.temp', 'sens.bme280.press', 'sens.bme280.hum'])
        self.assertNotIn('diskFree', ids)                       # host sensors have their own view
        labels = {e.id: e.label for e in self.win._entity_list}
        self.assertEqual(labels['1wire-1'], '1-Wire 1')
        self.assertTrue(labels['sens.bme280.temp'].startswith('BME280 '))
        self.assertIsInstance(widgets[0], KpiTiles)
        self.assertEqual(len(widgets), 4)
        self.assertNotIn('stat_win_no_data', self.win._note)

    def test_system_view_after_selection_in_environment(self):
        """ the window keeps one selection per provider: the system view must not get empty """
        self.open('environment')
        self.win.model.set_entities(['cpuTemp'])
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        self.open('system')
        ids = [e.id for e in self.win._entity_list]
        self.assertEqual(ids, ['diskFree', 'load', 'gpio23'])
        res = self.hub.series('sensors', self.win.model._panel_request(
            0, self.win.model.panels()[0], self.base, time.time(), ['cpuTemp'], False).args['query'])
        self.assertEqual({s.entity_id for s in res.series}, {'diskFree'})

    def test_current_table(self):
        widgets = self.open('current', entities=False)
        rows = self.rows(widgets[0])
        names = [r[0] for r in rows]
        self.assertEqual(names, sorted(names))                  # default sort: sensor
        by = {r[0]: r for r in rows}
        self.assertEqual(by['load'][2], 'number')
        self.assertEqual(by['cpuTemp'][4], 'ok')

    def test_no_sensors_shows_hint_not_an_error(self):
        from gui.plots.statistic.window import StatWindow
        self.win.destroy_win()
        self.hub.stop(timeout=2.0)
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(SensorStatProvider(store=se.SensorStore(), history=SensorHistory()))
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        self.root_win.get_PH_mainGUI = lambda: core
        self.win = StatWindow(self.root_win)
        nav = self.win._nav
        self.assertIn('off', nav.item('sensors', 'tags'))
        nav.selection_set('sensors')
        self.root.update()
        self.assertIn(self.win._getTabStr('stat_sensors_none'), self.win._status.cget('text'))


if __name__ == '__main__':
    unittest.main()
