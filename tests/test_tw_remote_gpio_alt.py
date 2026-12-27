"""
Testwache PRIO 106 (KOORDINATION decision 27.12., after the Security MUSS on 7818b7c9e): PRP_GPIO.md section 5
"never an ALT pin". The live ALT state decides:
- fixed: BCM 0/1 (ID EEPROM) are never released, never switched
- a pin the kernel shows in an ALT function (pin_state 'alt') is never released, never switched
- live state readable and plain GPIO: a usual bus pin (I2C 2, PCM 18, BCM 4) is an ordinary output - allowed
- live state NOT readable: fail closed, the usual bus pins 2/3, 7-11, 14/15, 18-21 are locked as well
- the 1-Wire pin of the onewire configuration is locked (remote_gpio.onewire_pins, patched: [] in Base, [4] in OneWire)
Checked where UI and CLI both get it from: layout().set_mask and set_pins / pulse of the GPIO side, even with
remote_set True in gpio_cfg. Counter-check BCM 17.
"""
import cli  # noqa: F401
import time
import unittest
from unittest.mock import patch

from tests.test_tw_remote_gpio_t3 import T3, there

FIXED = (0, 1)
USUAL_BUS = (2, 3, 7, 8, 9, 10, 11, 14, 15, 18, 19, 20, 21)
PLAIN = 17
LIVE_ALT = {12: 'a0 PWM0', 2: 'a0 SDA1'}
ONEWIRE_TARGET = 'poptGPIO.remote_gpio.onewire_pins'     # DIREWOLF>TESTWACHE-9: the 1-Wire pins of the station


def conf_for(pins, confirm=()):
    """ confirm: pins the sysop has taken despite an unknown live state at the core's computer
        (remote_gpio.confirm_unknown, DIREWOLF>TESTWACHE-10) """
    from cfg.default_config import getNew_gpio_pin_cfg
    out = {}
    for p in pins:
        name, c = getNew_gpio_pin_cfg(p)
        c.update(pin_dir_in=False, value=0, remote_read=True, remote_set=True, remote_max_s=600,
                 remote_pulse_ms=5000)
        if p in confirm:
            from poptGPIO.remote_gpio import confirm_unknown
            c = confirm_unknown(c)
        out[name] = c
    return out


def has_confirm():
    try:
        from poptGPIO.remote_gpio import confirm_unknown  # noqa: F401
        return True
    except ImportError:
        return False


class Base(T3):
    test_exception_after_the_write_still_back_to_rest = test_counter_check_without_fault = None
    test_value_rest_ends_the_time = None
    PINS = sorted(set(FIXED) | set(USUAL_BUS) | {4, 12, PLAIN})
    LIVE = 'gpio'           # 'gpio': plain, with LIVE_ALT; 'broken': pin_state raises
    CONFIRM = ()
    ONEWIRE = []            # shielded from the computer the test runs on (a Pi with a real 1-Wire bus on BCM 4)

    def setUp(self):
        import tests.test_tw_remote_gpio_t3 as t3
        orig = t3.pin_conf
        t3.pin_conf = lambda **kw: conf_for(self.PINS, self.CONFIRM)
        self.addCleanup(setattr, t3, 'pin_conf', orig)
        from poptGPIO import gpio_backend as gb
        live = self.LIVE
        import importlib.util as iu
        if iu.find_spec('poptGPIO.remote_gpio') is not None:
            import poptGPIO.remote_gpio as rgm
            if hasattr(rgm, 'onewire_pins'):
                ow = list(self.ONEWIRE)
                p = patch(ONEWIRE_TARGET, lambda cfg=None, **kw: list(ow))
                p.start()
                self.addCleanup(p.stop)

        def pin_state(be, pin):
            if live == 'broken':
                raise OSError('pinctrl not readable')
            return dict(alt=LIVE_ALT.get(pin), used_by=None)
        p = patch.object(gb.FakeBackend, 'pin_state', pin_state, create=True)
        p.start()
        self.addCleanup(p.stop)
        super().setUp()

    def switchable(self, pin):
        return bool(self.rg.layout().set_mask & (1 << pin))

    def switched(self, pin):
        res = self.rg.set_pins([(pin, 1, 10)], 'MD1OPR', 'cli')
        return res[0][1] == 0

    def assert_locked(self, pin, why):
        self.assertFalse(self.switchable(pin), f'BCM {pin} ({why}) in SET_MASK')
        n = len(self.hw.calls)
        self.assertFalse(self.switched(pin), f'BCM {pin} ({why}) switched')
        try:
            self.rg.pulse(pin, 500, 'MD1OPR', 'ui')
        except Exception:       # noqa: a refusal by exception is fine
            pass
        time.sleep(0.05)
        self.assertEqual([c for c in self.hw.calls[n:] if c[0] == 'write' and c[1] == pin], [], f'BCM {pin} written')

    def assert_free(self, pin, why):
        self.assertTrue(self.switchable(pin), f'BCM {pin} ({why}) should be switchable')
        self.assertTrue(self.switched(pin), f'BCM {pin} ({why}) should switch')


