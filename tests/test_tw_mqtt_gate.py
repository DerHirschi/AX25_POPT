"""
Testwache PRIO 107 step 5 (KOORDINATION): BLIND tests of poptGPIO.mqtt_gate against mqtt.md 2.5 (952056456) and
the entries of DIREWOLF>TESTWACHE-13, without the code. Real poptGPIO_main on gpio_backend.FakeBackend, core stub
with get_GPIO(), RemoteGpio singleton reset per test. Rules: the same locks as remote_set (0/1, live ALT, unknown,
1-Wire), only pins with mqtt_switch exactly True, mqtt_max_s and the start value, the OFF rule of SECURITY>WEB-63,
types, nothing raises.
"""
import cli  # noqa: F401
import importlib.util
import time
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

LIVE_ALT = {12: 'a0 PWM0'}


def there():
    return importlib.util.find_spec('poptGPIO.mqtt_gate') is not None


def conf_for(spec):
    """ spec: {pin: dict of overrides}; outputs at rest 0 with mqtt_read/switch on unless overridden """
    from cfg.default_config import getNew_gpio_pin_cfg
    out = {}
    for p, kw in spec.items():
        name, c = getNew_gpio_pin_cfg(p)
        c.update(pin_dir_in=False, value=0, remote_read=False, remote_set=False,
                 mqtt_read=True, mqtt_switch=True, mqtt_max_s=30, mqtt_name=f'P{p}')
        c.update(kw)
        out[name] = c
    return out


@unittest.skipUnless(there(), 'poptGPIO.mqtt_gate not built')
class Base(unittest.TestCase):
    SPEC = {17: {}, 0: {}, 12: {}, 22: {'mqtt_switch': False}, 23: {'pin_dir_in': True},
            24: {'mqtt_read': False}, 25: {'mqtt_switch': 1}, 26: {'mqtt_max_s': 0}, 4: {}}
    LIVE = 'gpio'
    ONEWIRE = [4]

    def setUp(self):
        from poptGPIO import gpio_backend as gb
        from poptGPIO import poptGPIO_main as main_mod
        import poptGPIO.remote_gpio as rgm
        self.hw = gb.FakeBackend()
        conf = conf_for(self.SPEC)
        cfg = MagicMock()
        cfg.get_gpio_cfg.return_value = conf
        cfg.get_port_CFGs.return_value = {}
        cfg.get_automation_rules_cfg.return_value = {}
        cfg.get_ext_process_cfg.return_value = []
        live = self.LIVE

        def pin_state(be, pin):
            if live == 'broken':
                raise OSError('not readable')
            return dict(alt=LIVE_ALT.get(pin), used_by=None)
        ow = list(self.ONEWIRE)
        ps = [patch.object(main_mod, 'POPT_CFG', cfg),
              patch.object(main_mod, 'select_backend', return_value=(self.hw, 'backend=fake (tw)')),
              patch.object(gb.FakeBackend, 'pin_state', pin_state, create=True)]
        if hasattr(rgm, 'POPT_CFG'):
            ps.append(patch.object(rgm, 'POPT_CFG', cfg))
        if hasattr(rgm, 'onewire_pins'):
            ps.append(patch.object(rgm, 'onewire_pins', lambda *a, **k: list(ow)))
        for p in ps:
            p.start()
            self.addCleanup(p.stop)
        self.gpio = main_mod.poptGPIO_main(MagicMock())
        self.addCleanup(self.gpio.close_gpio_pins)
        self.t = [1000.0]
        self.gpio._worker._clock = lambda: self.t[0]
        rgm._instance = None
        self.addCleanup(setattr, rgm, '_instance', None)
        self.core = SimpleNamespace(get_GPIO=lambda: self.gpio)
        from poptGPIO import mqtt_gate as mg
        self.mg = mg

    def writes(self, pin, since=0):
        return [c for c in self.hw.calls[since:] if c[0] == 'write' and c[1] == pin]

    def level_soon(self, pin, want, wait=3.0):
        end = time.monotonic() + wait
        while time.monotonic() < end:
            if self.hw.level.get(pin) == want:
                return True
            time.sleep(0.05)
        return self.hw.level.get(pin) == want

    def entry(self, pin):
        return {e['pin']: e for e in self.mg.pins(self.core)}.get(pin)


