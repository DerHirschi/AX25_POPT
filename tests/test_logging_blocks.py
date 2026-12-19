import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import re
import unittest
from unittest import mock

from cfg import log_helpers
from cfg.popt_config import POPT_CFG, _cfg_sizes
from core.core_tasker import PoPTCoreTasker
from classes.CLbuffers import ListBuffer
from log_capture import LogCapture
from ax25.ax25_ports.ax25Port import AX25Port
from ax25.ax25_ports import ax25Multicast

SEPARATOR = re.compile(r'-{5,}|={5,}')


def _no_blocks(test, records):
    for rec in records:
        msg = rec.getMessage()
        test.assertNotRegex(msg, SEPARATOR, msg)
        test.assertFalse(msg.startswith(' '), f'continuation line: {msg!r}')


class _Port:
    portname = 'TEST'

    def __init__(self, age):
        self.age = age
        self.resets = 0

    def get_watchdog_timer(self):
        import time
        return time.time() - self.age

    def reset_watchdog_timer(self):
        self.resets += 1


class _Handler:
    def __init__(self, ports):
        self._ports = ports

    def get_all_ports(self):
        return self._ports


def _tasker(ports=None):
    tasker = PoPTCoreTasker.__new__(PoPTCoreTasker)
    tasker._popt_handler = _Handler(ports or {})
    tasker._tasker_q = ListBuffer()
    return tasker


class TestConfigLogBlocks(unittest.TestCase):
    def test_cfg_sizes_one_line(self):
        self.assertEqual(_cfg_sizes({'a': {1: 1}, 'b': [1, 2], 'c': 5}), 'a=1, b=2, c=-')

    def test_port_save_is_one_line(self):
        with mock.patch('cfg.popt_config.save_all_port_cfg_to_file'), LogCapture() as cap:
            POPT_CFG.save_PORT_CFG_to_file()
        lines = [r for r in cap.records if 'Port CFG' in r.getMessage()]
        self.assertEqual(len(lines), 1)
        _no_blocks(self, cap.records)

    def test_station_and_port_load_one_line_each(self):
        with LogCapture() as cap:
            POPT_CFG._update_old_STAT_CFGs()
            POPT_CFG._update_old_PORT_CFGs()
        _no_blocks(self, cap.records)
        self.assertLessEqual(len(cap.records), 2)
        self.assertTrue(all(r.levelno == logging.DEBUG for r in cap.records))


class TestTaskerLogBlocks(unittest.TestCase):
    def setUp(self):
        log_helpers._THROTTLE.reset()

    def tearDown(self):
        log_helpers._THROTTLE.reset()

    def test_watchdog_one_throttled_line_per_port(self):
        port = _Port(age=30)
        tasker = _tasker({1: port})
        with LogCapture() as cap:
            for _ in range(5):
                tasker._port_watchdog_task()
        warn = cap.messages(logging.WARNING)
        self.assertEqual(len(warn), 1)
        self.assertIn('Port 1 (TEST): watchdog', warn[0])
        self.assertEqual(port.resets, 5)
        _no_blocks(self, cap.records)
        self.assertEqual(cap.records[0].module, 'core_tasker')

    def test_watchdog_quiet_port_no_line(self):
        tasker = _tasker({1: _Port(age=1)})
        with LogCapture() as cap:
            tasker._port_watchdog_task()
        self.assertEqual(cap.records, [])

    def test_duplicate_task_throttled_per_task(self):
        tasker = _tasker()

        def task_a():
            pass

        def task_b():
            pass
        with LogCapture() as cap:
            tasker._add_task_to_q(task_a)
            tasker._add_task_to_q(task_b)
            for _ in range(4):
                tasker._add_task_to_q(task_a)
                tasker._add_task_to_q(task_b)
        warn = cap.messages(logging.WARNING)
        self.assertEqual(len(warn), 2)
        self.assertIn("'task_a'", warn[0])
        self.assertIn("'task_b'", warn[1])


class TestPortProfile(unittest.TestCase):
    def _port(self, cfg, multi=False, slave=False):
        port = AX25Port.__new__(AX25Port)
        port._port_cfg = cfg
        port.port_typ = 'KISSSER'
        port.tnc_channel = 1
        port.is_multi_ch_tnc = lambda: multi
        port.is_multi_ch_master = lambda: not slave
        port.is_multi_ch_slave = lambda: slave
        return port

    def test_one_line_profile_without_device_parameter(self):
        port = self._port({'parm_PortParm': ('192.0.2.7', 10093), 'parm_kiss_TXD': 40})
        text = port._port_profile()
        self.assertEqual(text, 'type=KISSSER, kiss txd=40 pers=160 slot=30 tail=15 duplex=0')
        self.assertNotIn('192.0.2.7', text)

    def test_kiss_off_and_multi_channel(self):
        self.assertEqual(self._port({'parm_kiss_is_on': False})._port_profile(), 'type=KISSSER, kiss off')
        slave = self._port({'parm_kiss_is_on': False, 'parm_kiss_multi_master': 0}, multi=True, slave=True)
        self.assertEqual(slave._port_profile(), 'type=KISSSER, kiss off, tnc_ch=1 slave of port 0')
        master = self._port({'parm_kiss_is_on': False}, multi=True)
        self.assertTrue(master._port_profile().endswith('tnc_ch=1 master'))


class TestMCastAddresses(unittest.TestCase):
    def test_fmt_add_masks_host(self):
        text = ax25Multicast._fmt_add(('192.0.2.7', 10093))
        self.assertNotIn('192.0.2.7', text)
        self.assertRegex(text, r'^host-[0-9a-f]{6}:10093$')
        self.assertEqual(ax25Multicast._fmt_add(()), '-')
        self.assertEqual(ax25Multicast._fmt_add(('', 0)), '-')


if __name__ == '__main__':
    unittest.main()
