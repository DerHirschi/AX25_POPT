import cli  # noqa: F401  (import order: avoids circular imports)
"""
DEV-Automation: pin check before PoPT takes a GPIO pin (I²C/SPI/UART/HAT EEPROM, ALT function,
held by the kernel or another program). Found live: the kernel reports the I²C pins 2/3 as free.
"""
import os
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from cfg.default_config import getNew_gpio_pin_cfg
from cfg.string_tab_automation import STR_TABLE_AUTOMATION
from fnc.str_fnc import get_strTab
from poptGPIO import gpio_backend as gb
from poptGPIO import gpio_ioctl as gi
from poptGPIO import pin_check as pc
from poptGPIO import poptGPIO_main as main_mod
from test_automation_gpio_s2 import FakeKernel


class WarningsTest(unittest.TestCase):
    def test_bus_pins(self):
        self.assertEqual(pc.pin_warnings(2), [('bus', 'I²C1 SDA')])
        self.assertEqual(pc.pin_warnings(14), [('bus', 'UART TXD')])
        self.assertEqual([p for p in range(28) if pc.pin_warnings(p)], [0, 1, 2, 3, 7, 8, 9, 10, 11, 14, 15])

    def test_free_pin(self):
        self.assertEqual(pc.pin_warnings(17, dict(alt=None, used_by=None)), [])

    def test_live_state(self):
        self.assertEqual(pc.pin_warnings(3, dict(alt='a0 SCL1')), [('bus', 'I²C1 SCL'), ('alt', 'a0 SCL1')])
        self.assertEqual(pc.pin_warnings(4, dict(used_by='onewire@0')), [('busy', 'onewire@0')])
        self.assertEqual(pc.pin_warnings(17, dict(used_by='popt')), [])        # PoPT itself


class PinctrlAltTest(unittest.TestCase):
    def _alt(self, out, pin=2, which='/usr/bin/pinctrl'):
        run = MagicMock(return_value=MagicMock(stdout=out))
        with patch.object(pc.shutil, 'which', return_value=which):
            return pc.pinctrl_alt(pin, run=run), run

    def test_alt_function(self):           # real output on a Pi 4 with I²C on
        alt, run = self._alt(' 2: a0    pu | hi // GPIO2 = SDA1\n')
        self.assertEqual(alt, 'a0 SDA1')
        self.assertEqual(run.call_args[0][0], ['pinctrl', 'get', '2'])
        self.assertNotIn('shell', run.call_args[1])

    def test_plain_gpio(self):
        self.assertIsNone(self._alt('17: ip    pd | lo // GPIO17 = input\n', pin=17)[0])
        self.assertIsNone(self._alt('17: op -- pd | hi // GPIO17 = output\n', pin=17)[0])

    def test_no_tool_or_error(self):
        self.assertIsNone(self._alt(' 2: a0 pu | hi // GPIO2 = SDA1\n', which=None)[0])
        self.assertIsNone(self._alt('', pin=2)[0])
        self.assertIsNone(self._alt(' 3: a0 pu | hi // GPIO3 = SCL1\n', pin=2)[0])     # other pin
        with patch.object(pc.shutil, 'which', return_value='/usr/bin/pinctrl'):
            self.assertIsNone(pc.pinctrl_alt(2, run=MagicMock(side_effect=subprocess.TimeoutExpired('x', 2))))