@unittest.skipUnless(there(), 'poptGPIO.remote_gpio not built yet')
class LiveReadable(Base):
    def test_fixed_never(self):
        for p in FIXED:
            with self.subTest(pin=p):
                self.assert_locked(p, 'ID EEPROM')

    def test_live_alt_never(self):
        for p, alt in sorted(LIVE_ALT.items()):
            with self.subTest(pin=p):
                self.assert_locked(p, f'live {alt}')

    def test_usual_bus_pin_as_plain_gpio_allowed(self):
        """ decision: PCM 18 (and I2C 3, BCM 4 without 1-Wire) live as GPIO = an ordinary output """
        for p in (18, 3, 4, 21):
            with self.subTest(pin=p):
                self.assert_free(p, 'live plain GPIO')

    def test_counter_check(self):
        self.assert_free(PLAIN, 'plain')


@unittest.skipUnless(there(), 'poptGPIO.remote_gpio not built yet')
class LiveNotReadable(Base):
    LIVE = 'broken'

    def test_usual_bus_pins_locked(self):
        for p in USUAL_BUS + FIXED:
            with self.subTest(pin=p):
                self.assert_locked(p, 'live not readable')

    def test_every_pin_locked(self):
        """ SECURITY-11 decision: an unknown live state locks every pin (reason 'unknown') """
        self.assert_locked(PLAIN, 'live not readable')
        self.assert_locked(12, 'live not readable')


@unittest.skipUnless(there() and has_confirm(), 'remote_gpio.confirm_unknown not built yet')
class LiveNotReadableConfirmed(Base):
    """ KOORDINATION 27.12.: the sysop's confirmation at the core's computer frees the pin, a usual bus pin too
        (there is no bus pin list any more); BCM 0/1, pins PoPT holds (1-Wire, DCD, DW, automation) and a readable
        live ALT stay locked """
    LIVE = 'broken'
    CONFIRM = (PLAIN, 18, 0, 4)
    ONEWIRE = [4]

    def test_confirmed_pins_free(self):
        for p in (PLAIN, 18):
            with self.subTest(pin=p):
                self.assert_free(p, 'confirmed at the core')

    def test_fixed_and_popt_pins_stay_locked(self):
        self.assert_locked(0, 'ID EEPROM')
        self.assert_locked(4, '1-Wire of PoPT')

    def test_unconfirmed_stays_locked(self):
        self.assert_locked(12, 'not confirmed')


class RemoteConfirmNever(unittest.TestCase):
    """ a confirmation from the net never counts (DEV-Core R72): gpio_cfg with taken_despite over cfg.set from the
        net is refused - the pin settings are local only """

    def test_net_cannot_confirm(self):
        from types import SimpleNamespace
        from core.ui_port import net_admin as na
        from core.ui_port.commands import COMMANDS
        value = conf_for([PLAIN], confirm=(PLAIN,)) if has_confirm() else \
            {f'pin_{PLAIN}': {'pin': PLAIN, 'taken_despite': ['unknown']}}
        why = na.refusal(COMMANDS['cfg.set'], 'net', 'admin', {'area': 'gpio_cfg', 'value': value},
                         SimpleNamespace(account='MD5ADM'))
        self.assertTrue(why, 'cfg.set gpio_cfg from the net must be refused')


@unittest.skipUnless(there() and has_confirm(), 'remote_gpio.confirm_unknown not built yet')
class LiveAltDespiteConfirm(Base):
    """ a readable ALT state locks despite the 'unknown' note """
    CONFIRM = (12,)

    def test_live_alt_wins(self):
        self.assert_locked(12, 'live a0 PWM0 although confirmed')


@unittest.skipUnless(there(), 'poptGPIO.remote_gpio not built yet')
class OneWire(Base):
    ONEWIRE = [4]

    def test_onewire_pin_locked(self):
        self.assert_locked(4, '1-Wire configured')


if __name__ == '__main__':
    unittest.main()
