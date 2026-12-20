import cli  # noqa: F401  (import order: avoids circular imports)
"""
DEV-Automation S0: GPIO fixes without hardware (fake pinctrl/sysfs).

G2  the GPIO task queue holds at most one task per pin
G3  an IOError of the pin access is logged (no TypeError from str + exception)
G4  sysfs chip base != 0 (kernel >= 6.6) is detected and logged
G5  outputs go back to their rest value when the GPIO is closed
"""
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from cfg.default_config import getNew_gpio_pin_cfg
from cfg.logger_config import logger
from poptGPIO import gpio_fnc
from poptGPIO import poptGPIO_main as main_mod
from poptGPIO.poptGPIO_fnc import GPIO_ConnAlarmOUT


class FakePins:
    """ pinctrl stand-in: hardware levels per BCM pin, direction per pin """

    def __init__(self):
        self.level = {}
        self.dir_in = {}

    def set_dir(self, gpio, gpio_dir_in):
        self.dir_in[gpio] = bool(gpio_dir_in)
        return True

    def set_val(self, gpio, value):
        if self.dir_in.get(gpio, True):
            return False
        self.level[gpio] = bool(value)
        return True

    def get_val(self, gpio):
        return self.level.get(gpio, False)


def pin(n, **kw):
    _name, cfg = getNew_gpio_pin_cfg(n)
    cfg.update(kw)
    return cfg


def gpio_conf(*pins):
    return {f"pin_{p['pin']}": p for p in pins}


class PortHandlerStub:
    def __init__(self, connections=None):
        self.api = MagicMock()
        self.api.get_dxAlarm.return_value = False
        self._conns = connections or {}

    def get_all_connections(self):
        return self._conns