class BackendStateTest(unittest.TestCase):
    def setUp(self):
        p = patch.object(gb, 'pinctrl_alt', return_value=None)
        p.start()
        self.addCleanup(p.stop)

    def test_ioctl_busy_with_holder(self):
        k = FakeKernel({'/dev/gpiochip0': 'pinctrl-bcm2711'}, busy={4: 'onewire@0'})
        be = gi.IoctlBackend(chip=('/dev/gpiochip0', 'pinctrl-bcm2711'),
                             opener=k.opener, ioctl=k.ioctl, closer=k.closer)
        self.assertEqual(be.pin_state(4), dict(alt=None, used_by='onewire@0'))
        self.assertEqual(be.pin_state(17), dict(alt=None, used_by=None))
        be.setup(17, False, False)
        self.assertEqual(be.pin_state(17)['used_by'], None)                    # own line
        self.assertNotIn(4, k.levels)                                           # nothing requested

    def test_sysfs_export_by_others(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        os.makedirs(os.path.join(tmp.name, 'gpio529'))
        be = gb.SysfsBackend(path=tmp.name, chip=(512, 'pinctrl-bcm2711'))
        self.assertEqual(be.pin_state(17)['used_by'], 'sysfs export')
        self.assertIsNone(be.pin_state(22)['used_by'])

    def test_alt_from_pinctrl(self):
        with patch.object(gb, 'pinctrl_alt', return_value='a0 SDA1'):
            self.assertEqual(gb.FakeBackend().pin_state(2)['alt'], 'a0 SDA1')


class MainCheckTest(unittest.TestCase):
    def test_check_pin_in_hardware_thread(self):
        be = gb.FakeBackend()
        seen = []

        def state(pin):
            import threading
            seen.append(threading.current_thread().name)
            return dict(alt='a0 SDA1' if pin == 2 else None, used_by=None)
        be.pin_state = state
        cfg = MagicMock()
        cfg.get_gpio_cfg.return_value = dict([getNew_gpio_pin_cfg(17)])
        with patch.object(main_mod, 'POPT_CFG', cfg), \
                patch.object(main_mod, 'select_backend', return_value=(be, 'backend=fake')):
            gpio = main_mod.poptGPIO_main(MagicMock())
            self.addCleanup(gpio.close_gpio_pins)
            self.assertEqual(gpio.check_pin(2), [('bus', 'I²C1 SDA'), ('alt', 'a0 SDA1')])
            self.assertEqual(gpio.check_pin(22), [])
        self.assertEqual(seen, ['poptGPIO_hw', 'poptGPIO_hw'])


class TextTest(unittest.TestCase):
    def test_all_languages_and_placeholders(self):
        for key, row in STR_TABLE_AUTOMATION.items():
            self.assertEqual(len(row), 11, key)
            for field in ('{pin}', '{name}', '{func}', '{holder}'):
                if field in row[1]:
                    self.assertTrue(all(field in text for text in row), (key, field))

    def test_warning_text(self):
        get = lambda k: get_strTab(k, 0)        # noqa: E731  DE
        text = pc.warning_text(2, [('bus', 'I²C1 SDA'), ('alt', 'a0 SDA1')], get)
        self.assertEqual(text.splitlines()[:3], ['Pin 2 ist möglicherweise schon in Gebrauch:',
                                                 '  • reserviert für I²C1 SDA',
                                                 '  • steht gerade auf Funktion a0 SDA1'])
        self.assertTrue(text.endswith('Trotzdem übernehmen?'))
        text = pc.warning_text(4, [('busy', 'onewire@0')], lambda k: get_strTab(k, 1))
        self.assertIn('held by onewire@0', text)


class PinWindowTest(unittest.TestCase):
    """ the question comes BEFORE init_pin; "No" takes nothing. R56: the check is the core's gpio.check_pin (slow,
    its answer comes later: tests/settings_fake.answer_jobs), the pin is set up with gpio.init_pin """

    def _win(self, warnings, check=True):
        import poptGPIO.gpio_ui_port  # noqa: F401  (registers gpio.*)
        from gui.settings.guiGPIO_PinSetup import GPIO_pinSetup
        from settings_fake import settings_owner
        gpio = SimpleNamespace(init_pin=MagicMock(return_value=True))
        if check:
            gpio.check_pin = lambda pin: list(warnings)
        self.owner = settings_owner(get_GPIO=lambda: gpio)
        win = MagicMock()
        win._root_win = self.owner
        win._getTabStr = lambda k: get_strTab(k, 1)
        win._checked = lambda *a: GPIO_pinSetup._checked(win, *a)
        win._confirm_pin = lambda pin, warn: GPIO_pinSetup._confirm_pin(win, pin, warn)
        return GPIO_pinSetup, win

    def test_no_warning_no_question(self):
        cls, win = self._win([])
        with patch('gui.settings.guiGPIO_PinSetup.messagebox.askyesno') as ask:
            self.assertTrue(cls._confirm_pin(win, 17, []))
        ask.assert_not_called()

    def test_answer_decides(self):
        cls, win = self._win([('bus', 'I²C1 SDA')])
        for answer in (False, True):
            with patch('gui.settings.guiGPIO_PinSetup.messagebox.askyesno', return_value=answer) as ask:
                self.assertEqual(cls._confirm_pin(win, 2, [('bus', 'I²C1 SDA')]), answer)
            self.assertIn('reserved for I²C1 SDA', ask.call_args[0][1])
            self.assertEqual(ask.call_args[1]['default'], 'no')

    def test_new_pin_not_taken_on_no(self):
        from settings_fake import answer_jobs
        cls, win = self._win([('bus', 'I²C1 SDA')])
        win._pin_id_var.get.return_value = '2'
        win._gpio_cfg = {}
        with patch('gui.settings.guiGPIO_PinSetup.messagebox.askyesno', return_value=False):
            cls.setup_pin_btn(win)
            self.assertEqual(self.owner.ui_client.queries, [('gpio.check_pin', {'pin': 2})])
            answer_jobs(self.owner)
        win._setup_pin.assert_not_called()
        with patch('gui.settings.guiGPIO_PinSetup.messagebox.askyesno', return_value=True):
            cls.setup_pin_btn(win)
            answer_jobs(self.owner)
        win._setup_pin.assert_called_once()

    def test_gpio_part_without_check(self):
        """ an old GPIO part without check_pin: nothing speaks against the pin, no question """
        from settings_fake import answer_jobs
        cls, win = self._win([], check=False)
        win._pin_id_var.get.return_value = '2'
        win._gpio_cfg = {}
        with patch('gui.settings.guiGPIO_PinSetup.messagebox.askyesno') as ask:
            cls.setup_pin_btn(win)
            answer_jobs(self.owner)
        ask.assert_not_called()
        win._setup_pin.assert_called_once()

    def test_pin_set_up_by_the_core(self):
        """ _setup_pin sends gpio.init_pin; the labels follow the answer (refused: reset) """
        from settings_fake import answer_jobs
        cls, win = self._win([])
        cls._setup_pin(win, {'pin': 17})
        self.assertEqual(self.owner.ui_client.calls, [('gpio.init_pin', {'pin_conf': {'pin': 17}})])
        win._pin_set_up = lambda *a: cls._pin_set_up(win, *a)
        answer_jobs(self.owner)
        win._update_lable_fm_cfg.assert_called_once_with({'pin': 17})
        cls._pin_set_up(win, {'pin': 17}, False, 'pin 17: not set up')     # counter-check
        win._reset_pin_lable.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
