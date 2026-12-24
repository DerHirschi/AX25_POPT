import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
R56 (KOORDINATION>CONFIG-76): facade area gpio (poptGPIO/gpio_ui_port.py) - what the GPIO settings page and the pin
setup window read from the running GPIO part and have it do. Fake GPIO and automation, no hardware, no Tk.
Inventions only (BCM pins 17/27).
"""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import poptGPIO.gpio_ui_port  # noqa: F401  (registers gpio.*)
from cfg.popt_config import POPT_CFG
from core.ui_port import COMMANDS, QUERIES, CommandRefused, LocalClient, NetSession, QueryRefused
from core.ui_port.jobs import JobFailed
from test_ui_port_s2_facade import fake_core
from ui_port_area_check import AreaContract

GPIO_CFG = {'pin_17': {'pin': 17, 'pin_dir_in': False}, 'pin_27': {'pin': 27, 'pin_dir_in': True},
            'pin_x': {'pin': 0}, 'other': {}}


class FakeGpio:
    def __init__(self):
        self.calls = []

    @staticmethod
    def get_pin_level(pin):
        return {17: 1}.get(pin)

    @staticmethod
    def get_backend_info():
        return 'fake backend'

    @staticmethod
    def get_pin_val(pin_id):
        if pin_id != 17:
            raise IOError('not set up')
        return True

    @staticmethod
    def check_pin(pin):
        return [('bus', 'I2C1')] if pin == 2 else []

    def init_pin(self, pin_conf):
        self.calls.append(('init', pin_conf['pin']))
        return pin_conf['pin'] != 27

    def reinit_gpio(self):
        self.calls.append('reinit')
        return True


def _core(gpio, errors=None):
    core = fake_core()
    core.get_GPIO = lambda: gpio
    core.get_automation = lambda: SimpleNamespace(gpio_errors=lambda: errors or {})
    return core


class TestGpioUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'poptGPIO.gpio_ui_port'
    AREA = 'gpio'
    SAMPLE_ARGS = {'pin': 17}

    def make_core(self):
        return _core(FakeGpio())


class GpioTest(unittest.TestCase):
    def setUp(self):
        p = patch.object(POPT_CFG, 'get_gpio_cfg', return_value=GPIO_CFG)
        p.start()
        self.addCleanup(p.stop)
        self.gpio = FakeGpio()

    def test_state(self):
        got = QUERIES['gpio.state'].fnc(_core(self.gpio, {27: 'read'}))
        self.assertEqual(got, {'device': True, 'backend': 'fake backend', 'levels': {17: True, 27: None},
                               'errors': {27: 'read'}})

    def test_state_without_device(self):
        """ counter-check: no GPIO device - nothing read, errors of the rule core still there """
        got = QUERIES['gpio.state'].fnc(_core(None, {17: 'write'}))
        self.assertEqual(got, {'device': False, 'backend': '', 'levels': {}, 'errors': {17: 'write'}})

    def test_broken_automation(self):
        core = _core(self.gpio)
        core.get_automation = lambda: SimpleNamespace(gpio_errors=lambda: 1 / 0)
        self.assertEqual(QUERIES['gpio.state'].fnc(core)['errors'], {})

    def test_pin_val_and_check(self):
        core = _core(self.gpio)
        self.assertTrue(QUERIES['gpio.pin_val'].fnc(core, pin=17))
        self.assertIsNone(QUERIES['gpio.pin_val'].fnc(core, pin=27))           # not set up
        self.assertEqual(QUERIES['gpio.check_pin'].fnc(core, pin=2), [['bus', 'I2C1']])
        self.assertEqual(QUERIES['gpio.check_pin'].fnc(_core(None), pin=2), [])
        with self.assertRaises(ValueError):
            QUERIES['gpio.pin_val'].fnc(core, pin=0)

    def test_init_and_reinit(self):
        core = _core(self.gpio)
        COMMANDS['gpio.init_pin'].fnc(core, pin_conf={'pin': 17})
        with self.assertRaises(JobFailed):
            COMMANDS['gpio.init_pin'].fnc(core, pin_conf={'pin': 27})          # refused by the hardware thread
        with self.assertRaises(ValueError):
            COMMANDS['gpio.init_pin'].fnc(core, pin_conf={'pin': 0})
        COMMANDS['gpio.reinit'].fnc(core)
        self.assertEqual(self.gpio.calls, [('init', 17), ('init', 27), 'reinit'])
        with self.assertRaises(JobFailed):
            COMMANDS['gpio.reinit'].fnc(_core(None))

    def test_admin_local_slow(self):
        self.assertTrue(QUERIES['gpio.check_pin'].slow)
        self.assertTrue(COMMANDS['gpio.init_pin'].slow)
        core = _core(self.gpio)
        self.addCleanup(core.ui_jobs.stop, 2.0)
        op = LocalClient(core, role='operator')
        with self.assertRaises(QueryRefused):
            op.query('gpio.state')
        with self.assertRaises(CommandRefused):
            op.call('gpio.reinit')
        net = NetSession(core, 'admin')
        with self.assertRaises(QueryRefused):
            net.query('gpio.state')
        with self.assertRaises(CommandRefused):
            net.call('gpio.init_pin', pin_conf={'pin': 17})


if __name__ == '__main__':
    unittest.main()