class GpioTestBase(unittest.TestCase):
    """ poptGPIO_main on the pinctrl path, all hardware access goes to FakePins """

    def make_gpio(self, conf, port_handler=None):
        self.hw = FakePins()
        cfg = MagicMock()
        cfg.get_gpio_cfg.return_value = conf
        patches = [
            patch.object(main_mod, 'POPT_CFG', cfg),
            patch.object(main_mod, 'is_pinctrl_device', return_value=True),
            patch.object(main_mod, 'is_gpio_device', return_value=False),
            patch.object(main_mod, 'set_pinctrl_dir', side_effect=self.hw.set_dir),
            patch.object(main_mod, 'set_pinctrl_val', side_effect=lambda gpio, value: self.hw.set_val(gpio, value)),
            patch.object(main_mod, 'get_pinctrl_val', side_effect=self.hw.get_val),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        return main_mod.poptGPIO_main(port_handler or PortHandlerStub())


class QueueBoundTest(GpioTestBase):
    """ G2 """

    def test_queue_holds_one_task_per_pin(self):
        conf = gpio_conf(*[pin(n, task_name='conn_alarm', task_timer=0) for n in (5, 6, 12, 13, 16)])
        gpio = self.make_gpio(conf)
        for _ in range(20):            # 10 s of 0.5 s ticks, nothing drained (overloaded core loop)
            gpio.gpio_tasker()
        self.assertEqual(len(gpio._gpio_task_q), 5)
        self.assertEqual(sorted(name for name, _t in gpio._gpio_task_q),
                         sorted(conf.keys()))

    def test_drain_and_refill(self):
        conf = gpio_conf(pin(5, task_name='conn_alarm', task_timer=0), pin(6, task_name='conn_alarm', task_timer=0))
        gpio = self.make_gpio(conf)
        gpio.gpio_tasker()
        self.assertTrue(gpio.gpio_tasker_q())
        self.assertEqual(len(gpio._gpio_task_q), 1)
        gpio.gpio_tasker()              # pin 5 queued again, pin 6 still pending
        self.assertEqual(len(gpio._gpio_task_q), 2)
        self.assertTrue(gpio.gpio_tasker_q())
        self.assertTrue(gpio.gpio_tasker_q())
        self.assertFalse(gpio.gpio_tasker_q())

    def test_task_still_runs(self):
        """ the queued task still drives the pin: a connection switches the alarm output on """
        conf = gpio_conf(pin(5, task_name='conn_alarm', task_timer=0, blink=0, hold_timer=None))
        gpio = self.make_gpio(conf, PortHandlerStub(connections={1: object()}))
        self.assertFalse(self.hw.level[5])
        gpio.gpio_tasker()
        gpio.gpio_tasker_q()
        self.assertTrue(self.hw.level[5])

    def test_reinit_clears_queue(self):
        conf = gpio_conf(pin(5, task_name='conn_alarm', task_timer=0))
        gpio = self.make_gpio(conf)
        gpio.gpio_tasker()
        gpio.reinit_gpio()
        self.assertEqual(gpio._gpio_task_q, [])
        gpio.gpio_tasker()
        self.assertEqual(len(gpio._gpio_task_q), 1)


class LogErrorTest(unittest.TestCase):
    """ G3: IOError of the pin access is logged, the function stops (no TypeError) """

    def _gpio(self, get_exc=None, set_exc=None):
        gpio = MagicMock()
        gpio.get_gpioPH.return_value = PortHandlerStub(connections={1: object()})
        gpio.set_pin_val.side_effect = set_exc
        gpio.get_pin_val.side_effect = get_exc
        return gpio

    def test_set_ioerror_logged(self):
        gpio = self._gpio(set_exc=IOError('pin_5 not in Config'))
        with self.assertLogs(logger, level='ERROR') as logs:
            fnc = GPIO_ConnAlarmOUT(gpio=gpio, pin_cfg=pin(5))
        self.assertTrue(fnc.gpioFNC_get_e_state())
        self.assertTrue(any('pin_5 not in Config' in line for line in logs.output))

    def test_get_ioerror_logged(self):
        gpio = self._gpio(get_exc=IOError('read failed'))
        gpio.set_pin_val.return_value = True
        gpio.set_pin_val.side_effect = None
        fnc = GPIO_ConnAlarmOUT(gpio=gpio, pin_cfg=pin(5, task_timer=0))
        with self.assertLogs(logger, level='ERROR') as logs:
            fnc.gpioFNC_tasker()
        self.assertTrue(fnc.gpioFNC_get_e_state())
        self.assertTrue(any('read failed' in line for line in logs.output))


class ResetOnCloseTest(GpioTestBase):
    """ G5 """

    def test_outputs_back_to_rest_value(self):
        conf = gpio_conf(
            pin(5, value=False),                         # alarm output, active high
            pin(6, value=False, polarity_high=0),        # active low: rest = hardware high
            pin(12, value=True),                         # rest value on
            pin(13, value=False, reset_on_close=False),  # keeps its state
            pin(16, value=None),                         # no rest value
            pin(20, pin_dir_in=True),                    # input: untouched
        )
        gpio = self.make_gpio(conf)
        for n in (5, 6, 13, 16):
            gpio.set_pin_val(n, True)
        gpio.set_pin_val(12, False)
        hw_before = dict(self.hw.level)
        self.assertTrue(gpio.close_gpio_pins())
        self.assertFalse(self.hw.level[5])
        self.assertTrue(self.hw.level[6])
        self.assertTrue(self.hw.level[12])
        self.assertEqual(self.hw.level[13], hw_before[13])
        self.assertEqual(self.hw.level[16], hw_before[16])
        self.assertNotIn(20, self.hw.level)

    def _pin_without_value(self, n, **kw):
        cfg = pin(n, **kw)
        del cfg['value']            # older configs: key missing
        return cfg

    def test_missing_value_same_default_at_init_and_close(self):
        """ Review R17: without 'value' init and rest value must be the same (no switch on exit) """
        conf = gpio_conf(self._pin_without_value(5),
                         self._pin_without_value(6, polarity_high=0),
                         self._pin_without_value(12, task_name='conn_alarm', task_timer=0))
        gpio = self.make_gpio(conf)
        after_init = {n: self.hw.level[n] for n in (5, 6, 12)}
        self.assertEqual(after_init, {5: False, 6: True, 12: False})     # logical off, polarity applied
        gpio.close_gpio_pins()
        self.assertEqual({n: self.hw.level[n] for n in (5, 6, 12)}, after_init)

    def test_default_matches_default_config(self):
        from poptGPIO.poptGPIO_fnc import PIN_VALUE_DEFAULT
        self.assertEqual(pin(5)['value'], PIN_VALUE_DEFAULT)

    def test_close_stops_tasks(self):
        conf = gpio_conf(pin(5, task_name='conn_alarm', task_timer=0))
        gpio = self.make_gpio(conf, PortHandlerStub(connections={1: object()}))
        gpio.gpio_tasker()
        gpio.close_gpio_pins()
        self.assertFalse(gpio.gpio_tasker_q())     # no alarm task switches the pin on again
        self.assertFalse(self.hw.level[5])


class SysfsBaseTest(unittest.TestCase):
    """ G4 """

    def _sysfs(self, chips):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name, base in chips.items():
            os.makedirs(os.path.join(tmp.name, name))
            with open(os.path.join(tmp.name, name, 'base'), 'w') as file:
                file.write(f"{base}\n")
        os.makedirs(os.path.join(tmp.name, 'gpio17'))      # an exported line, no chip
        for p in (patch.object(gpio_fnc, 'GPIO_PATH', tmp.name),
                  patch.object(gpio_fnc, 'is_linux', return_value=True)):
            p.start()
            self.addCleanup(p.stop)

    def test_new_kernel_base(self):
        self._sysfs({'gpiochip512': 512, 'gpiochip570': 570})
        self.assertEqual(gpio_fnc.get_sysfs_gpio_base(), 512)

    def test_old_kernel_base(self):
        self._sysfs({'gpiochip0': 0, 'gpiochip100': 100})
        self.assertEqual(gpio_fnc.get_sysfs_gpio_base(), 0)

    def test_no_chips(self):
        self._sysfs({})
        self.assertEqual(gpio_fnc.get_sysfs_gpio_base(), 0)

    def test_no_sysfs(self):
        with patch.object(gpio_fnc, 'is_linux', return_value=False):
            self.assertEqual(gpio_fnc.get_sysfs_gpio_base(), 0)

    def test_warning_on_sysfs_path(self):
        cfg = MagicMock()
        cfg.get_gpio_cfg.return_value = {}
        with patch.object(main_mod, 'POPT_CFG', cfg), \
                patch.object(main_mod, 'is_pinctrl_device', return_value=False), \
                patch.object(main_mod, 'is_gpio_device', return_value=True), \
                patch.object(main_mod, 'get_sysfs_gpio_base', return_value=512):
            with self.assertLogs(logger, level='WARNING') as logs:
                main_mod.poptGPIO_main(PortHandlerStub())
        self.assertTrue(any('base is 512' in line for line in logs.output))

    def test_no_warning_with_pinctrl(self):
        cfg = MagicMock()
        cfg.get_gpio_cfg.return_value = {}
        base = MagicMock(return_value=512)
        with patch.object(main_mod, 'POPT_CFG', cfg), \
                patch.object(main_mod, 'is_pinctrl_device', return_value=True), \
                patch.object(main_mod, 'get_sysfs_gpio_base', base):
            main_mod.poptGPIO_main(PortHandlerStub())
        base.assert_not_called()


if __name__ == '__main__':
    unittest.main()
