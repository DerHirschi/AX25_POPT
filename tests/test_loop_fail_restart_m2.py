"""
M2 (DEV-Cleanup BERICHT_DAUERBETRIEB_THREADS_R38, Koordination): a port whose loop gives up after LOOP_ERROR_MAX
unexpected errors in a row stayed off for good, without a device state (the watchdog only reports).
Now:
* a device port with parm_dev_reconnect goes into the device restart (U2c backoff 1-2-5-10-30 s, then every
  30 s), the state shows 'reconnecting', a WARNING says so; when the device works again the port runs;
* without a restart (driver cannot, parm_dev_reconnect off) the port ends with DEVICE_FAILED and a WARNING
  'port off, restart needed' - never silent;
* failing again soon after a restart starts the next backoff further on (no fast restart loop).
Real KissTCP against tests/device_fakes.py; LOOP_ERROR_MAX shortened to 5, backoff to 0.3 s.
"""
import logging
import threading
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports.ax25Port import AX25Port
from ax25.ax25_ports.ax25Port_Classes import DEVICE_FAILED, DEVICE_RECONNECTING, DEVICE_RUNNING
from ax25.ax25_ports.ax25Port_KISS import KissTCP
from device_fakes import FakeKissTnc, make_port, port_cfg, wait_for


class _Case(unittest.TestCase):
    def setUp(self):
        for name, value in (('LOOP_ERROR_MAX', 5), ('LOOP_ERROR_WINDOW_S', 0), ('RECONNECT_BACKOFF_S', (0.3,))):
            patcher = mock.patch.object(port_mod, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def start(self, port):
        thread = threading.Thread(target=port.port_tasker, daemon=True)
        thread.start()

        def stop():
            port.close()
            thread.join(3)
        self.addCleanup(stop)
        return thread

    @staticmethod
    def breakable(port):
        """ the port task fails while broken['on'] (an unexpected error, e.g. in the digi) """
        broken = {'on': False}
        real = port._task_Port

        def task():
            if broken['on']:
                raise ValueError('broken port task')
            return real()
        port._task_Port = task
        return broken


class TestLoopFailRestart(_Case):
    def test_loop_errors_restart_then_runs(self):
        tnc = FakeKissTnc(240)
        self.addCleanup(tnc.close)
        port = make_port(KissTCP, port_cfg(7, 'KISSTCP', tnc.address))
        broken = self.breakable(port)
        thread = self.start(port)
        self.assertTrue(tnc.wait_client())
        self.assertTrue(wait_for(lambda: port.device_state == DEVICE_RUNNING, 2))
        with self.assertLogs(port_mod.logger, logging.WARNING) as logs:
            broken['on'] = True
            self.assertTrue(wait_for(lambda: port.device_state == DEVICE_RECONNECTING, 3))
            self.assertTrue(port.device_error.startswith('loop: 5 errors in a row'))
            broken['on'] = False
            self.assertTrue(tnc.wait_client(count=2))           # the device is opened again
            self.assertTrue(wait_for(lambda: port.device_state == DEVICE_RUNNING, 3))
        self.assertTrue(any('restarting the port' in line for line in logs.output))
        self.assertTrue(thread.is_alive())
        self.assertFalse(port.ende)
        self.assertEqual(port.device_error, '')

    def test_without_restart_failed_and_warning(self):
        tnc = FakeKissTnc(250)
        self.addCleanup(tnc.close)
        port = make_port(KissTCP, port_cfg(7, 'KISSTCP', tnc.address, parm_dev_reconnect=False))
        broken = self.breakable(port)
        with self.assertLogs(port_mod.logger, logging.WARNING) as logs:
            thread = self.start(port)
            self.assertTrue(tnc.wait_client())
            broken['on'] = True
            thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertTrue(port.ende)
        self.assertEqual(port.device_state, DEVICE_FAILED)
        self.assertTrue(any('port off, restart needed' in line for line in logs.output))

    def test_port_without_device_restart_failed(self):
        """ a port type without device restart (e.g. AXIP): DEVICE_FAILED instead of an empty state """
        port = AX25Port.__new__(AX25Port)
        port.port_id = 3
        port._port_cfg = {}
        port._loop_is_running = True
        port._TXD = 0.0
        port.device_is_running = True
        port._rx = lambda: None
        port._task_Port = mock.Mock(side_effect=KeyError('task'))
        port._tx_handler = lambda: False
        port.close = mock.Mock()
        with mock.patch.object(port_mod.time, 'sleep'), mock.patch.object(port_mod, 'log_throttled'):
            port.port_tasker()
        port.close.assert_called_once()
        self.assertTrue(port.ende)
        self.assertEqual(port._device_state, DEVICE_FAILED)


class TestBackoffSteps(unittest.TestCase):
    def test_failing_again_soon_starts_further_on(self):
        port = AX25Port.__new__(AX25Port)
        port.port_id = 3
        port._port_cfg = {}
        clock = {'t': 1000.0}
        with mock.patch.object(port_mod.time, 'monotonic', lambda: clock['t']):
            port._note_loop_failed(100)
            self.assertEqual(port._backoff_start, 0)
            clock['t'] += 60                        # again one minute after: next step
            port._note_loop_failed(100)
            self.assertEqual(port._backoff_start, 1)
            clock['t'] += 60
            port._note_loop_failed(100)
            self.assertEqual(port._backoff_start, 2)
            clock['t'] += port_mod.LOOP_FAIL_RESET_S + 1     # quiet long enough: from the start again
            port._note_loop_failed(100)
            self.assertEqual(port._backoff_start, 0)

    def test_reconnect_uses_the_start_step(self):
        port = AX25Port.__new__(AX25Port)
        port.port_id = 3
        port._port_cfg = {}
        port.device_error = 'loop'
        port._backoff_start = 3
        waits = []

        def wait(until):
            waits.append(round(until - 1000.0))
            return False                            # closing: _reconnect ends after the first wait
        port._backoff_wait = wait
        port._group_report_up = lambda up=True: None
        with mock.patch.object(port_mod.time, 'monotonic', lambda: 1000.0), \
                mock.patch.object(port_mod, 'RECONNECT_BACKOFF_S', (1, 2, 5, 10, 30)):
            self.assertFalse(port._reconnect())
        self.assertEqual(waits, [10])               # step 3: 10 s instead of 1 s
        self.assertEqual(port._backoff_start, 0)    # used once


if __name__ == '__main__':
    unittest.main()
