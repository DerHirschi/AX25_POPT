"""
Testwache PRIO 106 (KOORDINATION, Security MUSS on 7818b7c9e): PRP_GPIO.md section 5 - remote_set "never for a
bus pin (pin_check.BUS_PINS), an ALT pin". I2C (2, 3), SPI (7-11), UART (14, 15), PCM (18-21), the 1-Wire bus (4)
and BCM 0/1 (ID EEPROM) are never released and never switched, even with remote_set True in gpio_cfg; a pin the
kernel shows in an ALT function (pin_state) neither. Checked where UI and CLI both get it from: layout().set_mask
(the service ANDs the right into it) and set_pins (the GPIO side checks again on every command). Counter-check:
a plain output (BCM 17) is released and switched. May be red until the fix of DEV-Direwolf.
"""
import cli  # noqa: F401
import time
import unittest

from tests.test_tw_remote_gpio_t3 import T3, there

BUS = {'I2C': (2, 3), 'SPI': (7, 8, 9, 10, 11), 'UART': (14, 15), 'PCM': (18, 19, 20, 21), '1-Wire': (4,),
       'ID EEPROM': (0, 1)}
PLAIN = 17
RUNTIME_ALT = 12


def conf_for(pins):
    from cfg.default_config import getNew_gpio_pin_cfg
    out = {}
    for p in pins:
        name, c = getNew_gpio_pin_cfg(p)
        c.update(pin_dir_in=False, value=0, remote_read=True, remote_set=True, remote_max_s=600,
                 remote_pulse_ms=5000)
        out[name] = c
    return out


@unittest.skipUnless(there(), 'poptGPIO.remote_gpio not built yet')
class NeverAlt(T3):
    test_exception_after_the_write_still_back_to_rest = test_counter_check_without_fault = None
    test_value_rest_ends_the_time = None
    PINS = sorted({p for v in BUS.values() for p in v} | {PLAIN, RUNTIME_ALT})

    def setUp(self):
        import tests.test_tw_remote_gpio_t3 as t3
        orig = t3.pin_conf
        t3.pin_conf = lambda **kw: conf_for(self.PINS)
        self.addCleanup(setattr, t3, 'pin_conf', orig)
        from poptGPIO import gpio_backend as gb
        real_state = getattr(gb.FakeBackend, 'pin_state', None)

        def pin_state(be, pin):
            base = dict(real_state(be, pin)) if real_state else {}
            if pin == RUNTIME_ALT:
                base['alt'] = 'a0 PWM0'
            return base
        from unittest.mock import patch
        p = patch.object(gb.FakeBackend, 'pin_state', pin_state, create=True)
        p.start()
        self.addCleanup(p.stop)
        super().setUp()

    def test_never_in_set_mask(self):
        lay = self.rg.layout()
        self.assertTrue(lay.set_mask & (1 << PLAIN), 'counter-check: BCM 17 released')
        for bus, pins in sorted(BUS.items()) + [('ALT at run time', (RUNTIME_ALT,))]:
            for p in pins:
                with self.subTest(bus=bus, pin=p):
                    self.assertFalse(lay.set_mask & (1 << p), f'BCM {p} ({bus}) switchable')

    def test_never_switched(self):
        before = list(self.hw.calls) if hasattr(self.hw, 'calls') else None
        for bus, pins in sorted(BUS.items()) + [('ALT at run time', (RUNTIME_ALT,))]:
            for p in pins:
                with self.subTest(bus=bus, pin=p):
                    res = self.rg.set_pins([(p, 1, 10)], 'MD1OPR', 'cli')
                    self.assertNotEqual(res[0][1], 0, f'BCM {p} ({bus}): DONE')
                    try:
                        self.rg.pulse(p, 500, 'MD1OPR', 'ui')
                    except Exception:       # noqa: a refusal by exception is fine
                        pass
        time.sleep(0.2)
        if before is not None:
            wrote = [c for c in self.hw.calls[len(before):] if c and c[0] == 'write' and c[1] != PLAIN]
            self.assertEqual(wrote, [], 'no write on a bus / ALT pin')
        self.assertEqual(self.rg.set_pins([(PLAIN, 1, 10)], 'MD1OPR', 'ui')[0][:2], (PLAIN, 0), 'counter-check')


if __name__ == '__main__':
    unittest.main()
