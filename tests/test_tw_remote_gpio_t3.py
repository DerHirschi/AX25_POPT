"""
Testwache PRIO 106 T3 (PRP_GPIO.md section 9, SECURITY>PRP-74 SOLL 3): the time is entered before the write. An
exception after the write in set_pins must not leave the pin without a running time: after the time the pin is
at REST anyway. The real poptGPIO_main with gpio_backend.FakeBackend (harness of test_automation_gpio_s1.MainTest),
poptGPIO.remote_gpio.RemoteGpio (entry by DIREWOLF>TESTWACHE-8). Counter-checks: without the fault the same set
and end; VALUE = REST ends a time at once.
"""
import cli  # noqa: F401
import importlib.util
import time
import unittest
from unittest.mock import MagicMock, patch

PIN = 17


def there():
    return importlib.util.find_spec('poptGPIO.remote_gpio') is not None


def pin_conf(**kw):
    from cfg.default_config import getNew_gpio_pin_cfg
    name, conf = getNew_gpio_pin_cfg(PIN)
    conf.update(dict(pin_dir_in=False, value=0, remote_read=True, remote_set=True, remote_max_s=600,
                     remote_pulse_ms=5000), **kw)
    return {name: conf}


@unittest.skipUnless(there(), 'poptGPIO.remote_gpio not built yet')
class T3(unittest.TestCase):
    def setUp(self):
        from poptGPIO import gpio_backend as gb
        from poptGPIO import poptGPIO_main as main_mod
        from poptGPIO.remote_gpio import RemoteGpio
        self.hw = gb.FakeBackend()
        cfg = MagicMock()
        cfg.get_gpio_cfg.return_value = pin_conf()
        for p in (patch.object(main_mod, 'POPT_CFG', cfg),
                  patch.object(main_mod, 'select_backend', return_value=(self.hw, 'backend=fake (tw)'))):
            p.start()
            self.addCleanup(p.stop)
        stub = MagicMock()
        self.gpio = main_mod.poptGPIO_main(stub)
        self.addCleanup(self.gpio.close_gpio_pins)
        self.t = [1000.0]
        self.gpio._worker._clock = lambda: self.t[0]
        pcfg = MagicMock()
        pcfg.get_port_CFGs.return_value = {}
        pcfg.get_automation_rules_cfg.return_value = {}
        pcfg.get_ext_process_cfg.return_value = []
        pcfg.get_gpio_cfg.return_value = pin_conf()
        self.rg = RemoteGpio(self.gpio, cfg=pcfg, dw_pins=lambda: set(), wall=lambda: self.t[0])

    def level_soon(self, want, wait=3.0):
        end = time.monotonic() + wait
        while time.monotonic() < end:
            if self.hw.level.get(PIN) == want:
                return True
            time.sleep(0.05)
        return self.hw.level.get(PIN) == want

    def run_time(self, fault):
        real = self.hw.write
        state = {'n': 0}

        def write(pin, level):
            out = real(pin, level)
            if fault and pin == PIN and level == 1 and state['n'] == 0:
                state['n'] += 1
                raise OSError('after the write')
            return out
        self.hw.write = write
        try:
            res = self.rg.set_pins([(PIN, 1, 2)], 'MD1OPR', 'ui')
        except Exception as ex:     # noqa: an exception may come out; the time must stay
            res = ex
        self.assertTrue(self.level_soon(1), ('the write happened', res, self.hw.level))
        self.t[0] += 3.0
        return res

    def test_exception_after_the_write_still_back_to_rest(self):
        self.run_time(fault=True)
        self.assertTrue(self.level_soon(0), f'pin left at 1 without a running time: {self.hw.level}')

    def test_counter_check_without_fault(self):
        res = self.run_time(fault=False)
        self.assertEqual([r[:2] for r in res], [(PIN, 0)], res)
        self.assertTrue(self.level_soon(0), self.hw.level)

    def test_value_rest_ends_the_time(self):
        self.rg.set_pins([(PIN, 1, 600)], 'MD1OPR', 'ui')
        self.assertTrue(self.level_soon(1))
        self.rg.set_pins([(PIN, 0, 0)], 'MD1OPR', 'ui')
        self.assertTrue(self.level_soon(0))
        self.t[0] += 700
        time.sleep(0.3)
        self.assertEqual(self.hw.level.get(PIN), 0)
        self.assertEqual(self.rg.state()[3], [], 'no running time left')


if __name__ == '__main__':
    unittest.main()
