"""
R72 Fund 3 (KOORDINATION 27.12.): poptGPIO/pinctl_fnc - an ALT pin is a state of its own, not an ERROR; pinctrl
runs without a shell (fixed argument list, timeout). A fake process only: no pinctrl, no pin is touched.
"""
import subprocess
import unittest
from unittest import mock

from poptGPIO import pinctl_fnc as pf
from tests.log_assert import assert_no_logs


class Proc:
    def __init__(self, out, code=0):
        self.stdout, self.returncode = out, code


class PinctlFnc(unittest.TestCase):
    def setUp(self):
        self.calls, self.answer = [], {}
        p = mock.patch.object(pf.shutil, 'which', lambda name: '/usr/bin/pinctrl')
        p.start()
        self.addCleanup(p.stop)

        def run(args, **kw):
            self.calls.append((args, kw))
            if 'shell' in kw:
                raise AssertionError('no shell')
            out = self.answer.get(tuple(args[1:]))
            if isinstance(out, Exception):
                raise out
            return Proc(out or '', 0 if out is not None else 1)
        p = mock.patch.object(pf.subprocess, 'run', run)
        p.start()
        self.addCleanup(p.stop)

    def test_parse(self):
        self.assertEqual(pf.parse_pin_info(17, '17: op dh pn | hi // GPIO17 = output'), (True, 'out', 'pn'))
        self.assertEqual(pf.parse_pin_info(4, ' 4: ip    pu | lo // GPIO4 = input'), (False, 'in', 'pu'))
        self.assertEqual(pf.parse_pin_info(2, '2: a0    pu | hi // GPIO2 = SDA1'), (True, 'alt', 'pu'))
        self.assertEqual(pf.parse_pin_info(9, '9: no    pd | lo // GPIO9 = none'), (False, 'none', 'pd'))
        for text in ('3: a0 pu | hi // GPIO3 = SCL1', '17: zz pn | hi', '17: op dh pn', '', 'junk'):
            with self.subTest(text=text):
                self.assertIsNone(pf.parse_pin_info(17, text))

    def test_alt_pin_is_no_error(self):
        self.answer[('get', '2')] = '2: a0    pu | hi // GPIO2 = SDA1'
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.assertEqual(pf.get_pinctrl_pin_info(2), (True, 'alt', 'pu'))
            self.assertIs(pf.get_pinctrl_val(2), True)
            self.assertEqual(pf.get_pinctrl_dir(2), 'alt')
        self.assertFalse(pf.set_pinctrl_val(2, False))               # never a write on an ALT pin
        self.assertEqual([c[0] for c in self.calls], [['pinctrl', 'get', '2']] * 4)

    def test_no_shell_and_timeout(self):
        self.answer[('get', '0')] = '0: ip pu | hi // ID_SDA'
        self.assertTrue(pf.is_pinctrl_device())
        args, kw = self.calls[-1]
        self.assertEqual(args, ['pinctrl', 'get', '0'])
        self.assertNotIn('shell', kw)
        self.assertEqual(kw.get('timeout'), pf.TIMEOUT_S)
        self.answer[('get', '0')] = subprocess.TimeoutExpired('pinctrl', 2)
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertFalse(pf.is_pinctrl_device())
        for bad in ('2; reboot', -1, 64, None):
            with self.subTest(pin=bad):
                n = len(self.calls)
                self.assertIsNone(pf.get_pinctrl_pin_info(bad))
                self.assertEqual(len(self.calls), n)              # never reaches a process

    def test_without_pinctrl(self):
        with mock.patch.object(pf.shutil, 'which', lambda name: None):
            self.assertFalse(pf.is_pinctrl_device())
            self.assertIsNone(pf.get_pinctrl_val(17))
        self.assertEqual(self.calls, [])

    def test_unreadable_answer_logged_as_warning(self):
        self.answer[('get', '17')] = '17: zz | hi'
        with self.assertLogs('PoPT', 'WARNING') as cm:
            self.assertIsNone(pf.get_pinctrl_val(17))
        self.assertFalse([r for r in cm.records if r.levelname == 'ERROR'])


if __name__ == '__main__':
    unittest.main()
