"""Spec check S3 (KOORDINATION>TNC-18, foreign_protocols_kiss.md K7): the default KISS init is ESC @K CR.

TNC_KISS_CMD already ends in CR and the CR flag added a second one: 1B 40 4B 0D 0D on every new KISS serial
port. The CR flag now gives the one CR of a command.
"""
import unittest

from ax25.ax25_l2.ax25Kiss import Kiss
from cfg.constant import TNC_KISS_CMD
from cfg.default_config import getNew_port_cfg


class TestInitCr(unittest.TestCase):
    def test_default_init_is_esc_at_k_cr(self):
        self.assertEqual(bytes(Kiss({'parm_kiss_is_on': True}).device_start()).hex(' '), '1b 40 4b 0d')

    def test_new_port_config(self):
        cfg = getNew_port_cfg()
        cfg['parm_kiss_is_on'] = True
        self.assertEqual(bytes(Kiss(cfg).device_start()), b'\x1b@K\r')

    def test_stored_default_with_cr_flag(self):
        cfg = {'parm_kiss_is_on': True, 'parm_kiss_init_cmd': [(TNC_KISS_CMD, True)]}
        self.assertEqual(bytes(Kiss(cfg).device_start()), b'\x1b@K\r')

    def test_cr_flag_on_command_without_cr(self):
        cfg = {'parm_kiss_is_on': True, 'parm_kiss_init_cmd': [(b'KISS ON', True), (b'RESTART', True)]}
        self.assertEqual(bytes(Kiss(cfg).device_start()), b'KISS ON\rRESTART\r')

    def test_no_cr_flag_keeps_the_bytes(self):
        cfg = {'parm_kiss_is_on': True, 'parm_kiss_init_cmd': [(b'\x1b@K', False), (b'X\r', False)]}
        self.assertEqual(bytes(Kiss(cfg).device_start()), b'\x1b@KX\r')

    def test_old_config_string(self):
        cfg = {'parm_kiss_is_on': True, 'parm_kiss_init_cmd': b'\x1b@K\r'}
        self.assertEqual(bytes(Kiss(cfg).device_start()), b'\x1b@K\r')


if __name__ == '__main__':
    unittest.main()
