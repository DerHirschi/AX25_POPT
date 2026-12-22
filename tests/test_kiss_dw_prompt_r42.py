"""
R42 U2c long run (tests/soak/kiss_direwolf_longrun.py), finding F1: a KISS TCP port with the TNC init string on
(parm_kiss_send_init, Kiss default; ports made before U2c keep it) gets Dire Wolf's command prompt back on every
connect ('\\r\\ncmd:\\r\\ncmd:'). It came as WARNING 'no KISS frame ... wrong device?' after each Dire Wolf restart.
The prompt alone is known and harmless: DEBUG. Any other text stays a WARNING (U2c B2).
The second class uses a real Dire Wolf (skipped without it), loopback only, nothing on air.
"""
import logging
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_l2 import ax25Kiss as kiss_mod
from ax25.ax25_l2.ax25Kiss import Kiss, is_text_prompt
from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports.ax25Port_KISS import KissTCP
from tests.direwolf_live import DireWolfLive, HAS_DIREWOLF, NO_DIREWOLF
from tests.log_assert import assert_no_logs

HOST = '127.0.0.1'


class TestTextPrompt(unittest.TestCase):
    def test_prompt_only(self):
        for data in (b'\r\ncmd:\r\ncmd:', b'\r\ncmd:', b'cmd:', b'cmd:\r\n', bytearray(b'\r\ncmd:\r\ncmd:\r\n')):
            self.assertTrue(is_text_prompt(data), data)
        for data in (b'', b'\r\n', b'\r\ncmd:hello', b'?EH\r\ncmd:', b'\r\nTNC2 ready', None):
            self.assertFalse(is_text_prompt(data), data)

    def test_prompt_is_debug(self):
        kiss = Kiss({'parm_kiss_is_on': True})
        with assert_no_logs(self, 'PoPT', level='INFO'):
            self.assertTrue(kiss.unknown_kiss_frame(b'\r\ncmd:\r\ncmd:'))
        with self.assertLogs('PoPT', level='DEBUG') as cm:
            kiss.unknown_kiss_frame(b'\r\ncmd:')
        self.assertTrue(any('prompt' in line for line in cm.output), cm.output)

    def test_other_text_still_warns(self):
        kiss = Kiss({'parm_kiss_is_on': True})
        with mock.patch.object(kiss_mod, 'log_throttled') as throttled:
            self.assertTrue(kiss.unknown_kiss_frame(b'?EH\r\ncmd:'))
        self.assertEqual(throttled.call_count, 1)

    def test_kiss_off_unchanged(self):
        kiss = Kiss({'parm_kiss_is_on': False})
        self.assertEqual(kiss.unknown_kiss_frame(b'\r\ncmd:'), b'\r\ncmd:')


@unittest.skipUnless(HAS_DIREWOLF, NO_DIREWOLF)
class TestDireWolfInitAnswer(unittest.TestCase):
    """ a real KissTCP port with the init string on, against a real Dire Wolf """
    def test_connect_with_init_no_warning(self):
        dw = DireWolfLive()
        self.addCleanup(dw.close)
        cfg = dict(parm_PortNr=1, parm_PortName='T', parm_PortTyp='KISSTCP', parm_PortParm=(HOST, dw.kiss_port),
                   parm_kiss_is_on=True, parm_kiss_send_init=True, parm_set_kiss_param=True)
        handler = SimpleNamespace(is_running=True, get_MH=None,
                                  port_manager=SimpleNamespace(rx_echo={}, rx_echo_on=False))
        # one capture for all (a nested assertLogs would hide records from an outer one)
        with self.assertLogs('PoPT', level='DEBUG') as cm:
            with mock.patch.object(port_mod, 'POPT_CFG', SimpleNamespace(get_port_CFG_fm_id=lambda _pid: cfg)):
                port = KissTCP(1, handler)
            self.addCleanup(port.close_device)
            self.assertTrue(port.device_is_running)
            end = time.monotonic() + 5
            while time.monotonic() < end and not any('prompt' in line for line in cm.output):
                port._rx()
                time.sleep(0.05)
        self.assertTrue(any('command prompt ignored' in line for line in cm.output), cm.output[-5:])
        self.assertEqual([r.getMessage() for r in cm.records if r.levelno >= logging.WARNING], [])

if __name__ == '__main__':
    unittest.main()
