"""
R73 RE-DOLLAR (Testwache RE_MATCH_DOLLAR_R72, poptGPIO part): the patterns end with \\Z or use fullmatch, not '$'
- a '$' lets one closing '\\n' through. The readers strip the line end first, so pinctrl answers, the debugfs
pinmux, config.txt lines and pin texts with '\\n' are still read (counter-checks per pattern). A fake process
and temp files only: no pinctrl, no pin is touched.
"""
import os
import re
import tempfile
import unittest
from unittest import mock

from poptGPIO import edge_service as es
from poptGPIO import pin_check as pc
from poptGPIO import pinctl_fnc as pf
from poptGPIO import remote_gpio as rg

PINCTRL = '2: a0    pu | hi // GPIO2 = SDA1'


class Proc:
    def __init__(self, out):
        self.stdout, self.returncode = out, 0


class GpioPatterns(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(pc.shutil, 'which', lambda name: '/usr/bin/' + name)     # the fake process answers
        p.start()
        self.addCleanup(p.stop)

    def test_compiled_patterns_end_with_z(self):
        for rx, line in ((es._PIN_TEXT, 'GPIO 17'), (es._CHIP_OFFSET, 'gpiochip0 17'), (pc._PINCTRL_FUNC, PINCTRL),
                         (pc._PINMUX, 'pin 17 (GPIO17): device x function gpio_in group gpio17')):
            with self.subTest(pattern=rx.pattern):
                self.assertIsNotNone(rx.match(line))
                self.assertIsNone(rx.match(line + '\n'))
                self.assertFalse(rx.pattern.endswith('$'))

    def test_texts_with_line_end_still_read(self):
        for end in ('', '\n', '\r\n'):
            with self.subTest(end=repr(end)):
                self.assertEqual(es.norm_pin('BCM 17' + end), 17)
                self.assertEqual(es.line_key('gpiochip0 17' + end)[1], 17)
                self.assertEqual(pc.pinctrl_func(2, run=lambda *a, **k: Proc(PINCTRL + end)), (True, 'a0 SDA1'))

    def test_alt_function_names(self):
        """ 'a0'..'a9' only: 'a0\\n' or 'a01' is no ALT function (pin_check and pinctl_fnc) """
        self.assertEqual(pc.pinctrl_func(4, run=lambda *a, **k: Proc('4: a3 pn | lo // GPIO4 = x')), (True, 'a3 x'))
        self.assertEqual(pc.pinctrl_func(4, run=lambda *a, **k: Proc('4: a33 pn | lo // GPIO4 = x')), (False, None))
        self.assertEqual(pf.parse_pin_info(2, '2: a0 pu | hi'), (True, 'alt', 'pu'))
        self.assertIsNone(pf.parse_pin_info(2, '2: a01 pu | hi'))
        self.assertIsNone(re.fullmatch(r'a\d', 'a0\n'))

    def test_debugfs_and_config_lines(self):
        with tempfile.TemporaryDirectory() as d:
            mux = os.path.join(d, 'pinmux-pins')
            with open(mux, 'w', encoding='utf-8', newline='') as f:
                f.write('pin 18 (GPIO18): fe20c000.pwm (GPIO UNCLAIMED) function pwm group pwm0\r\n')
            self.assertEqual(pc.debugfs_func(18, pattern=mux), (True, 'pwm'))
            cfg = os.path.join(d, 'config.txt')
            with open(cfg, 'w', encoding='utf-8', newline='') as f:
                f.write('[all]\r\ndtoverlay=w1-gpio,gpiopin=17\r\ndtoverlay=w1-gpio\n')
            self.assertEqual(rg._boot_onewire(boot_configs=(cfg,)), [17, rg.W1_DEFAULT_PIN])


if __name__ == '__main__':
    unittest.main()
