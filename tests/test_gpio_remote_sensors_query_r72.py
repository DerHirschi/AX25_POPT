"""
R72 #6 (KOORDINATION 27.12., DEV-GUI-2): facade query gpio.remote_sensors - the sensors PRP may offer, their
release in gpio_cfg['remote_sensors'] and NSENS_MAX, so that the GPIO settings frame never reads the store itself.
"""
import unittest
from unittest import mock

from automation.sensors import SensorStore
from poptGPIO import gpio_ui_port as gup
from poptGPIO import remote_gpio as rg
from prp.prp_gpio import proto as P


class Cfg:
    def __init__(self, gpio_cfg):
        self.gpio_cfg = gpio_cfg

    def get_gpio_cfg(self):
        return self.gpio_cfg


class RemoteSensorsQuery(unittest.TestCase):
    def setUp(self):
        self.store = SensorStore()
        self.store.set('cpuTemp', 48.5, 'temp', 'cpu')
        self.store.set('1wire-28-000000000001', 21.0, 'temp', '1wire')
        self.store.set('sens.bme280.hum', 40, 'hum', 'iio')
        self.store.set('gpio.17', 1, 'gpio', 'gpio')                # GPIO input: never offered
        self.store.set('rule.x', 3, 'var', 'rules')                 # rule variable: never offered
        self.cfg = Cfg({rg.SENSORS_KEY: {'cpuTemp': True, '1wire-28-000000000001': {'remote_read': True, 'pin': 4},
                                         'sens.bme280.hum': False, 'sens.gone.temp': True}})
        for p in (mock.patch('cfg.popt_config.POPT_CFG', self.cfg),
                  mock.patch.object(rg, 'onewire_pins', lambda cfg=None: [4])):
            p.start()
            self.addCleanup(p.stop)

    def test_answer(self):
        got = gup._remote_sensors(None, store=self.store)
        self.assertEqual((got['max'], got['onewire_pins']), (P.NSENS_MAX, [4]))
        self.assertEqual(got['sensors'], [
            {'name': '1wire-28-000000000001', 'kind': 1, 'value': 21.0, 'released': True, 'pin': 4},
            {'name': 'cpuTemp', 'kind': 5, 'value': 48.5, 'released': True, 'pin': P.PIN_NONE},
            {'name': 'sens.bme280.hum', 'kind': 3, 'value': 40, 'released': False, 'pin': P.PIN_NONE},
            {'name': 'sens.gone.temp', 'kind': 2, 'value': None, 'released': True, 'pin': P.PIN_NONE},  # no value
        ])

    def test_bad_entries_and_unknown_onewire(self):
        self.cfg.gpio_cfg = {rg.SENSORS_KEY: {'cpuTemp': {'remote_read': 'yes', 'pin': 99}}}
        with mock.patch.object(rg, 'onewire_pins', lambda cfg=None: None):
            got = gup._remote_sensors(None, store=self.store)
        self.assertEqual(got['onewire_pins'], None)
        cpu = [s for s in got['sensors'] if s['name'] == 'cpuTemp'][0]
        self.assertEqual((cpu['released'], cpu['pin']), (False, P.PIN_NONE))   # not exactly True, pin out of range
        self.cfg.gpio_cfg = {}
        self.assertFalse(any(s['released'] for s in gup._remote_sensors(None, store=self.store)['sensors']))

    def test_registered_admin_also_net(self):
        """ R83 GCV-29: read only, also for the remote GUI (it saw 'no sensors') """
        from core.ui_port.queries import QUERIES
        q = QUERIES['gpio.remote_sensors']
        self.assertEqual((q.role, q.local_only, q.kind), ('admin', False, 'job'))

if __name__ == '__main__':
    unittest.main()