class Pins(Base):
    def test_list_only_mqtt_read_sorted(self):
        got = [e['pin'] for e in self.mg.pins(self.core)]
        self.assertEqual(got, sorted(got))
        self.assertNotIn(24, got)
        self.assertIn(17, got)

    def test_switchable(self):
        self.assertTrue(self.entry(17)['switchable'])
        for pin, why in ((0, 'BCM 0'), (12, 'live ALT'), (22, 'mqtt_switch off'), (23, 'input'),
                         (25, 'mqtt_switch 1, not exactly True'), (26, 'mqtt_max_s 0'), (4, '1-Wire')):
            with self.subTest(pin=pin, why=why):
                e = self.entry(pin)
                if e is not None:
                    self.assertFalse(e['switchable'], why)

    def test_out_only_with_mqtt_switch_true(self):
        self.assertFalse(self.entry(22)['out'])
        self.assertFalse(self.entry(25)['out'])
        self.assertTrue(self.entry(17)['out'])

    def test_defaults_off(self):
        from cfg.default_config import getNew_gpio_pin_cfg
        _n, c = getNew_gpio_pin_cfg(17)
        c = self.mg.mqtt_pin_cfg(c)
        self.assertFalse(c.get('mqtt_read'))
        self.assertFalse(c.get('mqtt_switch'))

    def test_max_s_range_fail_closed(self):
        """ an invalid mqtt_max_s becomes 0 (or stays in 1..65535); 0 means not switchable (pin 26 above) """
        from cfg.default_config import getNew_gpio_pin_cfg
        for bad in (0, -1, 65536, 'x', None, True, 2.5):
            _n, c = getNew_gpio_pin_cfg(17)
            c.update(mqtt_read=True, mqtt_switch=True, mqtt_max_s=bad)
            with self.subTest(bad=bad):
                v = self.mg.mqtt_pin_cfg(c).get('mqtt_max_s')
                self.assertTrue(type(v) is int and (v == 0 or 1 <= v <= 65535), v)
                self.assertNotEqual(v, bad if type(bad) is int and not 1 <= bad <= 65535 and bad != 0 else -999)

    def test_name_cleaned(self):
        from cfg.default_config import getNew_gpio_pin_cfg
        _n, c = getNew_gpio_pin_cfg(17)
        c.update(mqtt_name='Tor\x1b[2J\u202eLANGERNAME')
        name = self.mg.mqtt_pin_cfg(c).get('mqtt_name')
        self.assertLessEqual(len(name.encode()), 8)
        self.assertTrue(name.isprintable(), repr(name))


class Set(Base):
    def test_on_then_time_ends_at_rest(self):
        ok, why = self.mg.set(self.core, 17, True)
        self.assertEqual((ok, why), (True, 'ok'))
        self.assertTrue(self.level_soon(17, 1))
        self.t[0] += 31
        self.assertTrue(self.level_soon(17, 0), 'back to the start value after mqtt_max_s')

    def test_off_ends_the_time(self):
        self.mg.set(self.core, 17, True)
        self.assertTrue(self.level_soon(17, 1))
        self.assertEqual(self.mg.set(self.core, 17, False), (True, 'ok'))
        self.assertTrue(self.level_soon(17, 0))

    def test_locked_pins_never_written(self):
        for pin in (0, 12, 22, 23, 24, 25, 26, 4, 5):
            with self.subTest(pin=pin):
                n = len(self.hw.calls)
                ok, why = self.mg.set(self.core, pin, True)
                time.sleep(0.05)
                self.assertFalse(ok)
                self.assertIn(why, self.mg.REASONS)
                self.assertEqual(self.writes(pin, n), [])

    def test_alt_reason(self):
        self.assertEqual(self.mg.set(self.core, 12, True), (False, 'alt'))

    def test_off_on_foreign_pin_without_own_time_refused(self):
        """ SECURITY>WEB-63: OFF to a pin that is not switchable writes only while our own time runs """
        n = len(self.hw.calls)
        self.assertEqual(self.mg.set(self.core, 22, False), (False, 'not_allowed'))
        time.sleep(0.05)
        self.assertEqual(self.writes(22, n), [])

    def test_off_after_switch_became_locked_while_time_runs(self):
        self.assertEqual(self.mg.set(self.core, 17, True), (True, 'ok'))
        self.assertTrue(self.level_soon(17, 1))
        # an OFF on another pin with no own time is refused, the own one is honoured
        self.assertEqual(self.mg.set(self.core, 22, False)[0], False)
        self.assertEqual(self.mg.set(self.core, 17, False), (True, 'ok'))

    def test_types(self):
        for pin, on in ((17, 1), (17, 'ON'), (17, None), ('17', True), (28, True), (-1, True), (True, True),
                        (17.0, True)):
            with self.subTest(pin=pin, on=on):
                n = len(self.hw.calls)
                self.assertEqual(self.mg.set(self.core, pin, on), (False, 'bad_value'))
                self.assertEqual(self.writes(17, n), [])

    def test_no_gpio_part(self):
        core = SimpleNamespace(get_GPIO=lambda: None)
        import poptGPIO.remote_gpio as rgm
        rgm._instance = None
        self.assertEqual(self.mg.pins(core), [])
        self.assertEqual(self.mg.set(core, 17, True), (False, 'no_worker'))

    def test_never_raises(self):
        bad = SimpleNamespace(get_GPIO=lambda: 1 / 0)
        import poptGPIO.remote_gpio as rgm
        rgm._instance = None
        self.mg.pins(bad)
        self.mg.set(bad, 17, True)


class Unknown(Base):
    LIVE = 'broken'

    def test_unknown_locks(self):
        self.assertFalse(self.entry(17)['switchable'])
        n = len(self.hw.calls)
        self.assertEqual(self.mg.set(self.core, 17, True), (False, 'unknown'))
        self.assertEqual(self.writes(17, n), [])


if __name__ == '__main__':
    unittest.main()
