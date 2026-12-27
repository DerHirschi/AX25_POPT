"""
Testwache R72 hunt: MQTT path together with remote GPIO over PRP on the same pin (real poptGPIO_main on
FakeBackend, harness of test_tw_mqtt_gate). SECURITY>WEB-63: an MQTT OFF to a pin that is not MQTT switchable
writes only while a time started OVER MQTT runs for that pin - a time started over PRP must not count. And an MQTT
OFF must not end a PRP time on a pin where mqtt_switch is off.
"""
import cli  # noqa: F401
import time
import unittest

from tests.test_tw_mqtt_gate import Base, there


@unittest.skipUnless(there(), 'mqtt_gate not built')
class PrpTimeMqttOff(Base):
    SPEC = {17: {'remote_read': True, 'remote_set': True, 'remote_max_s': 600, 'mqtt_switch': False},
            18: {'remote_read': True, 'remote_set': True, 'remote_max_s': 600}}
    ONEWIRE = []

    def prp_on(self, pin):
        import poptGPIO.remote_gpio as rgm
        rg = rgm.get_remote_gpio(self.core)
        res = rg.set_pins([(pin, 1, 300)], 'MD1OPR', 'prp')
        self.assertTrue(self.level_soon(pin, 1), res)

    def test_mqtt_off_does_not_end_a_prp_time(self):
        self.prp_on(17)
        n = len(self.hw.calls)
        ok, why = self.mg.set(self.core, 17, False)
        time.sleep(0.1)
        self.assertEqual((ok, why), (False, 'not_allowed'))
        self.assertEqual(self.writes(17, n), [])
        self.assertEqual(self.hw.level.get(17), 1)

    def test_counter_check_mqtt_switchable_pin(self):
        """ with mqtt_switch on, MQTT OFF may end the time (whoever started it) """
        self.prp_on(18)
        self.assertEqual(self.mg.set(self.core, 18, False), (True, 'ok'))
        self.assertTrue(self.level_soon(18, 0))

    def test_mqtt_on_then_prp_keeps_working(self):
        self.assertEqual(self.mg.set(self.core, 18, True), (True, 'ok'))
        self.assertTrue(self.level_soon(18, 1))
        import poptGPIO.remote_gpio as rgm
        rg = rgm.get_remote_gpio(self.core)
        rg.set_pins([(18, 0, 0)], 'MD1OPR', 'prp')
        self.assertTrue(self.level_soon(18, 0))
        self.t[0] += 31
        time.sleep(0.2)
        self.assertEqual(self.hw.level.get(18), 0, 'the ended MQTT time does not switch again')

    def test_mqtt_time_end_after_prp_set(self):
        """ MQTT ON (30 s), then PRP sets ON for 300 s: after the MQTT time the pin must not drop early to rest """
        self.assertEqual(self.mg.set(self.core, 18, True), (True, 'ok'))
        self.assertTrue(self.level_soon(18, 1))
        import poptGPIO.remote_gpio as rgm
        rgm.get_remote_gpio(self.core).set_pins([(18, 1, 300)], 'MD1OPR', 'prp')
        self.t[0] += 31
        time.sleep(0.3)
        self.assertEqual(self.hw.level.get(18), 1, 'the newer PRP time of 300 s holds the pin')


if __name__ == '__main__':
    unittest.main()
