import cli  # noqa: F401  (import order: avoids circular imports)
"""
DEV-Automation S3: sensor store and sources (automation/sensors.py).

Fake sysfs/IIO/proc trees; the BME280 values are the real formats of the Pi with Bookworm
(decimal strings, pressure in kPa). Units metric/imperial, $Var replacement (longest first,
'$uptimeSys' vs '$uptime', '$1wire-1' vs '$1wire-10'), reading in an own thread.
"""
import os
import tempfile
import threading
import time
import unittest
from collections import namedtuple
from unittest.mock import MagicMock, patch

from automation import sensors as se


def _write(base, rel, text):
    path = os.path.join(base, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        f.write(text)


class TreeCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = self._tmp.name


class StoreTest(unittest.TestCase):
    def test_set_get_age(self):
        now = [100.0]
        st = se.SensorStore(clock=lambda: now[0])
        st.set('cpuTemp', 47.2, se.TEMPERATURE, 'cpu', max_age=30)
        self.assertEqual(st.value('cpuTemp'), 47.2)
        now[0] = 131.0
        self.assertIsNone(st.value('cpuTemp'))                     # too old -> n/a
        self.assertIsNone(st.value('nothing'))

    def test_error_and_drop(self):
        st = se.SensorStore()
        st.set('a', 1, se.LEVEL, 'gpio')
        st.set('b', 2, se.LEVEL, 'gpio')
        st.set('c', 3, se.LOAD, 'system')
        st.mark_error('gpio')
        self.assertEqual(st.get('a').status, se.ERROR)
        self.assertEqual(st.get('c').status, se.OK)
        st.drop_source('gpio', keep={'a'})
        self.assertEqual(st.names(), ['a', 'c'])
        self.assertEqual(set(st.snapshot()['c']), set(se.Reading.__slots__))


class DisplayTest(unittest.TestCase):
    def test_metric(self):
        self.assertEqual(se.display_value(21.54, se.TEMPERATURE, 'metric'), '21.5')
        self.assertEqual(se.display_value(1013.25, se.PRESSURE, 'metric'), '1013.2')
        self.assertEqual(se.display_value(45.6, se.HUMIDITY, 'metric'), '46')
        self.assertEqual(se.display_value(0.4567, se.LOAD, 'metric'), '0.46')
        self.assertEqual(se.display_value(90061, se.DURATION, 'metric'), '1d,1h')
        self.assertEqual(se.display_value(3700, se.DURATION, 'metric'), '1h,1m')
        self.assertEqual(se.display_value(1, se.LEVEL), '1')
        self.assertEqual(se.display_value(None, se.TEMPERATURE), 'n/a')
        self.assertEqual(se.display_unit(se.TEMPERATURE, 'metric'), '°C')

    def test_imperial(self):
        self.assertEqual(se.display_value(20.0, se.TEMPERATURE, 'imperial'), '68.0')
        self.assertEqual(se.display_value(1013.25, se.PRESSURE, 'imperial'), '29.92')
        self.assertEqual(se.display_unit(se.PRESSURE, 'imperial'), 'inHg')


class ReplaceTest(unittest.TestCase):
    def setUp(self):
        self.st = se.SensorStore()

    def test_longest_first(self):
        self.st.set('1wire-1', 10.0, se.TEMPERATURE, '1wire')
        self.st.set('1wire-10', 20.0, se.TEMPERATURE, '1wire')
        self.assertEqual(se.replace_sensor_vars('A $1wire-10 B $1wire-1', self.st, 'metric'), 'A 20.0 B 10.0')

    def test_iio_names_and_ascii(self):
        self.st.set('sens.bme280.temp', 8.01, se.TEMPERATURE, 'iio')
        self.st.set('sens.bme280.press', 1003.27, se.PRESSURE, 'iio')
        out = se.replace_sensor_vars('WX $sens.bme280.temp C $sens.bme280.press hPa', self.st, 'metric')
        self.assertEqual(out, 'WX 8.0 C 1003.3 hPa')
        out.encode('ascii')                                         # beacon stays plain ASCII

    def test_unknown_sensor_vars_na(self):
        out = se.replace_sensor_vars('WX $sens.bme280.temp C $cpuTemp $gpio23. $uptime $sens.x $loadX', self.st)
        self.assertEqual(out, 'WX n/a C n/a n/a. $uptime $sens.x $loadX')

    def test_missing_value(self):
        self.st.set('cpuTemp', None, se.TEMPERATURE, 'cpu')
        self.assertEqual(se.replace_sensor_vars('T=$cpuTemp', self.st), 'T=n/a')
        self.assertEqual(se.replace_sensor_vars('no vars', self.st), 'no vars')

    def test_string_vars_uptime_sys(self):
        """ cli/StringVARS: '$uptimeSys' is its own variable, not '$uptime' + 'Sys' """
        from cli import StringVARS as sv
        store = se.SensorStore()
        store.set('uptimeSys', 3700, se.DURATION, 'system')
        with patch.object(sv, 'sensor_lookup', lambda: se.sensor_lookup(store, 'metric')), \
                patch.object(sv.POPT_CFG, 'get_1wire_sensor_cfg', return_value={}):
            out = sv.replace_StringVARS('$uptimeSys / $uptime', port_handler=MagicMock(
                get_stat_timer=MagicMock(return_value=__import__('datetime').datetime.now())))
        self.assertTrue(out.startswith('1h,1m / '), out)
        self.assertNotIn('$', out)

    def test_old_1wire_values_before_first_reading(self):
        from cli import StringVARS as sv
        cfg = {'$1wire-1': {}, '$1wire-10': {}}
        vals = {'$1wire-1': '10.0', '$1wire-10': '20.0'}
        with patch.object(sv, 'sensor_lookup', lambda: se.sensor_lookup(se.SensorStore())), \
                patch.object(sv.POPT_CFG, 'get_1wire_sensor_cfg', return_value=cfg), \
                patch.object(sv, 'get_1wire_value', vals.get):
            self.assertEqual(sv.replace_StringVARS('$1wire-1 $1wire-10'), '10.0 20.0')
            self.assertEqual(sv.replace_StringVARS('$1wire-10 $1wire-1'), '20.0 10.0')


class PrefixTest(unittest.TestCase):
    """ review R19 S-A2: a variable must never replace the prefix of another one (wrong beacon values) """

    def setUp(self):
        self.st = se.SensorStore()
        self.st.set('gpio1', 1, se.LEVEL, 'gpio')
        self.st.set('1wire-1', 10.0, se.TEMPERATURE, '1wire')
        self.st.set('load', 0.5, se.LOAD, 'system')
        self.st.set('cpuTemp', 47.2, se.TEMPERATURE, 'cpu')
        self.st.set('sens.bme280.temp', 8.0, se.TEMPERATURE, 'iio')

    def rep(self, text):
        return se.replace_sensor_vars(text, self.st, 'metric')

    def test_reported_cases(self):
        self.assertEqual(self.rep('$gpio17'), 'n/a')                 # not '17' (was: '$gpio1' + '7')
        self.assertEqual(self.rep('$1wire-10'), '$1wire-10')         # not the value of sensor 1
        self.assertEqual(self.rep('$loadavg'), '$loadavg')           # not '0.50avg'

    def test_whole_names_still_work(self):
        self.assertEqual(self.rep('$gpio1 $1wire-1 $load $cpuTemp'), '1 10.0 0.50 47.2')
        self.assertEqual(self.rep('T=$sens.bme280.temp C'), 'T=8.0 C')

    def test_boundaries(self):
        self.assertEqual(self.rep('CPU $cpuTemp.'), 'CPU 47.2.')             # end of a sentence
        self.assertEqual(self.rep('($load),$gpio1;'), '(0.50),1;')
        self.assertEqual(self.rep('$load-avg'), '0.50-avg')                  # '-' is a boundary
        self.assertEqual(self.rep('$sens.bme280.temp.'), '8.0.')
        self.assertEqual(self.rep('$cpuTempX $cpuTemp_2'), '$cpuTempX $cpuTemp_2')
        self.assertEqual(self.rep('$ $5 $$load'), '$ $5 $0.50')
        self.assertEqual(self.rep('no vars'), 'no vars')

    def test_one_pass_value_not_scanned_again(self):
        st = se.SensorStore()
        st.set('a', 1.0, 'x', 's')
        self.assertEqual(se.replace_vars('$a $b', {'a': '$b', 'b': 'B'}.get), '$b B')

    def test_string_vars_system_and_sensor_together(self):
        from cli import StringVARS as sv
        cfg = {'$1wire-1': {}}
        with patch.object(sv, 'sensor_lookup', lambda: se.sensor_lookup(self.st, 'metric')), \
                patch.object(sv.POPT_CFG, 'get_1wire_sensor_cfg', return_value=cfg), \
                patch.dict(sv.STRING_VARS, {'$ver': lambda **kw: '2.1'}):
            out = sv.replace_StringVARS('$ver $version $gpio17 $1wire-10 $1wire-1 $loadavg $load.')
        self.assertEqual(out, '2.1 $version n/a $1wire-10 10.0 $loadavg 0.50.')


class CpuSystemTest(TreeCase):
    def test_cpu_zone_by_type(self):
        _write(self.root, 'class/thermal/thermal_zone0/type', 'acpitz\n')
        _write(self.root, 'class/thermal/thermal_zone0/temp', '30000\n')
        _write(self.root, 'class/thermal/thermal_zone1/type', 'cpu-thermal\n')
        _write(self.root, 'class/thermal/thermal_zone1/temp', '47236\n')
        src = se.CpuTempSource(sys_path=self.root)
        self.assertTrue(src.available())
        self.assertEqual(src.read(), [('cpuTemp', 47.2, se.TEMPERATURE)])

    def test_no_thermal(self):
        self.assertFalse(se.CpuTempSource(sys_path=self.root).available())

    def test_system(self):
        _write(self.root, 'uptime', '90061.52 300000.00\n')
        _write(self.root, 'meminfo', 'MemTotal:  4000000 kB\nMemFree: 100 kB\nMemAvailable: 1000000 kB\n')
        du = namedtuple('du', 'total used free')(1000, 750, 250)
        src = se.SystemSource(proc_path=self.root, loadavg=lambda: (0.456, 0.3, 0.2),
                              disk_usage=lambda p: du)
        self.assertEqual(sorted(src.read()), sorted([
            ('load', 0.46, se.LOAD), ('uptimeSys', 90061.52, se.DURATION),
            ('memFree', 25.0, se.PERCENT), ('diskFree', 25.0, se.PERCENT)]))

    def test_system_missing_files(self):
        src = se.SystemSource(proc_path=self.root, loadavg=lambda: (1.0, 0, 0),
                              disk_usage=MagicMock(side_effect=OSError))
        self.assertEqual(src.read(), [('load', 1.0, se.LOAD)])


class IioTest(TreeCase):
    def _bme(self, n, name='bme280'):
        dev = f'bus/iio/devices/iio:device{n}'
        _write(self.root, f'{dev}/name', name + '\n')
        _write(self.root, f'{dev}/in_temp_input', '8010.000000000\n')                  # m°C, decimal
        _write(self.root, f'{dev}/in_pressure_input', '100.327289062\n')               # kPa
        _write(self.root, f'{dev}/in_humidityrelative_input', '71234.000000000\n')     # m%

    def test_bme280_real_format(self):
        self._bme(0)
        src = se.IioSource(sys_path=self.root)
        self.assertTrue(src.available())
        self.assertEqual(src.read(), [('sens.bme280.temp', 8.01, se.TEMPERATURE),
                                      ('sens.bme280.press', 1003.27, se.PRESSURE),
                                      ('sens.bme280.hum', 71.23, se.HUMIDITY)])

    def test_two_devices_same_name_and_order(self):
        self._bme(10)
        self._bme(2)
        names = [n for n, _ in se.IioSource(sys_path=self.root).devices()]
        self.assertEqual(names, ['bme280', 'bme280_2'])

    def test_raw_scale_offset_bmp(self):
        dev = 'bus/iio/devices/iio:device0'
        _write(self.root, f'{dev}/name', 'BMP-280\n')
        _write(self.root, f'{dev}/in_temp_raw', '2000\n')
        _write(self.root, f'{dev}/in_temp_offset', '100\n')
        _write(self.root, f'{dev}/in_temp_scale', '10\n')
        self.assertEqual(se.IioSource(sys_path=self.root).read(), [('sens.bmp-280.temp', 21.0, se.TEMPERATURE)])

    def test_no_iio(self):
        src = se.IioSource(sys_path=self.root)
        self.assertFalse(src.available())
        self.assertEqual(src.read(), [])


class OneWireTest(unittest.TestCase):
    def test_reads_cfg_and_feeds_old_values(self):
        old = {}
        cfg = {'$1wire-1': {'device_path': '28-0001'}, '$1wire-2': {'device_path': '28-0002'},
               '$1wire-3': {'device_path': ''}}
        temps = {'28-0001': (21.5, 70.7), '28-0002': ()}
        src = se.OneWireSource(get_cfg=lambda: cfg, get_interval=lambda: 60, read_temp=temps.get,
                               is_device=lambda: True, set_old=old.__setitem__)
        self.assertEqual(src.interval, 60.0)
        self.assertEqual(src.read(), [('1wire-1', 21.5, se.TEMPERATURE), ('1wire-2', None, se.TEMPERATURE)])
        self.assertEqual(old, {'$1wire-1': 21.5, '$1wire-2': None})

    def test_not_available(self):
        src = se.OneWireSource(get_cfg=lambda: {'$1wire-1': {}}, get_interval=lambda: 'x',
                               read_temp=None, is_device=lambda: False, set_old=None)
        self.assertFalse(src.available())
        self.assertEqual(src.interval, 60.0)


class GpioTest(unittest.TestCase):
    def test_inputs_only_logical(self):
        gpio = MagicMock()
        gpio.get_snapshot.return_value = {23: {'level': 0, 'dir_in': True}, 17: {'level': 1, 'dir_in': False},
                                          24: {'level': None, 'dir_in': True}}
        gpio.get_pin_val.side_effect = lambda pin: {23: True, 24: None}[pin]
        src = se.GpioInputSource(lambda: gpio)
        self.assertEqual(src.read(), [('gpio23', 1, se.LEVEL), ('gpio24', None, se.LEVEL)])

    def test_no_gpio(self):
        src = se.GpioInputSource(lambda: None)
        self.assertFalse(src.available())
        self.assertEqual(src.read(), [])


class _Src(se.SensorSource):
    def __init__(self, sid, interval, values, fail=False, avail=True):
        self.id = sid
        self.interval = interval
        self.values = values
        self.fail = fail
        self.avail = avail
        self.calls = 0
        self.threads = []

    def available(self):
        return self.avail

    def read(self):
        self.calls += 1
        self.threads.append(threading.current_thread().name)
        if self.fail:
            raise IOError('bus error')
        return list(self.values)


class ManagerTest(unittest.TestCase):
    def test_intervals(self):
        now = [0.0]
        fast = _Src('fast', 1.0, [('a', 1, se.LEVEL)])
        slow = _Src('slow', 30.0, [('b', 2, se.LOAD)])
        mgr = se.SensorManager([fast, slow], store=se.SensorStore(), clock=lambda: now[0])
        for t in range(0, 31):
            now[0] = float(t)
            mgr.poll()
        self.assertEqual((fast.calls, slow.calls), (31, 2))
        self.assertEqual(mgr.store.get('b').max_age, 90.0)

    def test_error_keeps_values_marked_and_logs_once(self):
        src = _Src('iio', 1.0, [('x', 5.0, se.TEMPERATURE)])
        mgr = se.SensorManager([src], store=se.SensorStore(), clock=lambda: 0.0)
        mgr.poll(force=True)
        src.fail = True
        with patch.object(se, 'log_throttled') as log:
            mgr.poll(force=True)
            mgr.poll(force=True)
        self.assertEqual(mgr.store.get('x').status, se.ERROR)
        self.assertEqual(mgr.store.get('x').value, 5.0)
        self.assertEqual(log.call_count, 2)                 # throttling is done by log_throttled
        self.assertEqual(log.call_args[0][2], ('sensors', 'iio'))

    def test_gone_sensor_and_unavailable_source_dropped(self):
        src = _Src('1wire', 1.0, [('1wire-1', 20.0, se.TEMPERATURE), ('1wire-2', 21.0, se.TEMPERATURE)])
        mgr = se.SensorManager([src], store=se.SensorStore(), clock=lambda: 0.0)
        mgr.poll(force=True)
        src.values = [('1wire-1', 20.5, se.TEMPERATURE)]
        mgr.poll(force=True)
        self.assertEqual(mgr.store.names(), ['1wire-1'])
        src.avail = False
        mgr.poll(force=True)
        self.assertEqual(mgr.store.names(), [])

    def test_own_thread_and_stop(self):
        src = _Src('cpu', 0.01, [('cpuTemp', 40.0, se.TEMPERATURE)])
        mgr = se.SensorManager([src], store=se.SensorStore())
        mgr.TICK = 0.01
        mgr.start()
        deadline = time.time() + 2.0
        while src.calls < 3 and time.time() < deadline:
            time.sleep(0.01)
        mgr.stop()
        self.assertFalse(mgr.is_running())
        self.assertGreaterEqual(src.calls, 3)
        self.assertEqual(set(src.threads), {'popt_sensors'})
        calls = src.calls
        time.sleep(0.05)
        self.assertEqual(src.calls, calls)

    def test_default_sources(self):
        ids = [s.id for s in se.default_sources(get_gpio=lambda: None)]
        self.assertEqual(ids, ['cpu', 'system', 'iio', '1wire', 'gpio'])


class CoreHookTest(unittest.TestCase):
    def test_core_start_and_close_robust(self):
        """ review DEV-Core S3a SOLL 1/2: sensor init in try/except (-> None), close checks for None """
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'core', 'popt_core.py')
        with open(path, encoding='utf-8') as f:
            src = f.read()                  # text only: importing the core needs the full environment
        init = src[src.index('# Sensors (DEV-Automation S3)'):src.index('# Core Tasker')]
        self.assertIn('try:', init)
        self.assertIn('self._sensors = None', init)
        close = src[src.index('def close_popt'):]
        self.assertIn("getattr(self, '_sensors', None)", close)
        self.assertNotIn('self._sensors.stop()', close)

    def test_core_tasker_no_1wire(self):
        import inspect
        from core import core_tasker
        src = inspect.getsource(core_tasker)
        self.assertNotIn('oneWire_task', src)
        self.assertNotIn('_tasker_1wire', src)


if __name__ == '__main__':
    unittest.main()
