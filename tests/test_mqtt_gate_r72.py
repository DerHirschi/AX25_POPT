import cli  # noqa: F401  (import order: avoids circular imports)
"""
R72 PRIO 107 step 5: poptGPIO/mqtt_gate.py on the fake backend (no hardware, no output on a real pin): the same
checks as remote_set, own release flag and time limit, the hardware thread ends the time, fixed reasons
"""
import unittest
from unittest import mock

from poptGPIO import mqtt_gate as mg
from poptGPIO import poptGPIO_main as main_mod
from poptGPIO import remote_gpio as rg
from poptGPIO.gpio_backend import FakeBackend
from tests.test_remote_gpio_r72 import CfgStub, Clock, Store, pin, wait_for


def mq(n, **kw):
    return pin(n, **dict(dict(mqtt_read=True, mqtt_switch=True, mqtt_max_s=60, mqtt_name='Relais'), **kw))


class MqttGate(unittest.TestCase):
    def setUp(self):
        self.conf = {
            'pin_17': mq(17),
            'pin_5': mq(5, polarity_high=0, mqtt_name='Lampe'),
            'pin_22': mq(22, mqtt_max_s=0),                              # no limit: not switchable
            'pin_23': mq(23, mqtt_switch='yes'),                         # not exactly True
            'pin_24': mq(24, mqtt_read=False),                           # switch without read: nothing
            'pin_20': mq(20, task_name='dx_alarm'),                      # automation holds it
            'pin_4': pin(4, pin_dir_in=True, mqtt_read=True, mqtt_switch=True, mqtt_max_s=5),
            'pin_6': pin(6),                                             # not released
            'pin_1': mq(1),                                              # ID EEPROM
        }
        self.cfg = CfgStub(self.conf)
        self.be, self.clock = FakeBackend(), Clock()
        for p in (mock.patch.object(main_mod, 'POPT_CFG', self.cfg),
                  mock.patch.object(main_mod, 'select_backend', return_value=(self.be, 'backend=fake'))):
            p.start()
            self.addCleanup(p.stop)
        self.gpio = main_mod.poptGPIO_main(None)
        self.addCleanup(self.gpio.close_gpio_pins)
        self.gpio._worker._clock = self.clock
        self.alt = {}
        self.be.pin_state = lambda p: {'alt': self.alt.get(p), 'used_by': None}
        self.onewire, self.dw = [], []
        p = mock.patch.object(rg, 'onewire_pins', lambda cfg=None: self.onewire)
        p.start()
        self.addCleanup(p.stop)
        self.rg = rg.RemoteGpio(self.gpio, cfg=self.cfg, store=Store(), dw_pins=lambda: self.dw, wall=Clock(),
                                mono=self.clock)
        p = mock.patch.object(mg, 'get_remote_gpio', lambda core: self.rg if core == 'core' else None)
        p.start()
        self.addCleanup(p.stop)

    def test_defaults_closed(self):
        self.assertEqual(mg.mqtt_pin_cfg({}), dict(mqtt_read=False, mqtt_switch=False, mqtt_max_s=0, mqtt_name=''))
        self.assertEqual(mg.mqtt_pin_cfg(dict(mqtt_read=True, mqtt_switch=1, mqtt_max_s=70000))['mqtt_max_s'], 0)
        self.assertFalse(mg.mqtt_pin_cfg(dict(mqtt_read=True, mqtt_switch=1))['mqtt_switch'])
        self.assertEqual(mg.MQTT_PIN_DEFAULTS, dict(mqtt_read=False, mqtt_switch=False, mqtt_max_s=0, mqtt_name=''))

    def test_pins(self):
        got = {d['pin']: d for d in mg.pins('core')}
        self.assertEqual(sorted(got), [1, 4, 5, 17, 20, 22, 23])             # 6, 24: not released for MQTT
        self.assertEqual([p for p, d in sorted(got.items()) if d['switchable']], [5, 17])
        self.assertEqual(got[17], dict(pin=17, name='Relais', out=True, switchable=True, value=0, on=False, why=[]))
        self.assertEqual(got[5]['value'], 0)                                 # polarity: logical value
        self.assertFalse(got[4]['out'])
        self.assertEqual((got[23]['out'], got[23]['why']), (False, []))       # another output: state only
        self.assertIn('id_eeprom', got[1]['why'])
        self.assertIn('task', got[20]['why'])
        self.assertEqual(got[22]['why'][0], 'not_allowed')
        self.assertEqual(mg.pins(None), [])

    def test_set_and_brake(self):
        self.assertEqual(mg.set('core', 17, True), (True, 'ok'))
        self.assertTrue(self.be.level[17])
        self.assertAlmostEqual(self.gpio.times_left()[17], 60.0)
        self.assertEqual([d['value'] for d in mg.pins('core') if d['pin'] == 17], [1])
        self.clock.t += 60.5                                                 # the hardware thread ends it
        self.assertTrue(wait_for(lambda: self.be.level[17] is False))
        self.assertEqual(mg.set('core', 17, True), (True, 'ok'))
        self.assertEqual(mg.set('core', 17, False), (True, 'ok'))            # the rest value ends the time
        self.assertNotIn(17, self.gpio.times_left())
        self.assertEqual(mg.set('core', 5, True), (True, 'ok'))
        self.assertFalse(self.be.level[5])                                   # logical 1 = low

    def test_refusals(self):
        for p, want in ((22, 'not_allowed'), (23, 'not_allowed'), (24, 'not_allowed'), (4, 'not_allowed'),
                        (20, 'conflict'), (1, 'conflict'), (6, 'not_allowed'), (9, 'not_set_up')):
            with self.subTest(pin=p):
                self.assertEqual(mg.set('core', p, True), (False, want))
        for p, on in ((17, 1), (17, None), ('17', True), (40, True), (-1, True)):
            self.assertEqual(mg.set('core', p, on), (False, 'bad_value'))
        self.assertEqual(mg.set(None, 17, True), (False, 'no_worker'))
        self.assertFalse(any(self.be.level.get(p) for p in (1, 4, 6, 20, 22, 23, 24)))

    def test_live_alt_unknown_onewire(self):
        self.alt[17] = 'a0 PWM0'
        self.gpio.reinit_gpio()
        self.gpio.gpio_tasker()
        self.assertEqual(mg.set('core', 17, True), (False, 'alt'))
        self.alt.clear()
        self.be.pin_readable = lambda p: False                             # state not readable
        self.gpio.reinit_gpio()
        self.gpio.gpio_tasker()
        self.assertEqual(mg.set('core', 17, True), (False, 'unknown'))
        self.conf['pin_17'] = rg.confirm_unknown(self.conf['pin_17'])       # the sysop at the core
        self.gpio.reinit_gpio()
        self.gpio.gpio_tasker()
        self.assertEqual(mg.set('core', 17, True), (True, 'ok'))            # counter-check
        self.assertEqual(mg.set('core', 5, True), (False, 'unknown'))
        self.be.pin_readable = lambda p: True
        self.onewire = [17]
        self.gpio.reinit_gpio()
        self.gpio.gpio_tasker()
        self.assertEqual(mg.set('core', 17, True), (False, 'conflict'))

    def test_off_on_foreign_pins(self):
        """ SECURITY>DIREWOLF-17: OFF writes on a pin not switchable only while our time runs, and then REST """
        self.gpio.timed_write(23, True, None)                               # an output MQTT does not own
        self.be.calls.clear()
        for p in (23, 20, 6, 1):
            with self.subTest(pin=p):
                self.assertEqual(mg.set('core', p, False), (False, 'not_allowed'))
        self.assertFalse([c for c in self.be.calls if c[0] == 'write'])
        self.assertTrue(self.be.level[23])
        self.assertEqual(mg.set('core', 17, True), (True, 'ok'))
        self.conf['pin_17']['mqtt_switch'] = False                          # release taken back, time runs
        self.assertEqual(mg.set('core', 17, True), (False, 'not_allowed'))  # counter-check: no ON
        self.assertEqual(mg.set('core', 17, False), (True, 'ok'))           # REST
        self.assertFalse(self.be.level[17])
        self.assertNotIn(17, self.gpio.times_left())
        self.assertEqual(mg.set('core', 17, False), (False, 'not_allowed'))  # no time of ours any more
        self.conf['pin_17']['mqtt_switch'] = True
        self.clock.t += mg.MIN_GAP_S
        self.assertEqual(mg.set('core', 17, True), (True, 'ok'))
        self.rg.way_write(17, 1, 5.0, 'other')                              # another way takes the time over
        self.conf['pin_17']['mqtt_switch'] = False
        self.assertEqual(mg.set('core', 17, False), (False, 'not_allowed'))

    def test_pins_from_cache_set_reads_fresh(self):
        """ the bridge asks pins() every 5 s: no live read per pin there; set() reads its pin anew (K4) """
        mg.pins('core')
        calls = []
        self.be.pin_state = lambda p: calls.append(p) or {'alt': self.alt.get(p), 'used_by': None}
        mg.pins('core')
        self.assertEqual(calls, [])
        self.alt[17] = 'a5 SPI1'                                            # at run time, no reinit
        self.assertEqual(mg.set('core', 17, True), (False, 'alt'))
        self.assertEqual(calls, [17])

    def test_min_gap_and_release_all(self):
        """ SECURITY>KOORDINATION-540 K10: ON at most every MIN_GAP_S per pin, OFF always; SOLL 4: MQTT off
            ends the running MQTT times at once (not those of PRP) """
        self.assertEqual(mg.set('core', 17, True), (True, 'ok'))
        self.assertEqual(mg.set('core', 17, False), (True, 'ok'))           # OFF is never held back
        self.assertEqual(mg.set('core', 17, True), (False, 'busy'))
        self.assertFalse(self.be.level[17])
        self.clock.t += mg.MIN_GAP_S
        self.assertEqual(mg.set('core', 17, True), (True, 'ok'))
        self.assertEqual(mg.set('core', 5, True), (True, 'ok'))             # its own gap per pin
        self.assertEqual(mg.release_all('core'), [(5, 'ok'), (17, 'ok')])
        self.assertEqual(self.gpio.times_left(), {})
        self.assertFalse(self.be.level[17])
        self.assertEqual(mg.release_all('other core'), [])                  # no GPIO part: nothing

    def test_no_rest_never_written(self):
        """ SECURITY>DIREWOLF-18 KANN 2: a released pin without a rest value (value None) is never switched """
        self.conf['pin_17']['value'] = None
        self.gpio.reinit_gpio()
        self.gpio.gpio_tasker()
        self.be.calls.clear()
        self.assertEqual(mg.set('core', 17, True), (False, 'conflict'))
        self.assertEqual(mg.set('core', 17, False), (False, 'not_allowed'))
        self.assertFalse([c for c in self.be.calls if c[0] == 'write' and c[1] == 17])
        self.assertIn('no_rest', [d['why'] for d in mg.pins('core') if d['pin'] == 17][0])

    def test_one_lock(self):
        """ KANN 1: check and write under the same lock """
        seen = []
        real = self.rg.way_write
        self.rg.way_write = lambda *a: seen.append(self.rg.way_lock()._is_owned()) or real(*a)
        self.assertEqual(mg.set('core', 17, True), (True, 'ok'))
        self.assertEqual(seen, [True])

    def test_rest_high(self):
        """ ON = away from the rest value, OFF = the rest value """
        self.conf['pin_17']['value'] = True
        self.gpio.reinit_gpio()
        self.gpio.gpio_tasker()
        self.assertEqual(mg.set('core', 17, True), (True, 'ok'))
        self.assertFalse(self.be.level[17])
        self.assertEqual([d['on'] for d in mg.pins('core') if d['pin'] == 17], [True])
        self.assertEqual(mg.set('core', 17, False), (True, 'ok'))
        self.assertTrue(self.be.level[17])

    def test_change_of_inputs_ends_time(self):
        self.assertEqual(mg.set('core', 17, True), (True, 'ok'))
        self.dw.append(27)                                                  # a Dire Wolf instance takes a pin
        mg.pins('core')
        self.assertFalse(self.be.level[17])                                 # rest value written
        self.assertNotIn(17, self.gpio.times_left())

    def test_busy_and_hw_error(self):
        with mock.patch.object(self.gpio, 'timed_write', side_effect=TimeoutError):
            self.assertEqual(mg.set('core', 17, True), (False, 'busy'))
        with mock.patch.object(rg, 'log_throttled') as log, \
                mock.patch.object(self.gpio, 'timed_write', side_effect=IOError('closed')):
            self.assertEqual(mg.set('core', 17, True), (False, 'hw_error'))
        self.assertTrue(log.called)                                         # throttled: patched, not assertLogs
        with self.assertLogs('PoPT', 'ERROR'):
            with mock.patch.object(self.rg, 'way_check', side_effect=RuntimeError('x')):
                self.assertEqual(mg.set('core', 17, True), (False, 'hw_error'))
                self.assertEqual(mg.pins('core'), [])
        self.assertTrue({r for r in mg.REASONS} >= {'ok', 'busy', 'hw_error', 'unknown', 'alt', 'conflict'})


if __name__ == '__main__':
    unittest.main()
