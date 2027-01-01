import cli  # noqa: F401  (import order: avoids circular imports)
"""
R83 GCV-29 (TESTWACHE-204, KOORDINATION>PLAN-AUTOMATION-49):
1) the remote GUI gets the same sensor list as the local one: gpio.remote_sensors is read only and also open to
   the network (releasing stays at the core's computer: net_admin.gpio_local_only_hits);
2) the settings pages GPIO and 1-Wire follow the core: snapshot gpio.live (levels, alarm pin errors, 1-Wire values
   of the sensor store), read again only on a new version; the pages redraw only when it changed.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from automation import sensors as se
from core.ui_port.queries import QUERIES, SNAPSHOTS
from gui.settings import live_model as lm
from poptGPIO import gpio_ui_port as gup

A, B = '28-00000000000a', '28-00000000000b'


class RegistryTest(unittest.TestCase):
    def test_remote_sensors_net_read_only(self):
        q = QUERIES['gpio.remote_sensors']
        self.assertEqual((q.role, q.local_only, q.kind), ('admin', False, 'job'))

    def test_live_snapshot(self):
        q = SNAPSHOTS['gpio.live']
        self.assertEqual((q.role, q.local_only, q.refresh_s), ('admin', False, gup.LIVE_S))
        self.assertLessEqual(gup.LIVE_S, 2.0)

    def test_switching_stays_local(self):
        """ counter-check: what acts on pins stays local only """
        for name in ('gpio.state', 'gpio.pin_val', 'gpio.check_pin', 'gpio.pin_live', 'gpio.init_pin',
                     'gpio.reinit'):
            from core.ui_port.commands import COMMANDS
            q = QUERIES.get(name) or COMMANDS.get(name)
            self.assertIn(q.local_only, (True, None), name)


class LiveSnapshotTest(unittest.TestCase):
    def test_levels_errors_w1(self):
        store = se.SensorStore()
        store.set('1wire-1', 21.5, se.TEMPERATURE, '1wire', 60)
        store.set('1wire-2', None, se.TEMPERATURE, '1wire', 60, se.ERROR, 'crc')
        store.set('cpuTemp', 50.0, se.TEMPERATURE, 'cpu', 60)
        gpio = SimpleNamespace(get_pin_level=lambda pin: {17: 1, 27: 0}.get(pin))
        core = SimpleNamespace(get_GPIO=lambda: gpio, get_automation=lambda: SimpleNamespace(
            gpio_errors=lambda: {27: 'write'}))
        cfg = {'17': {'pin': 17}, '27': {'pin': 27}}
        with patch('cfg.popt_config.POPT_CFG.get_gpio_cfg', return_value=cfg), \
                patch.object(gup, 'configured_pins', return_value=[17, 27]), \
                patch('automation.sensors.STORE', store):
            live = gup._live(core)
        self.assertEqual(live, {'levels': {17: True, 27: False}, 'errors': {27: 'write'},
                                'w1': {'1wire-1': [21.5, 'ok', ''], '1wire-2': [None, 'error', 'crc']}})

    def test_no_device(self):
        with patch('automation.sensors.STORE', se.SensorStore()):
            self.assertEqual(gup._live(SimpleNamespace()), {'levels': {}, 'errors': {}, 'w1': {}})


class MergeTest(unittest.TestCase):
    def test_gpio_merge(self):
        state = {'device': True, 'levels': {17: False}, 'errors': {}}
        self.assertIsNone(lm.gpio_merge(state, {'levels': {17: False}, 'errors': {}}))      # unchanged
        self.assertIsNone(lm.gpio_merge(state, None))                                       # no answer
        new = lm.gpio_merge(state, {'levels': {'17': True}, 'errors': {}})
        self.assertEqual(new, {'device': True, 'levels': {17: True}, 'errors': {}})
        self.assertEqual(state['levels'], {17: False})                                      # not changed in place

    def test_w1_merge(self):
        sensors = {'$1wire-1': {'device_path': A}, '$1wire-2': {'device_path': B}}
        readings, notes = {A: '21.0', B: '20.0'}, {}
        live = {'w1': {'1wire-1': [21.5, 'ok', ''], '1wire-2': [None, 'error', 'eio']}}
        self.assertEqual(lm.w1_merge(sensors, readings, notes, live), ({A: '21.5', B: None}, {B: 'eio'}))
        self.assertIsNone(lm.w1_merge(sensors, {A: '21.5', B: None}, {B: 'eio'}, live))
        live = {'w1': {'1wire-2': [None, 'missing', 'missing']}}
        self.assertEqual(lm.w1_merge(sensors, readings, {}, live), ({A: '21.0', B: None}, {B: 'missing'}))
        self.assertEqual(lm.w1_merge(sensors, {A: '1', B: None}, {B: 'crc'}, {'w1': {'1wire-2': [20.0, 'ok', '']}}),
                         ({A: '1', B: '20.0'}, {}))
        self.assertIsNone(lm.w1_merge(sensors, readings, notes, {'w1': {}}))


class PagesFollowTest(unittest.TestCase):
    """ both pages follow a new snapshot version within one tick (LIVE_MS), locally and remote the same way """

    @classmethod
    def setUpClass(cls):
        import tkinter as tk
        try:
            cls.root = tk.Tk()
        except tk.TclError as ex:
            raise unittest.SkipTest(f'no display: {ex}')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def test_onewire_page(self):
        from tkinter import ttk
        from gui.settings import gui1WireSettings as W
        nb = ttk.Notebook(self.root)
        self.addCleanup(nb.destroy)
        cfg = {'$1wire-1': {'device_path': A, 'device_value': None, 'StringVar': '$1wire-1'}}
        live = {'w1': {'1wire-1': [21.5, 'ok', '']}}
        root_win = SimpleNamespace(onewire_available=lambda: True)
        with patch.object(W.core_link, 'query_then', return_value=1), \
                patch('cfg.popt_config.POPT_CFG.get_1wire_sensor_cfg', return_value=cfg), \
                patch.object(W.OneWireSettings, 'winfo_ismapped', return_value=True), \
                patch.object(W.core_link, 'snapshot', side_effect=lambda w, n: live):
            page = W.OneWireSettings(nb, root_win)
            page._reading = False
            page._live_tick()
            self.assertEqual(page._tree.item(page._tree.get_children()[0], 'values')[2][:4], '21.5')
            live = {'w1': {'1wire-1': [None, 'error', 'crc']}}
            page._live_tick()
            row = page._tree.item(page._tree.get_children()[0], 'values')
            self.assertEqual((row[2], row[3]), ('', page._get('cfg_ow_err_crc')))


if __name__ == '__main__':
    unittest.main()
